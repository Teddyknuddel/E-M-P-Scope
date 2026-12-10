import json
from datetime import timedelta
from urllib.parse import parse_qs

import xbmc
import xbmcgui
import xbmcplugin

from collection import chapter_play_url, related_target


RELATED = {
    "collections": ("EmbuaryDetailsMovieId", "EmbuaryDetailsCollectionData"),
    "episodes": ("EmbuaryDetailsEpisodeId", "EmbuaryDetailsSeasonData"),
}


def stored_chapters(item_id):
    window = xbmcgui.Window(12003)
    if not item_id or window.getProperty("EmbuaryChapterItem") != item_id:
        return []
    return json.loads(window.getProperty("EmbuaryChapterData") or "[]")


def chapter_directory(handle, item_id):
    entries = []
    try:
        for ticks, name, image in stored_chapters(item_id):
            time = str(timedelta(seconds=ticks // 10_000_000))
            item = xbmcgui.ListItem(label=name, label2=time, offscreen=True)
            item.setProperty("ChapterTicks", str(ticks))
            item.setProperty("ChapterItemId", item_id)
            if image:
                item.setArt({"thumb": image})
            entries.append((chapter_play_url(item_id, ticks), item, False))
        xbmcplugin.addDirectoryItems(handle, entries)
    except (OSError, ValueError):
        xbmc.log("E.M.P. Scope Detailansicht: Kapitelleiste konnte nicht geladen werden", xbmc.LOGWARNING)
    finally:
        xbmcplugin.endOfDirectory(handle, cacheToDisc=False)


def open_directory(handle, arguments):
    query = parse_qs(arguments.lstrip("?"))
    item_id = query.get("item_id", [""])[0]
    kind = query.get("row", [""])[0]
    if kind in ("library-genres", "library-tags"):
        from genres import open_library_facets
        open_library_facets(handle, query, kind == "library-tags")
    elif kind == "genres":
        from genres import open_genres

        open_genres(handle, query)
    elif kind == "detail-tags":
        from detail_header import tag_directory

        tag_directory(handle, query.get("token", [""])[0])
    elif kind in RELATED:
        related_directory(handle, kind, item_id)
    else:
        chapter_directory(handle, item_id)


def related_directory(handle, kind, item_id):
    entries = []
    try:
        window = xbmcgui.Window(12003)
        key, data_key = RELATED[kind]
        if item_id and window.getProperty(key) == item_id:
            for entry_id, label, art, *status in json.loads(window.getProperty(data_key) or "[]"):
                item = xbmcgui.ListItem(label=label, label2=status[0] if status else "", offscreen=True)
                item.setProperty("EmbuaryRelatedId", entry_id)
                if art:
                    item.setArt({"thumb": art})
                entries.append((related_target(kind, entry_id), item, kind == "collections"))
        xbmcplugin.addDirectoryItems(handle, entries)
    except (OSError, ValueError):
        xbmc.log("E.M.P. Scope Detailansicht: Medienreihe konnte nicht geladen werden", xbmc.LOGWARNING)
    finally:
        xbmcplugin.endOfDirectory(handle, cacheToDisc=False)
