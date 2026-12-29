"""E.M.P. Next — watch for a single EmbyCon episode, never build a Kodi playlist."""
import json
import re
from math import ceil
from time import monotonic
from urllib.request import build_opener

import xbmc
import xbmcaddon
import xbmcgui

from collection import emby_session, fetch_item, NoRedirect, primary_image
from episode_playback import EMBY_PLAYING_ID, START_PROPERTY, adjacent_episode_id
from episode_jump import BUSY, notify, transfer

UP = "System.AddonIsEnabled(service.upnext)"
CHAIN = "EMPNextChain"
FINAL = "EMPNextFinalizing"
COUNT = "EMPNextCount"
visible = xbmc.getCondVisibility


def option(key, choices):
    value = xbmc.getInfoLabel("Skin.String(EMPNext" + key + ")")
    return int(value) if value in map(str, choices) else choices[0]


PERCENTAGES = tuple(range(90, 100))


def percent():
    return option("Percent", (98,) + PERCENTAGES)


def lead(duration):
    return duration * (100 - percent()) / 100


def limit():
    return option("Limit", (3, 0, 2, 4, 5, 6))


def conflict():
    if visible(UP):
        return "UpNext"
    if visible("System.AddonIsEnabled(plugin.video.embycon)"):
        addon = xbmcaddon.Addon("plugin.video.embycon")
        if (int(addon.getSetting("play_next_trigger_time") or 0) > 0
                or int(addon.getSetting("promptPlayNextEpisodePercentage") or 100) < 100):
            return "EmbyCon Play Next"
    return ""


def disable_upnext():
    payload = {"jsonrpc": "2.0", "id": 1, "method": "Addons.SetAddonEnabled",
               "params": {"addonid": "service.upnext", "enabled": False}}
    try:
        result = json.loads(xbmc.executeJSONRPC(json.dumps(payload)))
        if result.get("result") == "OK":
            monitor = xbmc.Monitor()
            for _ in range(15):
                if not visible(UP):
                    notify("UpNext deaktiviert")
                    return True
                if monitor.waitForAbort(0.1):
                    return
    except (ValueError, RuntimeError, AttributeError):
        pass
    notify("Kodi konnte UpNext nicht deaktivieren.")
    return False


def settings():
    dialog = xbmcgui.Dialog()
    while True:
        enabled = not visible("Skin.HasSetting(EMPNextOff)")
        auto = not visible("Skin.HasSetting(EMPNextManual)")
        block = conflict()
        labels = ["E.M.P. Next  ·  " + ("Ein" if enabled else "Aus"),
                  "Automatisch nach Folgenende  ·  " + ("Ein" if auto else "Aus"),
                  f"Vorschau ab  ·  {percent()} % der Laufzeit",
                  "Schauen Sie noch?  ·  " + (f"nach {limit()} Folgen" if limit() else "Aus")]
        if block == "EmbyCon Play Next":
            labels.append("EmbyCon-Einstellungen öffnen")
        index = dialog.select("E.M.P. Next" + ("  ·  Vorschau pausiert wegen " + block if block else ""), labels)
        if index < 0:
            return
        if index < 2:
            xbmc.executebuiltin("Skin.ToggleSetting(EMPNext" + ("Off" if index == 0 else "Manual") + ")", True)
        elif index in (2, 3):
            values = PERCENTAGES if index == 2 else [0, 2, 3, 4, 5, 6]
            if index == 2:
                options = [f"{n} %" + ("  ·  Empfohlen" if n == 98 else "") for n in values]
                choice = dialog.select("Vorschau ab", options, preselect=values.index(percent()))
            else:
                choice = dialog.select(labels[index], [str(n) if n else "Aus" for n in values])
            if choice >= 0:
                key = "Percent" if index == 2 else "Limit"
                xbmc.executebuiltin(f"Skin.SetString(EMPNext{key},{values[choice]})", True)
        else:
            xbmcaddon.Addon("plugin.video.embycon").openSettings()
            return


def chain_count(value, source):
    try:
        item, count, expires = value.split(":")
        if item == source and monotonic() < float(expires):
            return max(1, int(count) + 1)
    except ValueError:
        pass
    return 1


class Scheduler:
    def __init__(self, home, player):
        self.home, self.player = home, player
        self.setup_checked = False
        self.source = ""
        self.shown = False
        for key in (FINAL, BUSY, CHAIN):
            home.clearProperty(key)

    def tick(self):
        try:
            if not self.setup_checked:
                self.setup_checked = True
                if not visible("Skin.HasSetting(EMPNextUpNextHandled)"):
                    if not visible(UP) or disable_upnext():
                        xbmc.executebuiltin("Skin.SetBool(EMPNextUpNextHandled)", True)
            self.check()
        except (RuntimeError, ValueError, TypeError, OSError):
            # Kodi can release its player between two calls.
            return

    def check(self):
        home, player = self.home, self.player
        source = home.getProperty(EMBY_PLAYING_ID) if player.isPlayingVideo() else ""
        if self.source != source:
            self.source, self.shown = source, False
            if source:
                home.setProperty(COUNT, str(chain_count(home.getProperty(CHAIN), source)))
                home.clearProperty(CHAIN)
        if (not re.fullmatch(r"[A-Za-z0-9_-]+", source) or self.shown or home.getProperty(BUSY)
                or visible("Skin.HasSetting(EMPNextOff)") or not visible("VideoPlayer.Content(episodes)")
                or not visible("Window.IsActive(fullscreenvideo)") or visible("Integer.IsGreater(Playlist.Length(video),1)")):
            return
        duration = player.getTotalTime()
        left = duration - player.getTime()
        if duration <= 0 or not 1 < left <= min(duration / 2, lead(duration) + 15) or conflict():
            return
        self.shown = True
        xbmc.executebuiltin(f"RunScript(script.embuary.scope.detailansicht,next-preview,{source})")


class Watch(xbmc.Player):
    outcome = None

    def onPlayBackEnded(self):
        self.outcome = "ended"

    def onPlayBackStopped(self):
        self.outcome = "stop"

    def onPlayBackError(self):
        self.outcome = "stop"

    def onPlayBackStarted(self):
        self.outcome = "stop"


class Card(xbmcgui.WindowXMLDialog):
    choice = None

    def onClick(self, controlId):
        actions = {701: "play", 702: "stop", 703: "cancel"}
        if controlId in actions:
            self.choice = actions[controlId]

    def onAction(self, action):
        if action.getId() in (10, 92, 216):
            self.choice = "cancel"
        elif action.getId() == 13:
            self.choice = "stop"
        elif action.getId() in (12, 79):
            xbmc.Player().pause()


def preview(source):
    home = xbmcgui.Window(10000)
    if (not re.fullmatch(r"[A-Za-z0-9_-]+", source) or home.getProperty(BUSY)
            or home.getProperty(EMBY_PLAYING_ID) != source):
        return
    home.setProperty(BUSY, "preview")
    try:
        present(home, Watch(), xbmc.Monitor(), source)
    except (ValueError, OSError, TypeError, RuntimeError, AttributeError):
        xbmc.log("E.M.P. Next: Vorschau nicht verfügbar", xbmc.LOGWARNING)
    finally:
        home.clearProperty(FINAL)
        home.clearProperty(BUSY)


def present(home, player, monitor, source):
    session = emby_session()
    if not session or not player.isPlayingVideo() or conflict() or visible("Skin.HasSetting(EMPNextOff)"):
        return
    path = player.getPlayingFile()
    server, user, token = session
    opener = build_opener(NoRedirect())
    item = fetch_item(server, user, token, source, opener)
    if item.get("Type") != "Episode":
        return
    target = adjacent_episode_id(source, "next", session=session, episode=item)
    if not target:
        return
    nxt = fetch_item(server, user, token, target, opener, "Overview")
    if nxt.get("Type") != "Episode" or nxt.get("SeriesId") != item.get("SeriesId"):
        return
    count = int(home.getProperty(COUNT) or 1)
    ask = bool(limit() and count >= limit())
    auto = not ask and not visible("Skin.HasSetting(EMPNextManual)")
    card = Card("script-emp-next.xml", xbmcaddon.Addon().getAddonInfo("path"))
    card.setProperty("Heading", "Schauen Sie noch?" if ask else "E.M.P. NEXT")
    card.setProperty("Title", "S%02d E%02d  ·  %s" % (
        nxt["ParentIndexNumber"], nxt["IndexNumber"], nxt.get("Name", "")))
    card.setProperty("Show", nxt.get("SeriesName") or item.get("SeriesName") or "")
    card.setProperty("Story", nxt.get("Overview") or "")
    card.setProperty("Art", primary_image(server, target, (nxt.get("ImageTags") or {}).get("Primary"), 800))
    threshold = lead(player.getTotalTime())
    shown = False
    seconds = 0
    try:
        while not monitor.waitForAbort(0.2):
            if player.outcome or card.choice:
                break
            if (not player.isPlayingVideo() or home.getProperty(EMBY_PLAYING_ID) != source):
                for _ in range(10):
                    if player.outcome or monitor.waitForAbort(0.1):
                        break
                break
            try:
                if player.getPlayingFile() != path or visible(UP) or visible("Skin.HasSetting(EMPNextOff)"):
                    return
                seconds = player.getTime()
                left = player.getTotalTime() - seconds
            except RuntimeError:
                # The last video frame can disappear just before Kodi delivers the end callback.
                for _ in range(10):
                    if player.outcome or monitor.waitForAbort(0.1):
                        break
                break
            if left > threshold + 20 or (shown and left > threshold + 2):
                return
            if not shown and left <= threshold:
                if not visible("Window.IsActive(fullscreenvideo)") or xbmcgui.getCurrentWindowDialogId() != 9999:
                    continue
                home.setProperty(FINAL, source)
                card.show()
                shown = True
            if shown:
                prefix = "Automatischer Start in " if auto else "Folgenende in "
                card.setProperty("Clock", prefix + str(max(0, ceil(left))) + " s")
    finally:
        card.close()
    if (not shown or monitor.abortRequested() or conflict() or session != emby_session()
            or home.getProperty(START_PROPERTY) or xbmc.getSkinDir() != "skin.emp.embuary"):
        return
    ended = player.outcome == "ended"
    if not ended and (player.outcome or not player.isPlayingVideo()
                      or home.getProperty(EMBY_PLAYING_ID) != source or player.getPlayingFile() != path):
        return
    if card.choice == "stop" and not ended:
        player.stop()
    elif card.choice == "play" or (card.choice is None and ended and auto):
        transfer(home, player, monitor, source, target, session, seconds,
                 ended=ended, count=0 if ask else count)
