"""Music tracks from Emby; playback remains with EmbyCon."""
import json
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
        filters = {"Recursive": "true", "IncludeItemTypes": "Audio",
                   "SortBy": "Name", "SortOrder": "Ascending", "ImageTypeLimit": 1,
                   "EnableImageTypes": "Primary,Backdrop", "Fields": "Genres",
                   "Limit": 500}
        if parent:
            filters["ParentId"] = parent
        if params.get("favorite") == "1":
            filters["Filters"] = "IsFavorite"
        endpoint = f"{server}/emby/Users/{quote(user, safe='')}/Items?"
        opener = build_opener(NoRedirect())
        xbmcplugin.setContent(handle, "songs")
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
            if not items or not rows or (data.get("TotalRecordCount") is not None and start >= number(data.get("TotalRecordCount"))) or len(items) < 500:
                break
        success = not monitor.abortRequested()
    except Exception as exc:
        xbmc.log("E.M.P. Scope music listing failed: " + type(exc).__name__, xbmc.LOGERROR)
        xbmcgui.Dialog().notification("Emby", xbmc.getLocalizedString(462), xbmcgui.NOTIFICATION_ERROR)
    finally:
        xbmcplugin.endOfDirectory(handle, succeeded=success, cacheToDisc=False)
