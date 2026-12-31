import json
import re
from base64 import b64decode
from time import monotonic
from urllib.request import build_opener

import xbmc
import xbmcgui

from collection import NoRedirect, emby_session, fetch_item, open_episode_info, read_items


START_PROPERTY = "EmpScopeEpisodePlayback"
EMBY_PLAYING_ID = "plugin.video.embycon-currently_playing_id"
DETAILS_ADDON = "script.embuary.scope.detailansicht"
NO_DIALOG = 9999
VIDEO_INFO = 12003
UP_NEXT_SENDER = "upnextprovider.SIGNAL"
UP_NEXT_METHOD = "Other.embycon_play_action"
UP_NEXT_TIMEOUT = 60
OFFER_SENDER = "embycon.SIGNAL"
OFFER_METHOD = "Other.upnext_data"
OFFER_DIALOG = "service.upnext.dialog"


def can_return(window_id, item_id):
    if xbmc.getSkinDir() != "skin.emp.embuary" or xbmcgui.getCurrentWindowId() != window_id:
        return False
    dialog_id = xbmcgui.getCurrentWindowDialogId()
    return dialog_id == NO_DIALOG or (
        dialog_id == VIDEO_INFO and xbmc.getInfoLabel("ListItem.Property(id)") == item_id
    )


class EpisodePlayback(xbmc.Player):
    def __init__(self, home):
        super().__init__()
        self.home = home
        self.seen_request = ""
        self.request_expires = 0
        self.started_video = False
        self.active_episode = None
        self.pending_return = None
        self.up_next = None
        self.proposal = None
        self.offered = None
        self.up_next_monitor = UpNextMonitor(self)
        self.home.clearProperty(START_PROPERTY)

    def onPlayBackStarted(self):
        if self.up_next is None:
            self.pending_return = None

    def onAVStarted(self):
        self.offered = None
        if self.up_next is None:
            self.pending_return = None
        self.active_episode = None
        self.started_video = self.isPlayingVideo()
        self.track_episode()

    def track_episode(self):
        if not self.started_video or self.active_episode:
            return
        playing = self.home.getProperty(EMBY_PLAYING_ID)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", playing):
            return
        request = self.home.getProperty(START_PROPERTY)
        if playing == request:
            self.home.clearProperty(START_PROPERTY)
        elif self.up_next is None or playing != self.up_next[0] or monotonic() >= self.up_next[1]:
            return
        self.up_next = None
        self.pending_return = None
        self.active_episode = playing
        xbmc.log("E.M.P. Scope: Episode playback tracked", xbmc.LOGINFO)

    def note_dialog(self):
        # Both Up Next prompts set the same home flag. Only the next-episode
        # window (Watch now) may change the return target.
        if not (self.active_episode and self.proposal and self.proposal[0] == self.active_episode
                and self.home.getProperty(OFFER_DIALOG).lower() == "true"):
            return
        try:
            dialog = xbmcgui.Window(xbmcgui.getCurrentWindowDialogId())
            xml = dialog.getProperty("xmlfile").lower()
            if "script-upnext-stillwatching" in xml:
                self.offered = None
                return
            if "script-upnext-upnext" not in xml:
                label = dialog.getControl(3012).getLabel()
                if not label or label != xbmc.getLocalizedString(31010):
                    if label and label == xbmc.getLocalizedString(31080):
                        self.offered = None
                    return
            self.offered = self.proposal[1]
        except (RuntimeError, ValueError, AttributeError, TypeError):
            # Kodi can destroy the popup between obtaining its ID and reading it.
            return

    def follow_up_next(self, item_id):
        # Extend only a playback chain originally started from the episode details.
        pending = self.pending_return
        previous = self.active_episode or (pending[0] if pending else None)
        if previous and item_id != previous:
            self.up_next = (item_id, monotonic() + UP_NEXT_TIMEOUT)

    def onPlayBackEnded(self):
        self.finish("ended")

    def onPlayBackStopped(self):
        self.finish("stopped")

    def onPlayBackError(self):
        self.offered = self.proposal = None
        self.started_video = False
        self.home.clearProperty(START_PROPERTY)
        self.active_episode = None
        self.pending_return = None
        self.up_next = None

    def finish(self, outcome):
        self.track_episode()
        self.started_video = False
        if self.active_episode:
            self.note_dialog()
            target = self.offered
            self.pending_return = (self.active_episode, outcome, monotonic(), target)
            if self.proposal and self.proposal[0] == self.active_episode:
                self.proposal = None
            self.offered = None
            self.active_episode = None
            xbmc.log(f"E.M.P. Scope: Episode playback {outcome}", xbmc.LOGINFO)

    def update(self):
        now = monotonic()
        request = self.home.getProperty(START_PROPERTY)
        if request != self.seen_request:
            self.seen_request = request
            self.request_expires = now + 60
        elif request and now >= self.request_expires:
            self.home.clearProperty(START_PROPERTY)
            xbmc.log("E.M.P. Scope: EmbyCon did not confirm the requested episode", xbmc.LOGWARNING)
        if self.up_next is not None and now >= self.up_next[1]:
            self.up_next = None
        if (request or self.up_next is not None) and self.isPlayingVideo():
            self.track_episode()
        self.note_dialog()
        if self.up_next is not None:
            return
        pending = self.pending_return
        if pending is None:
            return
        item_id, outcome, finished, target = pending
        if now - finished >= 10:
            self.pending_return = None
            xbmc.log("E.M.P. Scope: Episode return timed out waiting for the Kodi window", xbmc.LOGWARNING)
            return
        if self.home.getProperty("EMPNextFinalizing"):
            return
        if now - finished < 2 or self.isPlaying() or request:
            return
        window_id = xbmcgui.getCurrentWindowId()
        if 10000 <= window_id < 12000 and can_return(window_id, item_id):
            self.pending_return = None
            xbmc.log("E.M.P. Scope: Reopening episode details", xbmc.LOGINFO)
            suffix = f",{target}" if target else ""
            xbmc.executebuiltin(f"RunScript({DETAILS_ADDON},return-to-episode,{item_id},{outcome},{window_id}{suffix})")


class UpNextMonitor(xbmc.Monitor):
    def __init__(self, player):
        super().__init__()
        self.player = player

    def onNotification(self, sender, method, data):
        proposal = (sender, method) == (OFFER_SENDER, OFFER_METHOD)
        if not proposal and (sender, method) != (UP_NEXT_SENDER, UP_NEXT_METHOD):
            return
        try:
            encoded = json.loads(data)[0]
            payload = json.loads(b64decode(encoded, validate=True))
        except (ValueError, TypeError, IndexError, KeyError):
            return
        if not isinstance(payload, dict):
            return
        if proposal:
            current, following, play = (payload.get(k) for k in ("current_episode", "next_episode", "play_info"))
            if not all(isinstance(obj, dict) for obj in (current, following, play)):
                return
            source = str(current.get("episodeid") or "")
            target = str(following.get("episodeid") or "")
            if (source != target and target == str(play.get("item_id") or "")
                    and all(re.fullmatch(r"[A-Za-z0-9_-]+", v) for v in (source, target))):
                self.player.proposal = (source, target)
            return
        item_id = str(payload.get("item_id") or "")
        if re.fullmatch(r"[A-Za-z0-9_-]+", item_id):
            self.player.follow_up_next(item_id)


def episode_number(item):
    season = item.get("ParentIndexNumber")
    number = item.get("IndexNumber")
    if type(season) is int and season >= 0 and type(number) is int and number >= 0:
        return season, number
    return None


def next_episode_id(item_id, *, session=None, episode=None):
    return adjacent_episode_id(item_id, "next", session=session, episode=episode)


def adjacent_episode_id(item_id, direction, *, session=None, episode=None):
    if direction not in ("next", "previous"):
        return None
    previous, following = episode_neighbors(item_id, session=session, episode=episode)
    return following if direction == "next" else previous


def episode_neighbors(item_id, *, session=None, episode=None):
    """Resolve both detail buttons with a single series request."""
    if session is None:
        session = emby_session()
    if not session:
        return None, None
    server, user_id, token = session
    opener = build_opener(NoRedirect())
    if episode is None:
        episode = fetch_item(server, user_id, token, item_id, opener)
    series_id = str(episode.get("SeriesId") or "")
    position = episode_number(episode)
    if position is None or not re.fullmatch(r"[A-Za-z0-9_-]+", series_id):
        return None, None
    items = read_items(server, f"Shows/{series_id}/Episodes", token, opener,
                       UserId=user_id, IsMissing="false", IsVirtualUnAired="false",
                       EnableImages="false", EnableUserData="false")
    previous = following = None
    for item in items:
        candidate_id = str(item.get("Id") or "")
        number = episode_number(item)
        if (number and candidate_id != item_id and not item.get("IsMissing")
                and not item.get("IsVirtualUnaired") and item.get("LocationType") != "Virtual"
                and (number[0] == 0) == (position[0] == 0)
                and re.fullmatch(r"[A-Za-z0-9_-]+", candidate_id)):
            candidate = number, candidate_id
            if number < position and (previous is None or candidate > previous):
                previous = candidate
            elif number > position and (following is None or candidate < following):
                following = candidate
    return previous and previous[1], following and following[1]


def return_to_episode(item_id, completed, window_id, offered=None):
    player = xbmc.Player()
    home = xbmcgui.Window(10000)

    def can_open():
        return (not player.isPlaying() and not home.getProperty(START_PROPERTY)
                and not home.getProperty("EMPNextFinalizing") and can_return(window_id, item_id))

    if not re.fullmatch(r"[A-Za-z0-9_-]+", item_id) or not can_open():
        return
    target = item_id
    # Resolve the successor even when no preview was displayed. A zero
    # resume point alone is also common after stopping in the first minute.
    try:
        session = emby_session()
        if session:
            server, user_id, token = session
            item = fetch_item(server, user_id, token, item_id, build_opener(NoRedirect()))
            data = item.get("UserData") or {}
            position = data.get("PlaybackPositionTicks", 0)
            duration = item.get("RunTimeTicks") or 0
            finished = (completed or (data.get("Played") is True and position == 0)
                        or (duration > 0 and position is not None and position >= duration))
            if finished and can_open():
                target = next_episode_id(item_id, session=session, episode=item) or item_id
    except (ValueError, TypeError, OSError, AttributeError):
        xbmc.log("E.M.P. Scope: Could not resolve next episode", xbmc.LOGWARNING)
    if can_open():
        open_episode_info(target, can_open)
