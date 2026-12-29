"""Manual jumps from Empscope's video OSD. Only EmbyCon writes playback state."""
import re
from time import monotonic
from urllib.request import build_opener

import xbmc
import xbmcgui

from collection import NoRedirect, chapter_play_url, emby_session, fetch_item
from episode_playback import EMBY_PLAYING_ID, START_PROPERTY, adjacent_episode_id

BUSY = "EmpScope.Jumping"


def notify(message):
    xbmcgui.Dialog().notification("E.M.P. Next", message, time=4000)


def saved(item, seconds):
    data = item.get("UserData") or {}
    ticks = data.get("PlaybackPositionTicks")
    if type(ticks) is not int or ticks < 0:
        return False
    if not ticks:
        return data.get("Played") is True or seconds < 30
    return abs(ticks / 10000000 - seconds) <= 10


def jump(direction):
    home = xbmcgui.Window(10000)
    if direction not in ("previous", "next") or home.getProperty(BUSY):
        return
    home.setProperty(BUSY, "1")
    try:
        switch(home, xbmc.Player(), xbmc.Monitor(), direction)
    except (ValueError, TypeError, OSError, AttributeError, RuntimeError):
        notify("Folgenwechsel fehlgeschlagen. Bitte Emby prüfen.")
    finally:
        home.clearProperty(BUSY)


def switch(home, player, monitor, direction):
    source = home.getProperty(EMBY_PLAYING_ID)
    session = emby_session()
    if not session or not player.isPlayingVideo() or not re.fullmatch(r"[A-Za-z0-9_-]+", source):
        return notify("Keine laufende EmbyCon-Folge erkannt.")
    path = player.getPlayingFile()
    server, user, token = session
    opener = build_opener(NoRedirect())
    item = fetch_item(server, user, token, source, opener)
    if item.get("Type") != "Episode":
        return notify("Folge in Emby nicht gefunden.")
    target = adjacent_episode_id(source, direction, session=session, episode=item)
    if not target:
        return notify("Keine weitere Folge in dieser Richtung verfügbar.")
    if (monitor.abortRequested() or not player.isPlayingVideo() or player.getPlayingFile() != path
            or source != home.getProperty(EMBY_PLAYING_ID) or home.getProperty(START_PROPERTY)
            or home.getProperty("service.upnext.dialog").lower() == "true" or session != emby_session()):
        return notify("Wechsel abgebrochen. Die Wiedergabe hat sich geändert.")
    seconds = player.getTime()
    transfer(home, player, monitor, source, target, session, seconds)


def transfer(home, player, monitor, source, target, session, seconds, ended=False, count=0):
    server, user, token = session
    opener = build_opener(NoRedirect())
    if home.getProperty(START_PROPERTY) or monitor.abortRequested() or session != emby_session():
        return
    home.setProperty(START_PROPERTY, target)
    launched = False
    try:
        if not ended:
            xbmc.executebuiltin("Dialog.Close(videoosd)", True)
            if home.getProperty(EMBY_PLAYING_ID) != source or not player.isPlayingVideo():
                return
            player.stop()
        deadline = monotonic() + 8
        while monotonic() < deadline and not monitor.waitForAbort(0.15):
            active = home.getProperty(EMBY_PLAYING_ID)
            if active and active != source:
                return
            if active or player.isPlaying():
                continue
            info = fetch_item(server, user, token, source, opener)
            data = info.get("UserData") or {}
            confirmed = data.get("Played") is True and data.get("PlaybackPositionTicks") == 0
            if not (confirmed if ended else saved(info, seconds)):
                if monitor.waitForAbort(0.5):
                    return
                continue
            if (monitor.abortRequested() or player.isPlaying() or home.getProperty(EMBY_PLAYING_ID)
                    or home.getProperty(START_PROPERTY) != target or session != emby_session()):
                return
            home.setProperty("EMPNextChain", f"{target}:{count}:{monotonic() + 60}")
            xbmc.executebuiltin("PlayMedia(" + chapter_play_url(target, "-1") + ")")
            launched = True
            return
        if not monitor.abortRequested():
            notify("Wiedergabestand unklar. Folge wurde gestoppt.")
    finally:
        if not launched and home.getProperty(START_PROPERTY) == target:
            home.clearProperty(START_PROPERTY)
