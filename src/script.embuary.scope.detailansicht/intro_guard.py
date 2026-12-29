"""Close a lingering EmbyCon prompt without sending any player commands."""
import re
from time import monotonic
from urllib.request import build_opener

import xbmc
import xbmcgui

from collection import emby_session, fetch_item, NoRedirect
from episode_playback import EMBY_PLAYING_ID


def prompt():
    ident = xbmcgui.getCurrentWindowDialogId()
    if ident <= 0 or ident == 9999:
        return None
    win = xbmcgui.Window(ident)
    xml = win.getProperty("xmlfile").replace(chr(92), "/").split("/")[-1].lower()
    if xml == "skipintrodialog.xml":
        return ident
    if not xml and win.getControl(1).getLabel().strip().casefold() == "skip intro":
        return ident
    return None


def marker(item):
    for chapter in item.get("Chapters") or []:
        ticks = chapter.get("StartPositionTicks")
        if chapter.get("MarkerType") == "IntroEnd" and type(ticks) is int and ticks > 0:
            return ticks / 10000000
    return None


class IntroGuard:
    def __init__(self, home, player):
        self.home, self.player = home, player
        self.key = None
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
        if not ident or not re.fullmatch(r"[A-Za-z0-9_-]+", source):
            return
        path = self.player.getPlayingFile()
        key = source, path, ident
        if key != self.key:
            self.key, self.retry, self.end = key, 0, None
        if self.end is None and monotonic() >= self.retry:
            self.retry = monotonic() + 15
            session = emby_session()
            if session:
                item = fetch_item(*session, source, build_opener(NoRedirect()), "Chapters")
                self.end = marker(item)
        if (self.end and self.player.isPlayingVideo() and self.player.getTime() >= self.end
                and self.player.getPlayingFile() == path
                and self.home.getProperty(EMBY_PLAYING_ID) == source and prompt() == ident):
            xbmc.executebuiltin(f"Dialog.Close({ident},true)", True)
            self.key = None
