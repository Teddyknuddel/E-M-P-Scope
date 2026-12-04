import json
import re
from datetime import timedelta
from time import monotonic
from urllib.error import URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from chapter_images import fill_chapter_images
from details import COLLECTION_MARKER, COLLECTION_VIEW, is_embuary_4k


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def embycon_content_url(media_type, endpoint, **filters):
    query = urlencode({"Fields": "{field_filters}", "format": "json", **filters},
                      safe="{},")
    nested_url = quote(f"{{server}}/emby/{endpoint}?{query}")
    return f"plugin://plugin.video.embycon/?mode=GET_CONTENT&media_type={media_type}&url={nested_url}"


def read_items(server, endpoint, token, opener, **filters):
    request = Request(f"{server}/emby/{endpoint}?{urlencode(filters)}", headers={"X-Emby-Token": token})
    with opener.open(request, timeout=4) as response:
        return json.load(response).get("Items") or []


def primary_image(server, item_id, tag, width):
    if not tag:
        return ""
    return f"{server}/emby/Items/{item_id}/Images/Primary?{urlencode({'Tag': tag, 'MaxWidth': width})}"


def fetch_item(server, user_id, token, item_id, opener, fields=None):
    params = {"UserId": user_id, "Ids": item_id, "GroupItemsIntoCollections": "false"}
    if fields:
        params["Fields"] = fields
    params = urlencode(params)
    request = Request(f"{server}/emby/Items?{params}", headers={"X-Emby-Token": token})
    with opener.open(request, timeout=4) as response:
        items = json.load(response).get("Items") or []
    return next((item for item in items if str(item.get("Id")) == item_id), {})


def collection_cards(server, user_id, token, movie_id, opener=None):
    opener = opener or build_opener(NoRedirect())
    movie = fetch_item(server, user_id, token, movie_id, opener, "Collections")
    memberships = {}
    for collection in movie.get("Collections") or []:
        collection_id = str(collection.get("Id") or "")
        if re.fullmatch(r"[A-Za-z0-9_-]+", collection_id):
            memberships[collection_id] = str(collection.get("Name") or "Kollektion")
    if not memberships:
        return []
    try:
        items = read_items(server, "Items", token, opener, UserId=user_id, Ids=",".join(memberships),
                           IncludeItemTypes="BoxSet", Recursive="true")
    except (ValueError, OSError):
        items = []
    images = {str(item.get("Id")): (item.get("ImageTags") or {}).get("Primary") for item in items}
    return [(collection_id, name, primary_image(server, collection_id, images.get(collection_id), 380))
            for collection_id, name in memberships.items()]


def episode_card_status(episode):
    user_data = episode.get("UserData") or {}
    if user_data.get("Played") is True:
        return "Gesehen"
    position = user_data.get("PlaybackPositionTicks") or 0
    duration = episode.get("RunTimeTicks") or 0
    if 0 < position < duration:
        return f"{max(1, position * 100 // duration)} %"
    return ""


def season_cards(server, user_id, token, season_id, series_id, opener):
    filters = {"UserId": user_id, "EnableUserData": "true", "IsMissing": "false", "IsVirtualUnAired": "false"}
    if series_id:
        items = read_items(server, f"Shows/{series_id}/Episodes", token, opener, SeasonId=season_id, **filters)
    else:
        items = read_items(server, "Items", token, opener, ParentId=season_id, IncludeItemTypes="Episode", **filters)
    cards = []
    for item in items:
        item_id = str(item.get("Id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", item_id):
            continue
        title = item.get("Name") or "Episode"
        number = item.get("IndexNumber")
        known_number = type(number) is int and number >= 0
        label = f"{number}. {title}" if known_number else title
        tag = (item.get("ImageTags") or {}).get("Primary")
        cards.append((number if known_number else float("inf"),
                      (item_id, label, primary_image(server, item_id, tag, 640), episode_card_status(item))))
    return [card for _, card in sorted(cards, key=lambda entry: entry[0])]


def find_season(server, user_id, token, episode_id, opener=None, *, include_poster=True):
    opener = opener or build_opener(NoRedirect())
    episode = fetch_item(server, user_id, token, episode_id, opener)
    season_id = str(episode.get("SeasonId") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", season_id):
        return None
    series_id = str(episode.get("SeriesId") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", series_id):
        series_id = ""
    season = {}
    if include_poster:
        try:
            season = fetch_item(server, user_id, token, season_id, opener)
        except (ValueError, OSError):
            xbmc.log("E.M.P. Scope Detailansicht: Staffelposter konnte nicht geladen werden", xbmc.LOGWARNING)
    number = episode.get("ParentIndexNumber", season.get("IndexNumber"))
    headline = f"Mehr von Staffel {number}" if type(number) is int and number >= 0 else "Mehr aus dieser Staffel"
    tag = (season.get("ImageTags") or {}).get("Primary")
    poster = ""
    if season.get("Type") == "Season" and tag:
        params = urlencode({"Tag": tag, "MaxWidth": 640, "MaxHeight": 960})
        poster = f"{server}/emby/Items/{season_id}/Images/Primary?{params}"
    try:
        cards = season_cards(server, user_id, token, season_id, series_id, opener)
    except (ValueError, OSError):
        xbmc.log("E.M.P. Scope Detailansicht: Staffelfolgen konnten nicht geladen werden", xbmc.LOGWARNING)
        cards = []
    return cards, headline, poster


def chapter_file_path(item, server, user_id, token, item_id, opener):
    sources = item.get("MediaSources") or []
    if len(sources) > 1:
        # The detail view does not yet know which version the user will play.
        return ""
    if len(sources) == 1:
        path = accessible_chapter_path(sources[0].get("Path"))
        if path:
            return path

    params = urlencode({"UserId": user_id})
    request = Request(f"{server}/emby/Items/{item_id}/PlaybackInfo?{params}",
                      headers={"X-Emby-Token": token})
    try:
        with opener.open(request, timeout=4) as response:
            sources = json.load(response).get("MediaSources") or []
    except (OSError, ValueError):
        return ""
    if len(sources) != 1:
        return ""
    return accessible_chapter_path(sources[0].get("Path"))


def accessible_chapter_path(value):
    path = (value or "").strip().replace("\\", "/")
    if path.startswith("//"):
        path = "smb://" + path[2:]
    if not (path.startswith(("/", "smb://")) or re.match(r"[A-Za-z]:/", path)):
        return ""
    if xbmcvfs.exists(path):
        return path
    return ""


def find_chapters(server, user_id, token, item_id, opener=None, *, on_progress=None,
                  keep_generating=None, capture=True):
    opener = opener or build_opener(NoRedirect())
    item = fetch_item(server, user_id, token, item_id, opener, "Chapters,MediaSources")
    chapters = []
    for position, chapter in enumerate(item.get("Chapters") or []):
        if chapter.get("MarkerType") not in (None, "", "Chapter", 0):
            continue
        ticks = chapter.get("StartPositionTicks")
        if type(ticks) is not int or ticks < 0:
            continue
        index = chapter.get("ChapterIndex", position)
        name = (chapter.get("Name") or "").strip() or f"Kapitel {len(chapters) + 1}"
        tag = chapter.get("ImageTag")
        image_url = ""
        if type(index) is int and index >= 0 and tag:
            params = urlencode({"Tag": tag, "MaxWidth": 380})
            image_url = f"{server}/emby/Items/{item_id}/Images/Chapter/{index}?{params}"
        chapters.append((ticks, name, image_url))

    chapters.sort(key=lambda chapter: chapter[0])
    if any(not image for _, _, image in chapters):
        path = chapter_file_path(item, server, user_id, token, item_id, opener)
        if path:
            runtime = item.get("RunTimeTicks")
            return fill_chapter_images(path, chapters, runtime if type(runtime) is int else None,
                                       on_progress=on_progress, keep_generating=keep_generating,
                                       capture=capture)
    return chapters


def choose_chapter(dialog, item_id, chapters):
    if not chapters:
        dialog.ok("Kapitel", "Für diesen Titel sind in Emby keine Kapitel hinterlegt.")
        return
    entries = []
    for ticks, name, image_url in chapters:
        entry = xbmcgui.ListItem(label=name, label2=str(timedelta(seconds=ticks // 10_000_000)),
                                 offscreen=True)
        if image_url:
            entry.setArt({"icon": image_url, "thumb": image_url})
        entries.append(entry)
    selected = dialog.select("Kapitel", entries, useDetails=True)
    if 0 <= selected < len(chapters):
        play_chapter(item_id, str(chapters[selected][0]))


def chapter_play_url(item_id, ticks):
    return "plugin://plugin.video.embycon/?" + urlencode(
        {"mode": "PLAY", "item_id": item_id, "auto_resume": ticks}
    )


def play_chapter(item_id, ticks):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", item_id) or not re.fullmatch(r"[0-9]+", ticks):
        return
    if xbmcgui.Window(12003).getProperty("EmpScopeDetailEpisodeId") == item_id:
        xbmcgui.Window(10000).setProperty("EmpScopeEpisodePlayback", item_id)
    xbmc.executebuiltin("Dialog.Close(movieinformation,true)", True)
    xbmc.executebuiltin(f"PlayMedia({chapter_play_url(item_id, ticks)})")


def show_extras(item_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", item_id):
        return
    query = urlencode({
        "url": f"{{server}}/emby/Users/{{userid}}/Items/{item_id}/SpecialFeatures",
        "mode": "GET_CONTENT",
        "media_type": "Videos",
    })
    xbmc.executebuiltin("Dialog.Close(movieinformation,true)", True)
    xbmc.executebuiltin(f"ActivateWindow(Videos,plugin://plugin.video.embycon/?{query},return)")


def related_target(kind, item_id):
    if kind == "collections":
        url = embycon_content_url("Movies", "Users/{userid}/Items", ParentId=item_id,
                                  IsMissing="false", IsVirtualUnAired="false", SortBy="PremiereDate")
        return f"{url}&{COLLECTION_MARKER}"
    return "plugin://plugin.video.embycon/?" + urlencode({"mode": "PLAY", "item_id": item_id})


def episode_info_item(server, item_id, episode):
    title = episode.get("Name") or "Episode"
    path = related_target("episodes", item_id)
    item = xbmcgui.ListItem(label=title, path=path, offscreen=True)
    item.setProperties({"id": item_id, "ItemType": "Episode", "IsPlayable": "true"})
    video = item.getVideoInfoTag()
    video.setMediaType("episode")
    video.setFilenameAndPath(path)
    video.setTitle(title)
    video.setTvShowTitle(episode.get("SeriesName") or "")
    video.setPlot(episode.get("Overview") or "")
    video.setTagLine(next(iter(episode.get("Taglines") or []), ""))
    video.setMpaa(episode.get("OfficialRating") or "")
    video.setGenres(episode.get("Genres") or [])
    for key, setter in (("IndexNumber", video.setEpisode), ("ParentIndexNumber", video.setSeason),
                        ("ProductionYear", video.setYear)):
        value = episode.get(key)
        if type(value) is int and value >= 0:
            setter(value)
    people = episode.get("People") or []
    video.setDirectors([person["Name"] for person in people if person.get("Type") == "Director" and person.get("Name")])
    video.setWriters([person["Name"] for person in people if person.get("Type") == "Writer" and person.get("Name")])

    user_data = episode.get("UserData") or {}
    duration = (episode.get("RunTimeTicks") or 0) / 10_000_000
    position = (user_data.get("PlaybackPositionTicks") or 0) / 10_000_000
    video.setDuration(int(duration))
    video.setPlaycount(int(user_data.get("Played") is True))
    if 0 < position < duration:
        video.setResumePoint(position, duration)

    art = {}
    episode_tag = (episode.get("ImageTags") or {}).get("Primary")
    if episode_tag:
        art["thumb"] = primary_image(server, item_id, episode_tag, 1280)
    series_id = str(episode.get("SeriesId") or "")
    if re.fullmatch(r"[A-Za-z0-9_-]+", series_id) and episode.get("SeriesPrimaryImageTag"):
        art["tvshow.poster"] = primary_image(server, series_id, episode["SeriesPrimaryImageTag"], 640)
    backdrop_id = str(episode.get("ParentBackdropItemId") or "")
    backdrop_tags = episode.get("ParentBackdropImageTags") or []
    if backdrop_tags and re.fullmatch(r"[A-Za-z0-9_-]+", backdrop_id):
        query = urlencode({"Tag": backdrop_tags[0], "MaxWidth": 1920})
        art["tvshow.fanart"] = f"{server}/emby/Items/{backdrop_id}/Images/Backdrop/0?{query}"
    item.setArt(art)
    return item


def open_episode_info(item_id, can_open=None):
    try:
        session = emby_session()
        if session:
            server, user_id, token = session
            episode = fetch_item(server, user_id, token, item_id, build_opener(NoRedirect()),
                                 "Overview,Taglines,Genres,People")
            if can_open is not None and not can_open():
                return
            if episode.get("Type") == "Episode":
                item = episode_info_item(server, item_id, episode)
                xbmc.executebuiltin("Dialog.Close(movieinformation,true)", True)
                if xbmcgui.Dialog().info(item):
                    return
    except (ValueError, OSError):
        xbmc.log("E.M.P. Scope Detailansicht: Episodendetails konnten nicht geladen werden", xbmc.LOGWARNING)
    xbmcgui.Dialog().notification("E.M.P. Scope Detailansicht", "Die Episodendetails konnten nicht geöffnet werden.")


def select_related(kind, item_id):
    if kind not in ("collections", "episodes") or not re.fullmatch(r"[A-Za-z0-9_-]+", item_id):
        return
    if kind == "episodes":
        open_episode_info(item_id)
        return
    target = related_target(kind, item_id)
    xbmc.executebuiltin("Dialog.Close(movieinformation,true)", True)
    xbmc.executebuiltin(f'ActivateWindow(Videos,"{target}",return)', True)
    if not is_embuary_4k(xbmc.getSkinDir()) or not xbmc.getCondVisibility("Window.IsActive(videos)"):
        return
    requested = urlsplit(target)
    visible = urlsplit(xbmc.getInfoLabel("Container.FolderPath"))
    if (visible.scheme == requested.scheme and visible.netloc == requested.netloc
            and parse_qs(visible.query) == parse_qs(requested.query)):
        xbmc.executebuiltin(f"Container.SetViewMode({COLLECTION_VIEW})")


def emby_session():
    home = xbmcgui.Window(10000)
    if not xbmc.getCondVisibility("System.HasAddon(plugin.video.embycon)"):
        return
    settings = xbmcaddon.Addon("plugin.video.embycon")
    user_id = home.getProperty("plugin.video.embycon-userid")
    token = home.getProperty("plugin.video.embycon-AccessToken")
    host = settings.getSetting("ipaddress").strip()
    port = settings.getSetting("port").strip()
    scheme = "https" if settings.getSetting("protocol") == "1" else "http"
    if not (host and port.isdecimal() and user_id and token):
        return
    if ":" in host and not host.startswith("["):
        host = "[" + host + "]"
    server = f"{scheme}://{host}:{port}"
    address = urlsplit(server)
    if not address.hostname or address.username or address.path or address.query or address.fragment:
        raise ValueError("Invalid Emby server address")
    return server, user_id, token


def show_chapter_row(session, item_id):
    dialog = xbmcgui.Window(12003)
    home = xbmcgui.Window(10000)
    monitor = xbmc.Monitor()
    player = xbmc.Player()
    token = uuid4().hex
    home.setProperty("EmbuaryChapterWorker", token)
    last_refresh = 0

    def keep_generating():
        return (home.getProperty("EmbuaryChapterWorker") == token
                and not monitor.abortRequested() and not player.isPlayingVideo())

    def is_current():
        return (home.getProperty("EmbuaryChapterWorker") == token
                and xbmc.getCondVisibility("Window.IsVisible(movieinformation)")
                and xbmc.getInfoLabel("ListItem.Property(id)") == item_id)

    def publish(chapters, force=False):
        nonlocal last_refresh
        if not chapters or not is_current():
            return
        data = json.dumps(chapters)
        current_item = dialog.getProperty("EmbuaryChapterItem") == item_id
        if current_item:
            if dialog.getProperty("EmbuaryChapterData") == data:
                return
            if (xbmc.getCondVisibility("Control.HasFocus(620)")
                    or (not force and monotonic() - last_refresh < 15)):
                return
            # The existing skin uses this property in the chapter directory URL.
            dialog.clearProperty("EmbuaryChapterItem")
            monitor.waitForAbort(0.25)
            if not is_current():
                return
        dialog.setProperty("EmbuaryChapterData", data)
        dialog.setProperty("EmbuaryChapterItem", item_id)
        last_refresh = monotonic()

    try:
        result = find_chapters(*session, item_id, on_progress=publish, keep_generating=keep_generating)
        publish(result, force=True)
    finally:
        if home.getProperty("EmbuaryChapterWorker") == token:
            home.clearProperty("EmbuaryChapterWorker")


def show_metadata(action, item_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", item_id):
        return
    dialog = xbmcgui.Dialog() if action == "chapters" else None
    try:
        session = emby_session()
        if not session:
            if action in ("collection", "season"):
                xbmc.log(f"E.M.P. Scope Detailansicht: {action}: keine aktive EmbyCon-Sitzung", xbmc.LOGWARNING)
            if dialog:
                dialog.ok("Kapitel", "EmbyCon hat gerade keine aktive Serververbindung.")
            return
        if action == "collection":
            result = collection_cards(*session, item_id)
        elif action == "chapter-row":
            show_chapter_row(session, item_id)
            return
        elif dialog:
            choose_chapter(dialog, item_id, find_chapters(*session, item_id, capture=False))
            return
        else:
            result = find_season(*session, item_id,
                                 include_poster=not xbmc.getInfoLabel("ListItem.Art(season.poster)"))
    except (ValueError, OSError, URLError):
        xbmc.log(f"E.M.P. Scope Detailansicht: Emby-Abfrage {action} fehlgeschlagen", xbmc.LOGWARNING)
        if dialog:
            dialog.ok("Kapitel", "Die Kapitel konnten nicht von Emby geladen werden.")
        return
    if action in ("collection", "season"):
        count = len(result if action == "collection" else result[0]) if result else 0
        xbmc.log(f"E.M.P. Scope Detailansicht: {action}: {count} Eintraege geladen", xbmc.LOGINFO)
    if not result:
        return
    current_id = xbmc.getInfoLabel("ListItem.Property(id)")
    if (not xbmc.getCondVisibility("Window.IsVisible(movieinformation)")
            or (current_id and current_id != item_id)):
        return
    window = xbmcgui.Window(12003)
    if action == "collection":
        window.setProperty("EmbuaryDetailsCollectionData", json.dumps(result))
        window.setProperty("EmbuaryDetailsMovieId", item_id)
    else:
        cards, headline, poster = result
        window.setProperty("EmbuaryDetailsSeasonHeadline", headline)
        window.setProperty("EmbuaryDetailsSeasonPoster", poster)
        window.setProperty("EmbuaryDetailsSeasonData", json.dumps(cards) if cards else "")
        window.setProperty("EmbuaryDetailsEpisodeId", item_id)
