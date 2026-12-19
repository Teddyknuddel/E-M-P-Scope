#!/usr/bin/python
# coding: utf-8

########################

import xbmc
import xbmcgui
import random
import os
import time

from resources.lib.utils import split
from resources.lib.helper import *
from resources.lib.image import *
from resources.lib.player_monitor import PlayerMonitor
from resources.lib.embycon_translation import check_translation
from resources.lib.embycon_music_fix import check_music_fix
from resources.lib.music_views import MusicViewTracker

########################

NOTIFICATION_METHOD = [
    'VideoLibrary.OnUpdate',
    'VideoLibrary.OnScanFinished',
    'VideoLibrary.OnCleanFinished',
    'AudioLibrary.OnUpdate',
    'AudioLibrary.OnScanFinished'
]

########################

class Service(xbmc.Monitor):
    def __init__(self):
        self.player_monitor = False
        self.restart = False
        self.music_views = MusicViewTracker()
        self.screensaver = False
        self.current_skin = xbmc.getSkinDir()
        self.service_enabled = ADDON.getSettingBool('service')

        if self.service_enabled:
            self.start()
        else:
            self.keep_alive()

    def onNotification(self, sender, method, data):
        if ADDON_ID in sender and 'restart' in method:
            self.restart = True

        if method in NOTIFICATION_METHOD:
            sync_library_tags()

            if method.endswith('Finished'):
                reload_widgets(instant=True, reason=method)
            else:
                reload_widgets(reason=method)

    def onSettingsChanged(self):
        log('Service: Addon setting changed', force=True)
        self.restart = True

    def onScreensaverActivated(self):
        self.screensaver = True

    def onScreensaverDeactivated(self):
        self.screensaver = False

    def check_skin_change(self):
        """Publish the correct tag IDs when switching between Embuary skins."""
        current_skin = xbmc.getSkinDir()
        if not current_skin or current_skin == self.current_skin:
            return

        previous_skin = self.current_skin
        self.current_skin = current_skin
        log('Skin changed: %s -> %s' % (previous_skin, current_skin), force=True)

        if current_skin not in EMBUARY_SKIN_IDS:
            return

        sync_library_tags()
        reload_widgets(instant=True, reason='SkinChanged')

        # Do not reload the skin here: Kodi may still be asking whether to
        # keep the newly selected skin. A reload can cancel that confirmation.
        # Library tag publication and widget refresh above remain active.

    def stop(self):
        if self.service_enabled:
            del self.player_monitor
            log('Service: Player monitor stopped', force=True)
            log('Service: Stopped', force=True)

        if self.restart:
            log('Service: Applying changes', force=True)
            xbmc.sleep(500)  # Give Kodi time to set possible changed skin settings. Just to be sure to bypass race conditions on slower systems.
            DIALOG.notification(ADDON_ID, ADDON.getLocalizedString(32006))
            self.__init__()

    def wait_with_music_views(self, seconds):
        """Keep the existing timed-task interval but observe music navigation during waits."""
        deadline = time.monotonic() + max(0.0, seconds)
        while not self.abortRequested() and not self.restart:
            try:
                self.music_views.tick()
            except Exception as error:
                log('Music view: %s' % type(error).__name__, force=True)
                self.music_views = MusicViewTracker()
                return self.waitForAbort(max(0.0, deadline - time.monotonic()))
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self.waitForAbort(min(0.25, remaining)):
                return

    def keep_alive(self):
        log('Service: Disabled', force=True)

        while not self.abortRequested() and not self.restart:
            self.check_skin_change()
            check_music_fix()
            check_translation()
            self.wait_with_music_views(5)

        self.stop()

    def start(self):
        log('Service: Started', force=True)

        self.player_monitor = PlayerMonitor()

        service_interval = xbmc.getInfoLabel('Skin.String(ServiceInterval)') or ADDON.getSetting('service_interval')
        service_interval = float(service_interval)
        background_interval = xbmc.getInfoLabel('Skin.String(BackgroundInterval)') or ADDON.getSetting('background_interval')
        background_interval = int(background_interval)
        widget_refresh = 0
        get_backgrounds = 200

        arts = {}  # <-- Fix: initialisiere arts

        while not self.abortRequested() and not self.restart:

            self.check_skin_change()
            check_music_fix()
            check_translation()

            ''' Only run timed tasks if screensaver is inactive and no media is playing '''
            if not self.screensaver and not xbmc.Player().isPlaying():

                ''' Grab fanarts '''
                if get_backgrounds >= 200 or not arts:
                    log('Start new fanart grabber process')
                    arts = self.grabfanart()
                    get_backgrounds = 0
                else:
                    get_backgrounds += service_interval

                ''' Set background properties '''
                if background_interval >= 10 and arts:
                    if arts.get('all'):
                        self.setfanart('EmbuaryBackground', arts['all'])
                    if arts.get('videos'):
                        self.setfanart('EmbuaryBackgroundVideos', arts['videos'])
                    if arts.get('music'):
                        self.setfanart('EmbuaryBackgroundMusic', arts['music'])
                    if arts.get('movies'):
                        self.setfanart('EmbuaryBackgroundMovies', arts['movies'])
                    if arts.get('tvshows'):
                        self.setfanart('EmbuaryBackgroundTVShows', arts['tvshows'])
                    if arts.get('musicvideos'):
                        self.setfanart('EmbuaryBackgroundMusicVideos', arts['musicvideos'])
                    if arts.get('artists'):
                        self.setfanart('EmbuaryBackgroundMusic', arts['artists'])

                    background_interval = 0

                else:
                    background_interval += service_interval

                ''' Blur backgrounds '''
                if condition('Skin.HasSetting(BlurEnabled)'):
                    radius = xbmc.getInfoLabel('Skin.String(BlurRadius)') or ADDON.getSetting('blur_radius')
                    saturation = xbmc.getInfoLabel('Skin.String(BlurSaturation)') or '1.0'
                    ImageBlur(radius=radius, saturation=saturation)

                ''' Refresh widgets '''
                if widget_refresh >= 600:
                    reload_widgets(instant=True)
                    widget_refresh = 0

                else:
                    widget_refresh += service_interval

            self.wait_with_music_views(service_interval)

        self.stop()

    def grabfanart(self):
        arts = {}
        arts['movies'] = []
        arts['tvshows'] = []
        arts['musicvideos'] = []
        arts['artists'] = []
        arts['all'] = []
        arts['videos'] = []
        arts['music'] = []  # Music as own group (optional/future-proof)

        for item in ['movies', 'tvshows', 'artists', 'musicvideos']:
            dbtype = 'Video' if item != 'artists' else 'Audio'
            query = json_call('%sLibrary.Get%s' % (dbtype, item),
                              properties=['art'],
                              sort={'method': 'random'}, limit=40
                              )

            try:
                for result in query['result'][item]:
                    if result['art'].get('fanart'):
                        data = {'title': result.get('label', '')}
                        data.update(result['art'])
                        arts[item].append(data)
                        if item == 'artists':
                            arts['music'].append(data)  # falls du Music getrennt brauchst

            except KeyError:
                pass

        arts['videos'] = arts['movies'] + arts['tvshows']

        for cat in arts:
            if arts[cat]:
                arts['all'] = arts['all'] + arts[cat]

        return arts

    def setfanart(self, key, items):
        arts = random.choice(items)
        winprop(key, arts.get('fanart', ''))
        for item in ['clearlogo', 'landscape', 'banner', 'poster', 'discart', 'title']:
            winprop('%s.%s' % (key, item), arts.get(item, ''))

