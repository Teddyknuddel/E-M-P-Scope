import re
from urllib.request import build_opener

import xbmc
import xbmcgui
import xbmcplugin

from collection import NoRedirect, emby_session, embycon_content_url, primary_image, read_items


def genre_cards(server, user_id, token, item_type, parent_id, opener=None):
    media_type, emby_type = ("tvshows", "Series") if item_type == "tvshow" else ("movies", "Movie")
    filters = {"IncludeItemTypes": emby_type, "Recursive": "true", "ImageTypeLimit": 1}
    if parent_id:
        filters["ParentId"] = parent_id
    genres = read_items(server, "Genres", token, opener or build_opener(NoRedirect()),
                        UserId=user_id, SortBy="Name", SortOrder="Ascending", EnableImages="true", **filters)
    for genre in genres:
        genre_id = str(genre.get("Id") or "")
        name = genre.get("Name")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", genre_id) or not name:
            continue
        image_tag = (genre.get("ImageTags") or {}).get("Primary")
        image = primary_image(server, genre_id, image_tag, 960)
        destination = embycon_content_url(
            media_type, "Users/{userid}/Items", GenreIds=genre_id,
            CollapseBoxSetItems="false", GroupItemsIntoCollections="false",
            SortBy="SortName", SortOrder="Ascending", **filters,
        )
        yield name, image, destination


def open_genres(handle, query):
    success = False
    try:
        session = emby_session()
        if not session:
            return
        item_type = query.get("item_type", ["movie"])[0]
        parent_id = query.get("parent_id", [""])[0]
        entries = []
        for name, image, destination in genre_cards(*session, item_type, parent_id):
            item = xbmcgui.ListItem(label=name, path=destination, offscreen=True)
            if image:
                item.setArt({"thumb": image, "landscape": image})
            entries.append((destination, item, True))
        xbmcplugin.setContent(handle, "genres")
        xbmcplugin.addDirectoryItems(handle, entries)
        success = True
    except (OSError, ValueError, RuntimeError):
        xbmc.log("E.M.P. Scope: Emby-Genres konnten nicht geladen werden.", xbmc.LOGWARNING)
    finally:
        xbmcplugin.endOfDirectory(handle, succeeded=success, cacheToDisc=False)
