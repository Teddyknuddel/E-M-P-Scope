# coding: utf-8
import os
import json
import time
import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

_prompted = False
_started = time.monotonic()
_home_since = None

def check_translation(params=None):
    global _prompted, _home_since
    manual = params is not None
    if not manual and (xbmc.getSkinDir() != 'skin.emp.embuary' or
                       xbmc.getLanguage(xbmc.ISO_639_1).lower() != 'de' or
                       not xbmc.getCondVisibility('Window.IsActive(home)') or
                       xbmc.Player().isPlaying() or
                       xbmc.getCondVisibility('Window.IsVisible(progressdialog) | Window.IsVisible(yesnodialog) | Window.IsVisible(selectdialog) | Window.IsVisible(busydialog) | Window.IsVisible(addoninformation)')):
        _home_since = None
        return
    if not manual:
        now = time.monotonic()
        if _home_since is None:
            _home_since = now
        if now - _started < 45 or now - _home_since < 15:
            return
    try:
        emby = xbmcaddon.Addon('plugin.video.embycon')
        helper = xbmcaddon.Addon('script.embuary.scope.helper')
        profile = xbmcvfs.translatePath(helper.getAddonInfo('profile'))
        os.makedirs(profile, exist_ok=True)
        state = os.path.join(profile, 'embycon-translation.json')
        try:
            with open(state, encoding='utf-8') as f:
                choice = json.load(f)
        except (OSError, ValueError):
            choice = None
        if manual or choice is None:
            if _prompted and not manual:
                return
            _prompted = True
            result = xbmcgui.Dialog().select('EmbyCon: Deutsche Sprachunterstützung',
                ['Deutsch installieren', 'Nein, danke'])
            if result < 0:
                return
            choice = 'yes' if result == 0 else 'no'
            with open(state, 'w', encoding='utf-8') as f:
                json.dump(choice, f)
        if choice != 'yes':
            return
        root = xbmcvfs.translatePath(emby.getAddonInfo('path'))
        target = os.path.join(root, 'resources', 'language', 'resource.language.de_de', 'strings.po')
        if os.path.isfile(target):
            if manual:
                xbmcgui.Dialog().ok('EmbyCon', 'Die deutsche Sprachdatei ist vorhanden.')
            return
        source = os.path.join(xbmcvfs.translatePath(helper.getAddonInfo('path')),
                              'resources', 'embycon', 'strings.po')
        with open(source, 'rb') as f:
            data = f.read()
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target + '.tmp', 'wb') as f:
            f.write(data)
        os.replace(target + '.tmp', target)
        xbmcgui.Dialog().ok('EmbyCon', 'Deutsche Übersetzung installiert. Bitte Kodi neu starten.')
    except Exception as exc:
        xbmc.log('E.M.P. Scope translation: %s' % exc, xbmc.LOGWARNING)
