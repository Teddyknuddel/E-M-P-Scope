"""E.M.P. Scope's native intro dialog. The player remains owned by EmbyCon."""
import json
import re
from threading import Thread
from time import monotonic
from urllib.parse import quote
from urllib.request import Request, build_opener

import xbmc
import xbmcaddon
import xbmcgui

from collection import emby_session, fetch_item, NoRedirect
from episode_playback import EMBY_PLAYING_ID

INTRO_LEAD_SECONDS = 2.0
TITLE = 'Intro überspringen'
ENABLED = 'Skin.HasSetting(ScopeIntroEnabled)'
SHOW = 'ScopeIntroItem'
CLICK = 'ScopeIntroClick'
DISMISS = 'ScopeIntroDismiss'
SKIN = 'skin.emp.embuary'
EMBYCON = 'plugin.video.embycon'
ERRORS = (OSError, ValueError, TypeError, RuntimeError, AttributeError, OverflowError)


def settings():
    dialog = xbmcgui.Dialog()
    if xbmc.Player().isPlaying():
        dialog.ok(TITLE, 'Bitte zuerst die Wiedergabe beenden.')
        return
    try:
        addon = xbmcaddon.Addon(EMBYCON)
        old = addon.getSetting('skip_intros')
        if old not in ('0', '1', '2'):
            raise ValueError('unknown setting')
        choices = ['E.M.P. Scope – Button anzeigen', 'EmbyCon – Button anzeigen',
                   'EmbyCon – automatisch überspringen', 'Aus']
        selected = int(old) if old != '0' else (0 if xbmc.getCondVisibility(ENABLED) else 3)
        choice = dialog.select(TITLE, choices, preselect=selected)
        if choice not in range(4):
            return
        value = ('0', '1', '2', '0')[choice]
        if value != old:
            addon.setSetting('skip_intros', value)
            if xbmcaddon.Addon(EMBYCON).getSetting('skip_intros') != value:
                raise RuntimeError('EmbyCon setting rejected')
        action = 'SetBool' if choice == 0 else 'Reset'
        xbmc.executebuiltin(f'Skin.{action}(ScopeIntroEnabled)', True)
        xbmc.executebuiltin(f'Skin.SetString(ScopeIntroMode,{choices[choice]})', True)
        dialog.notification(TITLE, choices[choice], time=2400, sound=False)
    except ERRORS:
        dialog.ok(TITLE, 'Die EmbyCon-Einstellung konnte nicht übernommen werden.')


def intro_bounds(item):
    """Use only the server's markers. EmbyCon also treats an absent start as zero."""
    if item.get('Type') not in (None, 'Episode'):
        return None
    marks = {}
    for chapter in item.get('Chapters') or []:
        if not isinstance(chapter, dict):
            continue
        name = chapter.get('MarkerType')
        if name not in ('IntroStart', 'IntroEnd'):
            continue
        ticks = chapter.get('StartPositionTicks')
        if isinstance(ticks, str) and ticks.isdecimal():
            ticks = int(ticks)
        if type(ticks) is not int or ticks < 0:
            return None
        marks.setdefault(name, ticks)
    start, end = marks.get('IntroStart', 0), marks.get('IntroEnd', 0)
    if start < end:
        return start / 10000000, end / 10000000
    return None


def lookup(session, source):
    server, user, token = session
    opener = build_opener(NoRedirect())
    url = f"{server}/emby/Users/{quote(user, safe='')}/Items/{source}?Fields=Chapters&format=json"
    try:
        req = Request(url, headers={'X-Emby-Token': token})
        with opener.open(req, timeout=3) as response:
            item = json.load(response)
        if str(item.get('Id')) == source and 'Chapters' in item:
            return intro_bounds(item)
    except ERRORS:
        pass
    return intro_bounds(fetch_item(*session, source, opener, 'Chapters'))


class Markers(Thread):
    """Do the network request off the playback service loop, with no Kodi callbacks."""
    def __init__(self, session, source):
        super().__init__()
        self.session = session
        self.source = source
        self.bounds = None
        self.failed = False

    def run(self):
        try:
            self.bounds = lookup(self.session, self.source)
        except ERRORS:
            self.failed = True


class Intro:
    def __init__(self, home, player):
        self.home = home
        self.player = player
        self.reset()

    def hide(self):
        for name in (SHOW, CLICK, DISMISS):
            self.home.clearProperty(name)
        self.shown = False

    def reset(self):
        self.hide()
        self.key = self.request = self.bounds = None
        self.retry = self.attempts = 0
        self.finished = False

    def tick(self):
        try:
            self.update()
        except ERRORS:
            self.reset()
            xbmc.log('E.M.P. Scope: Intro-Zustand nicht verfügbar', xbmc.LOGDEBUG)

    def update(self):
        source = self.home.getProperty(EMBY_PLAYING_ID)
        if (not self.player.isPlayingVideo() or not re.fullmatch('[a-zA-Z0-9_-]+', source)
                or xbmc.getSkinDir() != SKIN or not xbmc.getCondVisibility(ENABLED)):
            if self.key:
                self.reset()
            return
        path = self.player.getPlayingFile()
        if not path:
            self.reset()
            return
        if self.key != (source, path):
            self.reset()
            self.key = source, path
        if self.finished:
            return
        if self.bounds is None:
            if self.request is None:
                if monotonic() < self.retry:
                    return
                self.retry = monotonic() + 3
                if xbmcaddon.Addon(EMBYCON).getSetting('skip_intros') != '0':
                    self.finished = True
                    return
                session = emby_session()
                if session:
                    self.request = Markers(session, source)
                    self.request.start()
                    self.attempts += 1
                return
            if self.request.is_alive():
                return
            request, self.request = self.request, None
            self.bounds = request.bounds
            if not self.bounds:
                self.finished = not request.failed or self.attempts >= 3
                return
        start, end = self.bounds
        now = self.player.getTime()
        duration = self.player.getTotalTime()
        target = end - INTRO_LEAD_SECONDS
        if target <= start or now >= target or (duration > 0 and end >= duration):
            self.finished = True
            self.hide()
            return
        if now < start:
            if self.shown:
                self.hide()
            return
        visible = xbmc.getCondVisibility
        if self.shown:
            if self.home.getProperty(CLICK) == source:
                self.hide()
                self.finished = True
                if (self.player.isPlayingVideo() and self.home.getProperty(EMBY_PLAYING_ID) == source
                        and self.player.getPlayingFile() == path and start <= self.player.getTime() < target):
                    self.player.seekTime(target)
                return
            if (self.home.getProperty(DISMISS) == source or
                    not visible('Window.IsVisible(fullscreenvideo)')):
                self.finished = True
                self.hide()
            return
        if (visible('Window.IsActive(fullscreenvideo)') and xbmcgui.getCurrentWindowDialogId() == 9999
                and not visible('Player.Paused | Player.Caching | Window.IsVisible(videoosd) | Window.IsVisible(SkipIntroDialog.xml)')):
            self.home.setProperty(SHOW, source)
            self.shown = True
