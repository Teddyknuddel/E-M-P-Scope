"""Per-library layouts for the EmbyCon hubs on Kodi's home screen."""

import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urlencode

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs


EMBYCON = "plugin.video.embycon"
PREFIX = "EmpScope.EmbyConHub"
WIDGET_PREFIX = "W_EmbyConHub_"
# Keys match the options in Embuary_EmbyConHubIncludes and Embuary_WidgetCalls.
OPTIONS = {
    "movies": (
        {"unplayed": 31209, "genres": 135, "collections": 31169},
        {"InProgressMovies": 31080, "NewMovies": 31301, "RecommendedMovies": 31183,
         "RandomMovies": 31184, "MovieGenres": 135},
        "embyconmoviehub",
    ),
    "tvshows": (
        {"unplayed": 31210, "genres": 135},
        {"InProgressShows": 31080, "NextUp": 31012, "NewEpisodes": 31302,
         "RecommendedShows": 31182, "RandomShows": 31185, "TVShowGenres": 135},
        "embycontvshowhub",
    ),
    "music": (
        {"albums": 132},
        {"NewAlbums": 31303, "PlayedSongs": 31211, "OftenPlayed": 31215,
         "FavArtists": 31212, "FavAlbums": 31213, "FavSongs": 31214},
        "embyconmusichub",
    ),
}


def _skin_text(label_id):
    if label_id < 31000:
        return xbmc.getLocalizedString(label_id)
    return xbmcaddon.Addon("skin.emp.embuary").getLocalizedString(label_id)


def _library(home, index):
    prefix = f"{EMBYCON}-view_item.{index}."
    library_id, kind, name = (home.getProperty(prefix + field) for field in ("id", "type", "name"))
    if library_id and kind in OPTIONS:
        return library_id, kind, name or library_id


def _layout_path(home, library_id, kind):
    emby = xbmcaddon.Addon(EMBYCON)
    identity = [emby.getSetting(field) for field in ("protocol", "ipaddress", "port")]
    identity.extend((home.getProperty(EMBYCON + "-userid"), kind, library_id))
    key = hashlib.sha256(json.dumps(identity).encode("utf-8")).hexdigest()
    profile = xbmcvfs.translatePath(xbmcaddon.Addon().getAddonInfo("profile"))
    return Path(profile) / "embycon-hubs" / (key + ".json")


def _layout_read(path, menu, widgets):
    try:
        layout = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    if isinstance(layout, dict):
        for section, options in (("menu", menu), ("widgets", widgets)):
            slots = layout.get(section)
            if (not isinstance(slots, list) or len(slots) != len(options)
                    or any(not isinstance(value, str) or (value and value not in options)
                           for value in slots)):
                return None
        return {section: layout[section] for section in ("menu", "widgets")}


def _layout_write(path, layout):
    if layout is None:
        path.unlink(missing_ok=True)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, encoding="utf-8", mode="w", delete=False) as target:
        temp_path = Path(target.name)
        try:
            json.dump(layout, target)
            target.close()
            os.replace(temp_path, path)
        finally:
            target.close()
            temp_path.unlink(missing_ok=True)


def musicview(params):
    """Apply the skin's music view without relying on EmbyCon's settings."""
    mode = params.get("mode", "")
    if mode == "choose":
        modes = ("52", "50", "53")
        current = xbmc.getInfoLabel("Skin.String(EmpScopeMusicView)")
        for candidate in modes:
            if xbmc.getCondVisibility(f"Control.IsVisible({candidate})"):
                current = candidate
                break
        choice = xbmcgui.Dialog().select(xbmc.getLocalizedString(582),
            [_skin_text(31005), _skin_text(31004), xbmc.getLocalizedString(535)],
            preselect=modes.index(current) if current in modes else 0)
        if choice < 0:
            return
        mode = modes[choice]
    if mode in ("50", "52", "53"):
        xbmc.executebuiltin(f"Skin.SetString(EmpScopeMusicView,{mode})")
        xbmc.executebuiltin(f"Container.SetViewMode({mode})")
        return
    monitor = xbmc.Monitor()
    # OnLoad may execute before the plugin has populated the music window.
    for _ in range(30):
        if monitor.waitForAbort(0.2):
            return
        if not xbmc.getCondVisibility("Window.IsActive(music)"):
            continue
        if xbmc.getCondVisibility("Container.Content(artists) | Container.Content(albums) | Container.Content(songs)"):
            if monitor.waitForAbort(0.6):
                return
            if not xbmc.getCondVisibility("Window.IsActive(music)"):
                return
            mode = xbmc.getInfoLabel("Skin.String(EmpScopeMusicView)")
            if mode not in ("50", "52", "53"):
                mode = "52"
            xbmc.executebuiltin(f"Container.SetViewMode({mode})")
            return


def openembyconhub(params):
    index = params.get("index", "")
    if index not in tuple(map(str, range(30))):
        return
    home = xbmcgui.Window(10000)
    home.clearProperty(PREFIX + ".Index")
    library = _library(home, index)
    if library:
        library_id, kind, _ = library
        try:
            layout = _layout_read(_layout_path(home, library_id, kind), *OPTIONS[kind][:2])
        except OSError as error:
            xbmc.log(f"E.M.P. Scope: EmbyCon hub layout could not be read ({type(error).__name__})", xbmc.LOGWARNING)
            layout = None
        if layout is not None:
            for section, slots in layout.items():
                for position in range(1, 7):
                    property_name = f"{PREFIX}.{section}.{position}"
                    if position <= len(slots) and slots[position - 1]:
                        home.setProperty(property_name, slots[position - 1])
                    else:
                        home.clearProperty(property_name)
            home.setProperty(PREFIX + ".Index", index)
        if kind in ("movies", "tvshows"):
            home.setProperty(PREFIX + ".LibraryId", library_id)
            home.setProperty(PREFIX + ".LibraryKind", kind)
            menu = layout["menu"] if layout is not None else OPTIONS[kind][0]
            for tab in ("unplayed", "genres", "collections"):
                prop = PREFIX + ".LibraryMenu." + tab
                if tab in menu:
                    home.setProperty(prop, "true")
                else:
                    home.clearProperty(prop)
            path = _library_url(home, library_id, kind, 'all')
            if params.get('legacy') == '1':
                xbmc.executebuiltin(f"ReplaceWindow(videos,{path})")
            else:
                xbmc.executebuiltin(f"ActivateWindow(videos,{path},return)")
            return
    if params.get('legacy') == '1':
        return
    home.setProperty("TagHubNr", index)
    xbmc.executebuiltin("ActivateWindow(1131)")


def _library_url(home, library_id, kind, tab):
    media_type = "boxsets" if tab == "collections" else kind
    item_type = {"boxsets": "Boxset", "movies": "Movie", "tvshows": "Series"}[media_type]
    fields = (["ParentId=" + quote(library_id, safe="")] if library_id != "all" else []) + ["Recursive=true", "IncludeItemTypes=" + item_type,
              "IsVirtualUnaired=false", "IsMissing=false", "Fields={field_filters}", "ImageTypeLimit=1"]
    if tab == "unplayed":
        fields.append("Filters=IsUnplayed")
        if kind == "movies":
            fields.extend(("SortBy=DateCreated", "SortOrder=Descending"))
    elif tab == "collections" or (kind == "movies" and home.getProperty(EMBYCON + "-group_movies") == "true"):
        fields.extend(("CollapseBoxSetItems=True", "GroupItemsIntoCollections=True", "SortBy=Name", "SortOrder=Ascending"))
    fields.append("format=json")
    url = "{server}/emby/Users/{userid}/Items?" + "&".join(fields)
    params = {"media_type": media_type, "mode": "GET_CONTENT", "url": url, "empscope_library": kind}
    if tab == "unplayed" and kind == "movies":
        # Keep the server's newest-first order as the default in Kodi.
        params["sort"] = "none"
    return "plugin://" + EMBYCON + "/?" + urlencode(params)


DISCOVERY_TABS = {
    "now_playing": ("movies", "movie", "EmpScopeLibraryNowPlaying"),
    "upcoming": ("movies", "movie", "EmpScopeLibraryUpcoming"),
    "airing_today": ("tvshows", "tv", "EmpScopeLibraryAiringToday"),
    "on_the_air": ("tvshows", "tv", "EmpScopeLibraryOnTheAir"),
}


def openembyconlibrarytab(params):
    home = xbmcgui.Window(10000)
    tab = params.get("tab")
    library_id = home.getProperty(PREFIX + ".LibraryId")
    kind = home.getProperty(PREFIX + ".LibraryKind")
    if not library_id or kind not in ("movies", "tvshows"):
        return
    if tab in DISCOVERY_TABS:
        expected, section, setting = DISCOVERY_TABS[tab]
        if kind != expected or not xbmc.getCondVisibility(f"Skin.HasSetting({setting})"):
            return
        path = f"plugin://script.embuary.scope.info/{section}/{tab}?empscope_library={kind}"
    elif tab in ("all", "unplayed") or (tab == "collections" and kind == "movies"):
        path = _library_url(home, library_id, kind, tab)
    elif tab in ("genres", "tags"):
        item_type = "movie" if kind == "movies" else "tvshow"
        home.setProperty("ListGenres", "plugin://script.embuary.scope.detailansicht/?" + urlencode(
            {"row": "library-" + tab, "item_type": item_type, "parent_id": "" if library_id == "all" else library_id}))
        xbmc.executebuiltin("ActivateWindow(1114)")
        return
    else:
        return
    xbmc.executebuiltin(f"Container.Update({path},replace)")


def _edit_slots(dialog, title, slots, options):
    empty = _skin_text(31997)
    keys = [""] + list(options)
    labels = [empty] + [_skin_text(label_id) for label_id in options.values()]
    position = 0
    while True:
        rows = [f"{number}. {labels[keys.index(key)]}" for number, key in enumerate(slots, start=1)]
        position = dialog.select(title, rows, preselect=position)
        if position < 0:
            return
        selected = dialog.select(rows[position], labels, preselect=keys.index(slots[position]))
        if selected >= 0:
            value = keys[selected]
            if value and value in slots:
                slots[slots.index(value)] = slots[position]
            slots[position] = value


def editembyconhub(_params):
    dialog = xbmcgui.Dialog()
    title = _skin_text(31995)
    home = xbmcgui.Window(10000)
    libraries = []
    for index in range(30):
        library = _library(home, index)
        if library:
            libraries.append(library)
    if not libraries:
        dialog.ok(title, _skin_text(31996))
        return
    index = dialog.select(title, [name for _, _, name in libraries])
    if index < 0:
        return
    library_id, kind, name = libraries[index]
    menu, widgets, group = OPTIONS[kind]
    path = _layout_path(home, library_id, kind)
    try:
        layout = _layout_read(path, menu, widgets)
        if layout is None:
            widget_keys = {WIDGET_PREFIX + key: key for key in widgets}
            widget_slots = [
                widget_keys.get(xbmc.getInfoLabel(f"Skin.String({group}_widget_pos_{slot})"), "")
                for slot in range(1, len(widgets) + 1)
            ]
            layout = {"menu": list(menu), "widgets": widget_slots}
        actions = [_skin_text(label_id) for label_id in ((31244, 31245, 186, 31998) if kind == "music" else (31244, 186, 31998))]
        while True:
            action = dialog.select(name, actions)
            if action < 0:
                return
            if action == 0:
                _edit_slots(dialog, actions[action], layout["menu"], menu)
            elif action == 1 and kind == "music":
                _edit_slots(dialog, actions[action], layout["widgets"], widgets)
            elif action == (2 if kind == "music" else 1):
                _layout_write(path, layout)
                return
            elif dialog.yesno(name, actions[action] + "?"):
                _layout_write(path, None)
                return
    except OSError as error:
        xbmc.log(f"E.M.P. Scope: EmbyCon hub layout could not be saved or read ({type(error).__name__})", xbmc.LOGWARNING)
        dialog.ok(title, _skin_text(31999))


def openalllibrary(params):
    kind = params.get("kind")
    if kind not in ("movies", "tvshows"):
        return
    home = xbmcgui.Window(10000)
    if any(lib and lib[1] == kind for lib in (_library(home, str(i)) for i in range(30))):
        home.setProperty(PREFIX + ".LibraryId", "all")
        home.setProperty(PREFIX + ".LibraryKind", kind)
        for tab in ("unplayed", "genres", "collections"):
            home.setProperty(PREFIX + ".LibraryMenu." + tab, "true" if tab in OPTIONS[kind][0] else "")
        path = _library_url(home, "all", kind, "all")
    else:
        path = f"videodb://{kind}/titles/"
    if params.get("legacy") == "1":
        xbmc.executebuiltin(f"ReplaceWindow(videos,{path})")
    else:
        xbmc.executebuiltin(f"ActivateWindow(videos,{path},return)")


