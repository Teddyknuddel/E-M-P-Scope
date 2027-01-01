import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlencode
from uuid import uuid4

import xbmc
import xbmcgui
import xbmcplugin

from collection import emby_session, embycon_content_url, find_extras
from episode_playback import episode_neighbors
from film_versions import film_options, set_film_options
from media_info import hdr_label, rate, read_emby_item


TICKS = 10_000_000


def number(value):
    return value if type(value) in (int, float) and value > 0 else 0


def tag_names(values):
    names = []
    for value in values:
        name = value.get("Name") if isinstance(value, dict) else value
        if isinstance(name, str) and name.strip() and name.strip() not in names:
            names.append(name.strip())
    return names


def stream_summary(item):
    source = next(iter(item.get("MediaSources") or []), item)
    streams = source.get("MediaStreams") or item.get("MediaStreams") or []
    groups = {}
    for kind in ("video", "audio", "subtitle"):
        tracks = [stream for stream in streams if str(stream.get("Type", "")).lower() == kind]
        if tracks:
            groups[kind] = next((stream for stream in tracks if stream.get("IsDefault")), tracks[0])
    video, audio = groups.get("video", {}), groups.get("audio", {})
    height = number(video.get("Height"))
    resolution = ("4K" if height >= 1500 else "FullHD" if height >= 900
                  else f"{height}p" if height else "")
    depth = number(video.get("BitDepth"))
    video_info = " · ".join(filter(None, (resolution, str(video.get("Codec") or "").upper(),
                                           f"{depth} Bit" if depth else "", hdr_label(video, True))))
    audio_info = audio.get("DisplayTitle") or str(audio.get("Codec") or "").upper()
    lines = []
    for heading, description, stream in (("Video", video_info, video), ("Audio", audio_info, audio)):
        if description:
            bitrate = rate(stream.get("BitRate"))
            lines.append(f"{heading}: {description}" + (f" [{bitrate}]" if bitrate else ""))
    tracks = "     ".join(
        f"{label}  {groups[kind]['DisplayTitle']}"
        for kind, label in (("video", "Video"), ("audio", "Audio"), ("subtitle", "Untertitel"))
        if kind in groups and groups[kind].get("DisplayTitle")
    )
    return "  |  ".join(lines), tracks


def logo_url(item, item_id, server, kind):
    item_logo = (item.get("ImageTags") or {}).get("Logo")
    if item_logo and kind == "movie":
        owner, tag = item_id, item_logo
    else:
        owner = str(item.get("ParentLogoItemId") or item.get("SeriesId") or "")
        tag = item.get("ParentLogoImageTag")
    if tag and re.fullmatch(r"[A-Za-z0-9_-]+", owner):
        return f"{server}/emby/Items/{owner}/Images/Logo?{urlencode({'Tag': tag, 'MaxWidth': 640})}"
    return ""


def kodi_times(kind):
    duration = xbmc.getInfoLabel("ListItem.Duration(secs)")
    duration = int(duration) if duration.isdecimal() else 0
    position = 0
    item_id = xbmc.getInfoLabel("ListItem.DBID")
    if item_id.isdecimal():
        response = json.loads(xbmc.executeJSONRPC(json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": f"VideoLibrary.Get{kind.title()}Details",
            "params": {f"{kind}id": int(item_id), "properties": ["runtime", "resume"]},
        })))
        item = response.get("result", {}).get(f"{kind}details", {})
        duration = number(item.get("runtime")) or duration
        position = number((item.get("resume") or {}).get("position"))
    return duration, position


def movie_status(item):
    """Use the current Emby user's explicit flag, even after marking unwatched."""
    user = item.get("UserData") or {}
    played = user.get("Played")
    if type(played) is not bool:
        if type(user.get("PlayCount")) is not int:
            return None
        played = user["PlayCount"] > 0
    ticks = number(user.get("PlaybackPositionTicks"))
    duration = number(item.get("RunTimeTicks"))
    percent = 100 * ticks / duration if ticks and duration else number(user.get("PlayedPercentage"))
    if 0 < percent < 100 and (ticks or not played):
        progress = f"{max(1, int(percent))} % angesehen"
        return "Gesehen · " + progress if played else progress
    return "Gesehen" if played else ""


def show_header(kind):
    if kind not in ("movie", "episode"):
        return
    window = xbmcgui.Window(12003)
    token = uuid4().hex
    window.setProperty("ScopeDetailToken", token)
    item_id = xbmc.getInfoLabel("ListItem.Property(id)")
    path = xbmc.getInfoLabel("ListItem.FileNameAndPath")
    monitor = xbmc.Monitor()

    def current():
        return (window.getProperty("ScopeDetailToken") == token
                and xbmc.getCondVisibility("Window.IsVisible(movieinformation)")
                and xbmc.getInfoLabel("ListItem.Property(id)") == item_id
                and xbmc.getInfoLabel("ListItem.FileNameAndPath") == path)

    duration, position = kodi_times(kind)
    if re.fullmatch(r"[A-Za-z0-9_-]+", item_id) and any(
        xbmc.getInfoLabel(f"ListItem.{attribute}").startswith("plugin://plugin.video.embycon")
        for attribute in ("Path", "FolderPath", "FileNameAndPath")
    ):
        session = None
        try:
            session = emby_session()
            fields = "Path,MediaSources" if kind == "movie" else ""
            item = read_emby_item(item_id, fields=fields) if session else {}
            if item and current():
                duration = number(item.get("RunTimeTicks")) / TICKS or duration
                position = number((item.get("UserData") or {}).get("PlaybackPositionTicks")) / TICKS or position
                if kind == "movie":
                    status = movie_status(item)
                    # Only fall back to Kodi when Emby supplied no status.
                    window.setProperty("ScopeMovieUnplayed", "1" if status == "" else "")
                    window.setProperty("ScopeMovieStatus", status or "")
                tech, tracks = stream_summary(item)
                window.setProperty("ScopeDetailTech", tech)
                window.setProperty("ScopeDetailTracks", tracks)
                window.setProperty("ScopeDetailLogo", logo_url(item, item_id, session[0], kind))
                tags = tag_names(item.get("TagItems") or item.get("Tags") or [])
                if tags:
                    window.setProperty("ScopeDetailTagData", json.dumps(tags))
                    window.setProperty("ScopeDetailTagToken", token)
                if kind == "movie":
                    choice_kind, choices = film_options(session, item, item_id)
                    if current():
                        set_film_options(window, item_id, choice_kind, choices)
                elif kind == "episode":
                    previous, following = episode_neighbors(item_id, session=session, episode=item)
                    if previous and current():
                        window.setProperty("ScopeDetailPreviousEpisode", previous)
                        window.setProperty("ScopeDetailPreviousEpisodeFor", item_id)
                    if following and current():
                        window.setProperty("ScopeDetailNextEpisode", following)
                        window.setProperty("ScopeDetailNextEpisodeFor", item_id)
        except (OSError, RuntimeError, ValueError):
            xbmc.log("E.M.P. Scope: Emby-Detaildaten nicht verfügbar", xbmc.LOGDEBUG)

        if kind == "movie" and session and current():
            try:
                extras = find_extras(*session, item_id)
                if extras and current():
                    window.setProperty("ScopeDetailExtrasItem", item_id)
            except (OSError, RuntimeError, ValueError):
                xbmc.log("E.M.P. Scope Detailansicht: Emby-Extras konnten nicht geladen werden",
                         xbmc.LOGWARNING)

    if not duration:
        return
    remaining = duration - position if 0 < position < duration else duration
    while current():
        end = datetime.now() + timedelta(seconds=remaining)
        window.setProperty("ScopeDetailEnd", end.strftime("%H:%M"))
        if monitor.waitForAbort(5):
            break


def stored_tags(token):
    window = xbmcgui.Window(12003)
    if token and window.getProperty("ScopeDetailTagToken") == token:
        return json.loads(window.getProperty("ScopeDetailTagData") or "[]")
    return []


def tag_directory(handle, token):
    try:
        entries = []
        for index, name in enumerate(stored_tags(token)):
            item = xbmcgui.ListItem(label=name, offscreen=True)
            item.setProperty("ScopeTagIndex", str(index))
            entries.append((tag_target(name), item, True))
        xbmcplugin.addDirectoryItems(handle, entries)
    finally:
        xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def tag_target(name):
    return embycon_content_url(
        "Videos", "Users/{userid}/Items", Recursive="true",
        IncludeItemTypes="Movie,Series,Episode", Tags=name, SortBy="SortName",
    ) + "&use_cache=false"


def select_tag(token, index):
    tags = stored_tags(token)
    if not index.isdecimal() or not 0 <= int(index) < len(tags):
        return
    target = tag_target(tags[int(index)])
    xbmc.executebuiltin("Dialog.Close(movieinformation,true)", True)
    xbmc.executebuiltin(f'ActivateWindow(Videos,"{target}",return)')
