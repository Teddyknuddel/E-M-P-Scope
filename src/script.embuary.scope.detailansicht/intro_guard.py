"""Close a lingering EmbyCon prompt without sending any player commands."""
import json
import re
from time import monotonic
from urllib.parse import quote
from urllib.request import Request, build_opener

import xbmc
import xbmcgui

from collection import emby_session, fetch_item, NoRedirect
from episode_playback import EMBY_PLAYING_ID


def prompt():
    ident = xbmcgui.getCurrentWindowDialogId()
    if ident <= 9999:
        return None
    win = xbmcgui.Window(ident)
    xml = win.getProperty("xmlfile").replace(chr(92), "/").split("/")[-1].lower()
    if xml == "skipintrodialog.xml":
        return ident
    if not xml and win.getControl(1).getLabel().strip().casefold() in ("skip intro", "intro überspringen"):
        return ident
    return None


def marker(item):
    for chapter in item.get("Chapters") or []:
        if not isinstance(chapter, dict) or chapter.get("MarkerType") != "IntroEnd":
            continue
        ticks = chapter.get("StartPositionTicks")
        if isinstance(ticks, str) and ticks.isdecimal():
            ticks = int(ticks)
        if type(ticks) is int and ticks > 0:
            return ticks / 10000000
    return None


def lookup(session, source):
    # Use the same user-scoped item as EmbyCon's playback monitor.
    server, user, token = session
    opener = build_opener(NoRedirect())
    url = f"{server}/emby/Users/{quote(user, safe='')}/Items/{source}?fields=Chapters&format=json"
    try:
        req = Request(url, headers={"X-Emby-Token": token})
        with opener.open(req, timeout=2) as response:
            item = json.load(response)
        if str(item.get("Id")) == source:
            end = marker(item)
            if end is not None:
                return end
    except (ValueError, TypeError, OSError, AttributeError):
        pass
    return marker(fetch_item(*session, source, opener, "Chapters"))


class IntroGuard:
    def __init__(self, home, player):
        self.home, self.player = home, player
        self.key = None
        self.dismissed = False
        self.retry = 0
        self.end = None

    def tick(self):
        try:
            self.check()
        except (RuntimeError, ValueError, TypeError, OSError, AttributeError, IndexError):
            # Kodi or EmbyCon may already have torn down the window or player.
            return

    def check(self):
        source = self.home.getProperty(EMBY_PLAYING_ID)
        if not source or not self.player.isPlayingVideo():
            self.key = None
            return
        ident = prompt()
        if not ident:
            self.dismissed = False
            return
        if not re.fullmatch(r"[A-Za-z0-9_-]+", source):
            return
        path = self.player.getPlayingFile()
        key = source, path, ident
        if key != self.key:
            self.key, self.retry, self.end = key, 0, None
            self.dismissed = False
        if self.dismissed and monotonic() < self.retry:
            return
        if self.end is None and monotonic() >= self.retry:
            self.retry = monotonic() + 15
            session = emby_session()
            if session:
                self.end = lookup(session, source)
                if self.end is None:
                    xbmc.log("E.M.P. Scope: Skip Intro has no IntroEnd marker", xbmc.LOGDEBUG)
        if (self.end and self.player.isPlayingVideo() and self.player.getTime() >= self.end
                and self.player.getPlayingFile() == path
                and self.home.getProperty(EMBY_PLAYING_ID) == source and prompt() == ident):
            # Deliver the same dismissal as the remote to this Python dialog only.
            # Never send a global Back, which could leave fullscreen playback.
            if self.dismissed:
                xbmc.executebuiltin(f"Dialog.Close({ident},true)", True)
                self.retry = float("inf")
                return
            xbmc.executebuiltin(f"Action(Back,{ident})", True)
            self.retry = monotonic() + 1.5
            self.dismissed = True
            xbmc.log("E.M.P. Scope: sent Skip Intro dismissal at IntroEnd", xbmc.LOGDEBUG)
