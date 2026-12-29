"""Playback chapters for the active EmbyCon item. No playback restart on seek."""
import json
import re
from bisect import bisect_right
from datetime import timedelta
from pathlib import Path
from time import monotonic

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from collection import emby_session, find_chapters
from details import replace_atomic
from episode_playback import EMBY_PLAYING_ID

SKIN = "skin.emp.embuary"
CACHE = "EmpScope.PlaybackChapters"
OWNER = "EmpScope.ChapterRequest"
OPEN = "EmpScope.ChapterOpen"
TICKS = 10_000_000
KEYS = b"""<keymap>
  <FullscreenVideo>
    <keyboard>
      <up>ChapterOrBigStepForward</up>
      <down>RunScript(script.embuary.scope.detailansicht,player-chapters,down)</down>
    </keyboard>
    <remote>
      <up>ChapterOrBigStepForward</up>
      <down>RunScript(script.embuary.scope.detailansicht,player-chapters,down)</down>
    </remote>
    <joystick profile="game.controller.default">
      <up>ChapterOrBigStepForward</up>
      <down>RunScript(script.embuary.scope.detailansicht,player-chapters,down)</down>
    </joystick>
  </FullscreenVideo>
</keymap>
"""
# Recognise only the exact old generated map after an interrupted playback.
LEGACY_KEYS = KEYS.replace(b"<up>ChapterOrBigStepForward</up>",
                           b"<up>RunScript(script.embuary.scope.detailansicht,player-chapters,up)</up>")


def active_id(home):
    if (xbmc.getSkinDir() == SKIN and xbmc.getCondVisibility("Player.HasVideo")
            and not xbmc.getCondVisibility("VideoPlayer.Content(livetv) | VideoPlayer.IsInMenu")):
        value = home.getProperty(EMBY_PLAYING_ID)
        if re.fullmatch(r"[a-zA-Z0-9_-]+", value):
            return value
    return ""


def prefetch(item_id, request):
    home = xbmcgui.Window(10000)
    if active_id(home) != item_id or home.getProperty(OWNER) != request:
        return
    try:
        rows = None
        if xbmc.getCondVisibility("Window.IsVisible(movieinformation)"):
            info = xbmcgui.Window(12003)
            if info.getProperty("EmbuaryChapterItem") == item_id:
                rows = json.loads(info.getProperty("EmbuaryChapterData") or "[]")
        if not rows:
            session = emby_session()
            if not session:
                return
            rows = find_chapters(*session, item_id)
        if active_id(home) == item_id and home.getProperty(OWNER) == request:
            home.setProperty(CACHE, json.dumps([request, rows]))
    except (RuntimeError, ValueError, OSError):
        xbmc.log("E.M.P. Scope: chapter lookup unavailable", xbmc.LOGWARNING)


def cached(home):
    raw = home.getProperty(CACHE)
    if raw:
        token, rows = json.loads(raw)
        if token == home.getProperty(OWNER):
            return rows
    return None


class ChapterKeys:
    def __init__(self, home):
        self.home = home
        self.path = Path(xbmcvfs.translatePath("special://profile/keymaps")) / "empscope-playback-chapters.xml"
        self.item = None
        self.enabled = None
        self.retry = 0

    def toggle(self, enable):
        if self.enabled == enable:
            return
        self.enabled = enable
        try:
            if self.path.exists():
                existing = self.path.read_bytes()
                if existing not in (KEYS, LEGACY_KEYS):
                    return
                if enable:
                    if existing == KEYS:
                        return
                    replace_atomic(self.path, KEYS)
                else:
                    self.path.unlink()
            elif enable:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                replace_atomic(self.path, KEYS)
            else:
                return
            # Kodi handles reloadkeymaps as an action, not a standalone built-in.
            xbmc.executebuiltin("Action(reloadkeymaps)", True)
            xbmc.log("E.M.P. Scope: chapter keys " + ("enabled" if enable else "restored"), xbmc.LOGINFO)
        except OSError:
            xbmc.log("E.M.P. Scope: chapter keymap unavailable", xbmc.LOGWARNING)

    def update(self):
        item = active_id(self.home)
        if item != self.item:
            self.clear()
            self.item = item
            self.retry = 0
            if item:
                self.home.setProperty(OWNER, item + "-" + str(int(monotonic() * 1000000)))
        if not item:
            return
        rows = cached(self.home)
        if rows is None and monotonic() >= self.retry:
            self.retry = monotonic() + 15
            request = self.home.getProperty(OWNER)
            xbmc.executebuiltin(f"RunScript(script.embuary.scope.detailansicht,prefetch-chapters,{item},{request})")
        self.toggle(bool(rows))

    def clear(self):
        self.toggle(False)
        self.home.clearProperty(OWNER)
        self.home.clearProperty(CACHE)
        self.home.clearProperty(OPEN)


def current(starts, seconds):
    return bisect_right(starts, int(seconds * TICKS)) - 1


class ChapterStrip(xbmcgui.WindowXMLDialog):
    def onInit(self):
        try:
            strip = self.getControl(620)
            strip.reset()
            self.cards = []
            for ticks, title, image in self.rows:
                time = str(timedelta(seconds=ticks // TICKS))
                card = xbmcgui.ListItem(label=title, label2=time, offscreen=True)
                if image:
                    card.setArt({"thumb": image})
                self.cards.append(card)
            strip.addItems(self.cards)
            self.setFocus(strip)
            self.strip = strip
            self.mark()
            self.strip.selectItem(max(0, self.playing))
        except (RuntimeError, IndexError):
            self.done = True

    def mark(self):
        pos = current(self.starts, self.player.getTime())
        if pos != self.playing:
            if self.playing >= 0:
                self.strip.getListItem(self.playing).setProperty("CurrentChapter", "")
            self.playing = pos
            if pos >= 0:
                self.strip.getListItem(pos).setProperty("CurrentChapter", "true")

    def onAction(self, action):
        code = action.getId()
        if code in (9, 10, 92, 216):
            self.done = True
        elif code != 107:
            self.deadline = monotonic() + 8

    def onClick(self, control_id):
        if control_id == 620 and not self.done:
            idx = self.strip.getSelectedPosition()
            if 0 <= idx < len(self.starts) and self.valid():
                self.player.seekTime(self.starts[idx] / TICKS)
            self.done = True

    def valid(self):
        return (self.player.isPlayingVideo() and active_id(self.home) == self.item
                and self.home.getProperty(OWNER) == self.request)

    def present(self, home, item, rows):
        self.home, self.item, self.rows = home, item, rows
        self.request = home.getProperty(OWNER)
        self.starts = [r[0] for r in rows]
        self.player = xbmc.Player()
        self.playing = -1
        self.done = False
        self.deadline = monotonic() + 8
        self.strip = None
        monitor = xbmc.Monitor()
        try:
            self.show()
            while not self.done and monotonic() < self.deadline and self.valid():
                if monitor.waitForAbort(0.2):
                    break
                if self.strip is not None:
                    self.mark()
        except RuntimeError:
            xbmc.log("E.M.P. Scope: chapter playback ended", xbmc.LOGDEBUG)
        finally:
            self.close()


def open_strip(source):
    if source == "up":
        if xbmc.getCondVisibility("Player.HasVideo"):
            xbmc.executebuiltin("Action(ChapterOrBigStepForward)")
        return
    home = xbmcgui.Window(10000)
    item = active_id(home)
    if home.getProperty(OPEN):
        return
    rows = cached(home) if item and home.getProperty(OWNER).startswith(item + "-") else None
    if not rows:
        if source == "osd":
            xbmc.executebuiltin("ActivateWindow(videobookmarks)")
        elif xbmc.getCondVisibility("Player.HasVideo"):
            xbmc.executebuiltin("Action(ChapterOrBigStepBack)")
        return
    owner = home.getProperty(OWNER)
    home.setProperty(OPEN, owner)
    try:
        dialog = ChapterStrip("script-empscope-chapters.xml", xbmcaddon.Addon().getAddonInfo("path"))
        dialog.present(home, item, rows)
    finally:
        if home.getProperty(OPEN) == owner:
            home.clearProperty(OPEN)
