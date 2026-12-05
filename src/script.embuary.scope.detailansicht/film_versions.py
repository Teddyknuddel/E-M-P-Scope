"""Expose Emby movie editions and numbered film parts before playback."""
import json
import re
from urllib.parse import urlencode
from urllib.request import build_opener

import xbmc
import xbmcaddon
import xbmcgui

from collection import NoRedirect, read_items


PART_SUFFIX = re.compile(
    r"(?P<stem>.*?)(?:^|[\s._-])(?:teil|part|cd|dvd|pt|disk|disc)[\s._-]*(?P<number>[1-9]\d*)$",
    re.IGNORECASE,
)
ITEM_PROPERTY = "ScopeFilmChoiceItem"
DATA_PROPERTY = "ScopeFilmChoiceData"
LABEL_PROPERTY = "ScopeFilmChoiceLabel"
SELECTED_PROPERTY = "ScopeFilmChoiceSelected"


def part_number(path):
    filename = re.split(r"[/\\]", path)[-1]
    match = PART_SUFFIX.fullmatch(filename.rsplit(".", 1)[0]) or PART_SUFFIX.fullmatch(filename)
    if not match:
        return None
    stem = re.sub(r"[\s._-]+", " ", match["stem"]).strip().casefold()
    return stem, int(match["number"])


def version_options(item, item_id):
    rows = []
    markers = []
    seen = set()
    for source in item.get("MediaSources") or []:
        source_id = source.get("Id")
        if not isinstance(source_id, str) or not source_id or source_id in seen:
            continue
        seen.add(source_id)
        name = source.get("Name") or ""
        path = source.get("Path") or ""
        marker = part_number(path) or part_number(name)
        stream = next((s for s in source.get("MediaStreams") or [] if s.get("Type") == "Video"), {})
        height = stream.get("Height")
        resolution = ("4K" if height >= 2000 else f"{height}p") if type(height) is int and height > 0 else ""
        label = " · ".join(filter(None, (name, resolution if resolution.casefold() not in name.casefold() else "")))
        rows.append((label or f"Version {len(rows) + 1}", item_id, source_id))
        markers.append(marker)

    if all(markers) and len({marker[0] for marker in markers}) == 1:
        numbers = [marker[1] for marker in markers]
        if sorted(numbers) == list(range(1, len(rows) + 1)):
            ordered = sorted(zip(numbers, rows))
            return "Filmteil", [(f"Teil {number}", row[1], row[2]) for number, row in ordered]
    return "Version", rows


def film_options(session, item, item_id):
    part_count = item.get("PartCount")
    if (type(part_count) is int and part_count > 1) or part_number(item.get("Path") or ""):
        server, user_id, token = session
        try:
            parts = read_items(server, f"Videos/{item_id}/AdditionalParts", token, build_opener(NoRedirect()),
                               UserId=user_id, Fields="Path", EnableImages="false")
        except (OSError, ValueError):
            xbmc.log("E.M.P. Scope: Filmteile konnten nicht geladen werden", xbmc.LOGWARNING)
            parts = []
        paths = {item_id: item.get("Path") or ""}
        for part in parts:
            part_id = str(part.get("Id") or "")
            if re.fullmatch(r"[A-Za-z0-9_-]+", part_id):
                paths.setdefault(part_id, part.get("Path") or "")
        if len(paths) > 1:
            markers = {part_id: part_number(path) for part_id, path in paths.items()}
            ids = list(paths)
            if all(markers.values()) and sorted(marker[1] for marker in markers.values()) == list(range(1, len(ids) + 1)):
                ids.sort(key=lambda part_id: markers[part_id][1])
            return "Filmteil", [(f"Teil {index}", part_id, "") for index, part_id in enumerate(ids, 1)]
    return version_options(item, item_id)


def set_film_options(window, item_id, kind, rows):
    if len(rows) < 2:
        return
    selected = 0 if kind == "Filmteil" else -1
    window.setProperty(DATA_PROPERTY, json.dumps([kind, rows, selected]))
    window.setProperty(LABEL_PROPERTY, rows[selected][0] if selected >= 0 else kind)
    if selected >= 0:
        window.setProperty(SELECTED_PROPERTY, "true")
    window.setProperty(ITEM_PROPERTY, item_id)


def film_action(action, item_id):
    window = xbmcgui.Window(12003)
    if not item_id or window.getProperty(ITEM_PROPERTY) != item_id:
        return
    raw_data = window.getProperty(DATA_PROPERTY)
    if not raw_data:
        return
    kind, rows, selected = json.loads(raw_data)
    if action == "choose-film-version":
        choice = xbmcgui.Dialog().select(kind, [row[0] for row in rows], preselect=selected)
        if 0 <= choice < len(rows) and window.getProperty(DATA_PROPERTY) == raw_data:
            window.setProperty(DATA_PROPERTY, json.dumps([kind, rows, choice]))
            label = rows[choice][0]
            window.setProperty(LABEL_PROPERTY, label if kind == "Filmteil" else f"Version: {label}")
            window.setProperty(SELECTED_PROPERTY, "true")
        return

    if not 0 <= selected < len(rows):
        return
    _, play_item_id, media_source_id = rows[selected]
    params = {"mode": "PLAY", "item_id": play_item_id}
    if media_source_id:
        if xbmcaddon.Addon("plugin.video.embycon").getSetting("auto_play_first_version") == "true":
            xbmcgui.Dialog().ok("Filmversion",
                                "Deaktivieren Sie in EmbyCon die automatische Wiedergabe der ersten Version, "
                                "damit die gewählte Fassung abgespielt werden kann.")
            return
        params["media_source_id"] = media_source_id
    if action == "play-film-from-start":
        params["auto_resume"] = "0"
    target = "plugin://plugin.video.embycon/?" + urlencode(params)
    xbmc.executebuiltin("Dialog.Close(movieinformation,true)", True)
    xbmc.executebuiltin(f"PlayMedia({target})")
