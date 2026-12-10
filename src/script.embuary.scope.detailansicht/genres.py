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


def library_facets(server, user_id, token, item_type, parent_id, tags, opener=None):
    """Count distinct films or series within the selected library."""
    from collections import Counter
    opener = opener or build_opener(NoRedirect())
    media_type, emby_type = ("tvshows", "Series") if item_type == "tvshow" else ("movies", "Movie")
    filters = {"IncludeItemTypes": emby_type, "Recursive": "true",
               "IsMissing": "false", "IsVirtualUnaired": "false"}
    if parent_id and parent_id != "all":
        filters["ParentId"] = parent_id
    counts = Counter()
    seen = set()
    offset = 0
    while True:
        items = read_items(server, "Users/" + user_id + "/Items", token, opener,
                           Fields="Tags,Genres", StartIndex=offset, Limit=200, **filters)
        if not items:
            break
        new_ids = 0
        for item in items:
            item_id = str(item.get("Id") or "")
            if not item_id or item_id in seen:
                continue
            seen.add(item_id)
            new_ids += 1
            raw = (item.get("TagItems") or item.get("Tags") or []) if tags else (item.get("Genres") or [])
            names = {str(value.get("Name") or "").strip() if isinstance(value, dict)
                     else str(value).strip() for value in raw}
            counts.update(name for name in names if name)
        if len(items) < 200 or not new_ids:
            break
        offset += len(items)
    artwork = {}
    if tags:
        for scope in (parent_id, "") if parent_id and parent_id != "all" else ("",):
            try:
                params = {"UserId": user_id, "IncludeItemTypes": emby_type,
                          "Recursive": "true", "EnableImages": "true", "ImageTypeLimit": 1}
                if scope:
                    params["ParentId"] = scope
                for entity in read_items(server, "Tags", token, opener, **params):
                    name = str(entity.get("Name") or "").strip()
                    entity_id = str(entity.get("Id") or "")
                    image_tag = (entity.get("ImageTags") or {}).get("Primary")
                    if name and re.fullmatch(r"[A-Za-z0-9_-]+", entity_id) and image_tag:
                        artwork.setdefault(name.casefold(), primary_image(server, entity_id, image_tag, 960))
            except (OSError, ValueError, RuntimeError):
                continue
    else:
        # Genre entities, not their member films, own the custom Emby pictures.
        # Query the unscoped catalogue as a fallback; the counted names still
        # restrict the visible entries to the selected library and media type.
        for scope in (parent_id, "") if parent_id else ("",):
            try:
                for name, image, target in genre_cards(server, user_id, token, item_type, scope, opener):
                    if image:
                        artwork.setdefault(name.casefold(), image)
            except (OSError, ValueError, RuntimeError):
                continue
    for name in sorted(counts, key=str.casefold):
        destination = embycon_content_url(media_type, "Users/{userid}/Items",
            **({"Tags": name} if tags else {"Genres": name}),
            CollapseBoxSetItems="false", GroupItemsIntoCollections="false",
            SortBy="SortName", SortOrder="Ascending", **filters)
        yield name, counts[name], destination + "&empscope_facet=1", artwork.get(name.casefold(), "")


def open_library_facets(handle, query, tags):
    success = False
    try:
        session = emby_session()
        if not session:
            return
        item_type = query.get("item_type", ["movie"])[0]
        parent_id = query.get("parent_id", [""])[0]
        entries = []
        for name, count, destination, image in library_facets(*session, item_type, parent_id, tags):
            item = xbmcgui.ListItem(label=f"{name} ({count})", path=destination, offscreen=True)
            if image:
                item.setArt({"thumb": image, "landscape": image, "poster": image})
            entries.append((destination, item, True))
        xbmcplugin.setContent(handle, "genres")
        xbmcplugin.addDirectoryItems(handle, entries)
        success = True
    except (OSError, ValueError, RuntimeError):
        xbmc.log("E.M.P. Scope: Library facets could not be loaded.", xbmc.LOGWARNING)
    finally:
        xbmcplugin.endOfDirectory(handle, succeeded=success, cacheToDisc=False)
