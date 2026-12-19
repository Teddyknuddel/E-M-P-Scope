"""Music tracks from Emby; playback remains with EmbyCon."""
import json
import html
import re
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import xbmc
import xbmcaddon
import xbmcgui
import xbmcplugin


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def number(value):
    try:
        return max(0, int(value or 0))
    except (ValueError, TypeError, OverflowError):
        return 0


def image(server, item_id, tag, kind="Primary"):
    if not item_id or not tag:
        return ""
    return f"{server}/emby/Items/{quote(str(item_id), safe='')}/Images/{kind}?" + urlencode(
        {"Tag": tag, "MaxWidth": 640 if kind == "Primary" else 1920})



def fetch_pages(opener, endpoint, filters, token, monitor):
    """Read each page, even when a page has no matching artists."""
    filters = dict(filters, Limit=500)
    start = 0
    while not monitor.abortRequested():
        filters["StartIndex"] = start
        req = Request(endpoint + urlencode(filters), headers={"X-Emby-Token": token})
        with opener.open(req, timeout=15) as response:
            data = json.load(response)
        items = data.get("Items") or []
        if not isinstance(items, list):
            raise ValueError("Invalid Emby response")
        yield from items
        start += len(items)
        total = data.get("TotalRecordCount")
        if not items or (total is not None and start >= number(total)) or len(items) < 500:
            break


def artist_refs(item, kind):
    return item.get("AlbumArtists" if kind == "album" else "ArtistItems") or []


def list_artists(params, handle, server, user, token, parent, kind):
    """Use actual audio relationships, never stale or global artist records."""
    opener = build_opener(NoRedirect())
    monitor = xbmc.Monitor()
    scope = {"ParentId": parent} if parent else {}
    endpoint = f"{server}/emby/Users/{quote(user, safe='')}/Items?"
    tracks = {"Recursive": "true", "IncludeItemTypes": "Audio",
              "Fields": "ArtistItems,AlbumArtists", "EnableImages": "false", **scope}
    active = {}
    seen_tracks = set()
    for item in fetch_pages(opener, endpoint, tracks, token, monitor):
        track_id = str(item.get("Id") or "")
        if not track_id or track_id in seen_tracks or item.get("Type") != "Audio":
            continue
        seen_tracks.add(track_id)
        for ref in artist_refs(item, kind):
            iid = str(ref.get("Id") or "")
            name = str(ref.get("Name") or "").strip()
            if iid and name:
                active[iid] = name
    # Images and display names are resolved by ID from the same user/library.
    endpoint = f"{server}/emby/Artists" + ("/AlbumArtists" if kind == "album" else "") + "?"
    filters = {"UserId": user, "Recursive": "true", "IncludeItemTypes": "Audio",
               "ImageTypeLimit": 1, "EnableImageTypes": "Primary,Backdrop", **scope}
    metadata = {}
    if active and not monitor.abortRequested():
        for item in fetch_pages(opener, endpoint, filters, token, monitor):
            iid = str(item.get("Id") or "")
            if iid in active:
                metadata[iid] = item
    if monitor.abortRequested():
        return False
    xbmcplugin.setContent(handle, "artists")
    xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_LABEL)
    rows = []
    for iid, name in sorted(active.items(), key=lambda entry: (entry[1].casefold(), entry[0])):
        item = metadata.get(iid, {})
        li = xbmcgui.ListItem(label=name, offscreen=True)
        tag = li.getMusicInfoTag()
        tag.setMediaType("artist")
        tag.setArtist(name)
        primary = image(server, iid, (item.get("ImageTags") or {}).get("Primary"))
        li.setArt({key: primary for key in ("thumb", "poster", "icon") if primary})
        li.setProperty("id", iid)
        li.setProperty("ItemType", "MusicArtist")
        li.setProperty("IsPlayable", "false")
        li.setContentLookup(False)
        path = "plugin://script.embuary.scope.helper/?" + urlencode({
            "info": "embymusictracks", "parent_id": parent, "artist_id": iid,
            "artist_kind": kind, "empscope_library": "music"})
        rows.append((path, li, True))
    if rows:
        xbmcplugin.addDirectoryItems(handle, rows)
    return not monitor.abortRequested()


def disc_names(overview):
    """Read the explicit CD directory exported by MusikWerkstatt."""
    plain = html.unescape(re.sub(r"<[^>]+>", "\n", str(overview or "")))
    names = {}
    in_section = False
    for line in plain.splitlines():
        line = line.strip()
        if line == "E.M.P. Scope - CD-Verzeichnis":
            in_section = True
            continue
        if line == "E.M.P. Scope - Ende CD-Verzeichnis":
            return names if in_section else {}
        if in_section and line:
            match = re.fullmatch(r"CD ([1-9][0-9]{0,3}) - (.{1,400})", line)
            if not match or int(match[1]) in names:
                return {}
            names[int(match[1])] = match[2]
    return {}


def music_url(**params):
    return "plugin://script.embuary.scope.helper/?" + urlencode({
        "info": "embymusictracks", "empscope_library": "music", **params})


def primary_image(server, item):
    """Resolve the actual Emby image owner, including inherited artwork."""
    tags = item.get("ImageTags") or {}
    inherited = item.get("PrimaryImageTag")
    owner = item.get("PrimaryImageItemId")
    if inherited:
        return image(server, owner or item.get("Id"), inherited)
    return image(server, owner or item.get("Id"), tags.get("Primary"))


def album_track_covers(opener, endpoint, token, monitor, parent, album_ids, server):
    """One paginated, library-scoped audio query for all missing album covers."""
    if not album_ids:
        return {}
    filters = {"Recursive": "true", "IncludeItemTypes": "Audio",
               "EnableImageTypes": "Primary", "ImageTypeLimit": 1,
               "SortBy": "SortName"}
    if parent:
        filters["ParentId"] = parent
    covers = {}
    for track in fetch_pages(opener, endpoint, filters, token, monitor):
        aid = str(track.get("AlbumId") or "")
        if track.get("Type") != "Audio" or aid not in album_ids or aid in covers:
            continue
        owner = track.get("PrimaryImageItemId")
        if owner and str(owner) not in (aid, str(track.get("Id"))):
            continue
        picture = primary_image(server, track)
        if picture:
            covers[aid] = picture
        if album_ids <= covers.keys():
            break
    return covers


def list_albums(handle, server, user, token, parent):
    opener = build_opener(NoRedirect())
    monitor = xbmc.Monitor()
    endpoint = f"{server}/emby/Users/{quote(user, safe='')}/Items?"
    filters = {"Recursive": "true", "IncludeItemTypes": "MusicAlbum",
               "SortBy": "Name", "SortOrder": "Ascending", "ImageTypeLimit": 1,
               "EnableImageTypes": "Primary,Backdrop", "Fields": "AlbumArtists"}
    if parent:
        filters["ParentId"] = parent
    xbmcplugin.setContent(handle, "albums")
    xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_LABEL)
    albums = {}
    for item in fetch_pages(opener, endpoint, filters, token, monitor):
        iid = str(item.get("Id") or "")
        if iid and item.get("Type") == "MusicAlbum":
            albums.setdefault(iid, item)
    if monitor.abortRequested():
        return False
    primary = {iid: primary_image(server, item) for iid, item in albums.items()}
    missing = {iid for iid, picture in primary.items() if not picture}
    try:
        fallback = album_track_covers(opener, endpoint, token, monitor, parent, missing, server)
    except Exception as exc:
        xbmc.log("E.M.P. Scope: album cover lookup failed: " + type(exc).__name__, xbmc.LOGWARNING)
        fallback = {}
    if monitor.abortRequested():
        return False
    for iid, item in albums.items():
        name = str(item.get("Name") or "")
        li = xbmcgui.ListItem(label=name, offscreen=True)
        tag = li.getMusicInfoTag()
        tag.setMediaType("album")
        tag.setAlbum(name)
        artist = str(item.get("AlbumArtist") or "")
        tag.setArtist(artist)
        tag.setAlbumArtist(artist)
        picture = primary[iid] or fallback.get(iid, "")
        art = {key: picture for key in ("thumb", "poster", "icon", "album.thumb") if picture}
        backdrops = item.get("BackdropImageTags") or []
        if backdrops:
            art["fanart"] = image(server, iid, backdrops[0], "Backdrop/0")
        li.setArt(art)
        li.setProperty("id", iid)
        li.setProperty("ItemType", "MusicAlbum")
        li.setContentLookup(False)
        xbmcplugin.addDirectoryItem(handle, music_url(album_id=iid), li, True)
    return not monitor.abortRequested()


def album_disc_selection(handle, server, user, token, album_id):
    """Return True when the album has a directory of named discs."""
    opener = build_opener(NoRedirect())
    endpoint = f"{server}/emby/Users/{quote(user, safe='')}/Items/{quote(album_id, safe='')}"
    req = Request(endpoint, headers={"X-Emby-Token": token})
    with opener.open(req, timeout=15) as response:
        album = json.load(response)
    if album.get("Type") != "MusicAlbum":
        raise ValueError("Invalid album selection")
    names = disc_names(album.get("Overview"))
    if not names:
        return False
    endpoint = f"{server}/emby/Users/{quote(user, safe='')}/Items?"
    monitor = xbmc.Monitor()
    discs = {}
    for item in fetch_pages(opener, endpoint, {"ParentId": album_id,
            "Recursive": "true", "IncludeItemTypes": "Audio", "ImageTypeLimit": 1},
            token, monitor):
        if item.get("Type") != "Audio":
            continue
        disc = number(item.get("ParentIndexNumber")) or 1
        primary = primary_image(server, item)
        if disc not in discs or not discs[disc]:
            discs[disc] = primary
    if monitor.abortRequested():
        raise ValueError("Music listing aborted")
    if not discs:
        return False
    primary = primary_image(server, album)
    xbmcplugin.setContent(handle, "albums")
    xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_NONE)
    for disc in sorted(discs):
        label = "CD " + str(disc) + (" - " + names[disc] if disc in names else "")
        li = xbmcgui.ListItem(label=label, offscreen=True)
        tag = li.getMusicInfoTag()
        tag.setMediaType("album")
        tag.setAlbum(label)
        tag.setAlbumArtist(str(album.get("AlbumArtist") or ""))
        picture = discs[disc] or primary
        li.setArt({key: picture for key in ("thumb", "poster", "icon", "album.thumb") if picture})
        li.setContentLookup(False)
        xbmcplugin.addDirectoryItem(handle, music_url(album_id=album_id, disc=str(disc)), li, True)
    return True


def list_tracks(params, handle):
    success = False
    try:
        parent = params.get("parent_id", "")
        if parent and not re.fullmatch(r"[A-Za-z0-9_-]+", parent):
            raise ValueError("Invalid music library")
        home = xbmcgui.Window(10000)
        addon = xbmcaddon.Addon("plugin.video.embycon")
        user = home.getProperty("plugin.video.embycon-userid")
        token = home.getProperty("plugin.video.embycon-AccessToken")
        host = addon.getSetting("ipaddress").strip()
        port = addon.getSetting("port").strip()
        scheme = "https" if addon.getSetting("protocol") == "1" else "http"
        if not (host and port.isdecimal() and user and token):
            raise ValueError("No active EmbyCon session")
        if ":" in host and not host.startswith("["):
            host = "[" + host + "]"
        server = f"{scheme}://{host}:{port}"
        address = urlsplit(server)
        if not address.hostname or address.username or address.path or address.query or address.fragment:
            raise ValueError("Invalid Emby address")
        if params.get("album_list") == "1":
            success = list_albums(handle, server, user, token, parent)
            return
        album_id = params.get("album_id", "")
        selected_disc = params.get("disc", "")
        if album_id:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", album_id):
                raise ValueError("Invalid album selection")
            if selected_disc and not re.fullmatch(r"[1-9][0-9]{0,3}", selected_disc):
                raise ValueError("Invalid disc selection")
            if not selected_disc and album_disc_selection(handle, server, user, token, album_id):
                success = True
                return
            parent = album_id
        artist_list = params.get("artist_list", "")
        if artist_list in ("artist", "album"):
            success = list_artists(params, handle, server, user, token, parent, artist_list)
            return
        artist_id = params.get("artist_id", "")
        artist_kind = params.get("artist_kind", "artist")
        if artist_id and (not re.fullmatch(r"[A-Za-z0-9_-]+", artist_id) or artist_kind not in ("artist", "album")):
            raise ValueError("Invalid artist selection")
        filters = {"Recursive": "true", "IncludeItemTypes": "Audio",
                   "SortBy": "Name", "SortOrder": "Ascending", "ImageTypeLimit": 1,
                   "EnableImageTypes": "Primary,Backdrop", "Fields": "Genres,ArtistItems,AlbumArtists",
                   "Limit": 500}
        if parent:
            filters["ParentId"] = parent
        if album_id:
            filters["SortBy"] = "ParentIndexNumber,IndexNumber,Name"
        if artist_id:
            filters["AlbumArtistIds" if artist_kind == "album" else "ArtistIds"] = artist_id
        if params.get("favorite") == "1":
            filters["Filters"] = "IsFavorite"
        endpoint = f"{server}/emby/Users/{quote(user, safe='')}/Items?"
        opener = build_opener(NoRedirect())
        xbmcplugin.setContent(handle, "songs")
        if album_id:
            xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_NONE)
        xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_LABEL)
        xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_ARTIST)
        xbmcplugin.addSortMethod(handle, xbmcplugin.SORT_METHOD_ALBUM)
        start = 0
        seen = set()
        monitor = xbmc.Monitor()
        while not monitor.abortRequested():
            filters["StartIndex"] = start
            request = Request(endpoint + urlencode(filters), headers={"X-Emby-Token": token})
            with opener.open(request, timeout=15) as response:
                data = json.load(response)
            items = data.get("Items") or []
            rows = []
            for item in items:
                if selected_disc and (number(item.get("ParentIndexNumber")) or 1) != int(selected_disc):
                    continue
                if artist_id and not any(str(ref.get("Id") or "") == artist_id for ref in artist_refs(item, artist_kind)):
                    continue
                item_id = str(item.get("Id") or "")
                if not item_id or item_id in seen:
                    continue
                seen.add(item_id)
                name = str(item.get("Name") or "")
                li = xbmcgui.ListItem(label=name, offscreen=True)
                tag = li.getMusicInfoTag()
                tag.setMediaType("song")
                tag.setTitle(name)
                tag.setTrack(number(item.get("IndexNumber")))
                if hasattr(tag, "setDisc"):
                    tag.setDisc(number(item.get("ParentIndexNumber")) or 1)
                tag.setDuration(number(item.get("RunTimeTicks")) // 10000000)
                tag.setYear(number(item.get("ProductionYear")))
                tag.setAlbum(str(item.get("Album") or ""))
                tag.setAlbumArtist(str(item.get("AlbumArtist") or ""))
                tag.setArtist(" / ".join(str(a) for a in (item.get("Artists") or [])))
                tag.setGenres([str(g) for g in (item.get("Genres") or [])])
                primary = image(server, item_id, (item.get("ImageTags") or {}).get("Primary"))
                if not primary:
                    primary = image(server, item.get("AlbumId"), item.get("AlbumPrimaryImageTag"))
                backdrops = item.get("BackdropImageTags") or []
                fanart = image(server, item_id, backdrops[0], "Backdrop/0") if backdrops else ""
                art = {key: primary for key in ("thumb", "poster", "icon") if primary}
                if fanart:
                    art["fanart"] = fanart
                li.setArt(art)
                li.setProperty("id", item_id)
                li.setProperty("ItemType", "Audio")
                li.setProperty("IsPlayable", "false")
                li.setContentLookup(False)
                path = "plugin://plugin.video.embycon/?" + urlencode({"mode": "PLAY", "item_id": item_id})
                rows.append((path, li, False))
            if rows:
                xbmcplugin.addDirectoryItems(handle, rows)
            start += len(items)
            if not items or (data.get("TotalRecordCount") is not None and start >= number(data.get("TotalRecordCount"))) or len(items) < 500:
                break
        success = not monitor.abortRequested()
    except Exception as exc:
        xbmc.log("E.M.P. Scope music listing failed: " + type(exc).__name__, xbmc.LOGERROR)
        xbmcgui.Dialog().notification("Emby", xbmc.getLocalizedString(462), xbmcgui.NOTIFICATION_ERROR)
    finally:
        xbmcplugin.endOfDirectory(handle, succeeded=success, cacheToDisc=False)
