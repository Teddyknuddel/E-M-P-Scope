import re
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
        self.home.clearProperty(START_PROPERTY)

    def onPlayBackStarted(self):
        self.pending_return = None

    def onAVStarted(self):
        self.pending_return = None
        self.active_episode = None
        self.started_video = self.isPlayingVideo()
        self.track_episode()

    def track_episode(self):
        if not self.started_video or self.active_episode:
            return
        request = self.home.getProperty(START_PROPERTY)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", request):
            return
        if self.home.getProperty(EMBY_PLAYING_ID) != request:
            return
        self.home.clearProperty(START_PROPERTY)
        self.active_episode = request
        xbmc.log("E.M.P. Scope: Episode playback tracked", xbmc.LOGINFO)

    def onPlayBackEnded(self):
        self.finish("ended")

    def onPlayBackStopped(self):
        self.finish("stopped")

    def onPlayBackError(self):
        self.started_video = False
        self.home.clearProperty(START_PROPERTY)
        self.active_episode = None
        self.pending_return = None

    def finish(self, outcome):
        self.track_episode()
        self.started_video = False
        if self.active_episode:
            self.pending_return = (self.active_episode, outcome, monotonic())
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
        if request and self.isPlayingVideo():
            self.track_episode()
        pending = self.pending_return
        if pending is None:
            return
        item_id, outcome, finished = pending
        if now - finished >= 10:
            self.pending_return = None
            xbmc.log("E.M.P. Scope: Episode return timed out waiting for the Kodi window", xbmc.LOGWARNING)
            return
        if now - finished < 2 or self.isPlaying() or request:
            return
        window_id = xbmcgui.getCurrentWindowId()
        if 10000 <= window_id < 12000 and can_return(window_id, item_id):
            self.pending_return = None
            xbmc.log("E.M.P. Scope: Reopening episode details", xbmc.LOGINFO)
            xbmc.executebuiltin(f"RunScript({DETAILS_ADDON},return-to-episode,{item_id},{outcome},{window_id})")


def episode_number(item):
    season = item.get("ParentIndexNumber")
    number = item.get("IndexNumber")
    if type(season) is int and season >= 0 and type(number) is int and number >= 0:
        return season, number
    return None


def next_episode_id(item_id, *, session=None, episode=None):
    if session is None:
        session = emby_session()
    if not session:
        return None
    server, user_id, token = session
    opener = build_opener(NoRedirect())
    if episode is None:
        episode = fetch_item(server, user_id, token, item_id, opener)
    series_id = str(episode.get("SeriesId") or "")
    position = episode_number(episode)
    if position is None or not re.fullmatch(r"[A-Za-z0-9_-]+", series_id):
        return None
    items = read_items(server, f"Shows/{series_id}/Episodes", token, opener,
                       UserId=user_id, IsMissing="false", IsVirtualUnAired="false",
                       EnableImages="false", EnableUserData="false")
    candidates = []
    for item in items:
        candidate_id = str(item.get("Id") or "")
        number = episode_number(item)
        if (number and number > position and (number[0] == 0) == (position[0] == 0)
                and re.fullmatch(r"[A-Za-z0-9_-]+", candidate_id)):
            candidates.append((number, candidate_id))
    return min(candidates)[1] if candidates else None


def return_to_episode(item_id, completed, window_id):
    player = xbmc.Player()

    def can_open():
        return not player.isPlaying() and can_return(window_id, item_id)

    if not re.fullmatch(r"[A-Za-z0-9_-]+", item_id) or not can_open():
        return
    target = item_id
    if completed:
        try:
            target = next_episode_id(item_id) or item_id
        except (ValueError, OSError):
            xbmc.log("E.M.P. Scope: Could not find the next episode", xbmc.LOGWARNING)
    if can_open():
        open_episode_info(target, can_open)
