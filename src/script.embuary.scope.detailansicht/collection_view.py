import re
from contextlib import closing
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs, urlsplit, urlunsplit

import xbmc
import xbmcgui
import xbmcvfs

from episode_playback import EpisodePlayback
from emp_next import Scheduler
from intro_guard import IntroGuard
from startup_reload import StartupReload
from first_run import (
    NO_MODAL_DIALOG, READY, configure_library_keymap, configure_video_action, refresh_startup_widgets,
    update_embycon_setup,
)
from details import COLLECTION_VIEW, COLLECTION_MARKER, COLLECTION_VIEW_ACTIVE, COLLECTION_VIEW_READY


def is_collection_folder(path):
    try:
        folder = urlsplit(path)
    except ValueError:
        return False
    if folder.scheme == "videodb" and folder.netloc == "movies":
        return re.fullmatch(r"/sets/[0-9]+/?", folder.path) is not None
    if folder.scheme != "plugin" or folder.netloc != "plugin.video.embycon":
        return False
    query = parse_qs(folder.query)
    marked = query.get(COLLECTION_MARKER.split("=")[0]) == ["1"]
    media_type = query.get("media_type", [""])[0].casefold()
    return marked or (media_type == "boxset" and query.get("mode") == ["GET_CONTENT"])


BIG_LIST_VIEW = 59
POSTER_VIEW = 60
POSTER_VIEW_AVAILABLE = 6099
VIDEO_WINDOW = 10025


def is_season_episode_folder(path):
    try:
        folder = urlsplit(path)
        if folder.scheme == "videodb" and folder.netloc == "tvshows":
            return re.fullmatch(r"/titles/[0-9]+/[0-9]+/?", folder.path) is not None
        if folder.scheme != "plugin" or folder.netloc != "plugin.video.embycon":
            return False
        query = parse_qs(folder.query)
        if query.get("mode") != ["GET_CONTENT"]:
            return False
        media_type = query.get("media_type", [""])[0].casefold()
        if media_type in ("season", "series"):
            # EmbyCon can flatten a series into a list of episodes.
            return True
        source = urlsplit(query.get("url", [""])[0])
        return (source.path.casefold().endswith("/episodes")
                and any(key.casefold() == "seasonid" for key in parse_qs(source.query)))
    except ValueError:
        return False


def sort_season(path):
    # Kodi's SortByEpisodeNumber (23) uses numeric season and episode fields.
    # This is the GUI sort ID, not the xbmcplugin SORT_METHOD_EPISODE enum.
    if not (path.startswith("plugin://plugin.video.embycon/") and is_season_episode_folder(path)
            and xbmc.getCondVisibility("Container.Content(episodes)")):
        return

    def current():
        return (xbmc.getCondVisibility("Window.IsActive(videos)")
                and xbmcgui.getCurrentWindowDialogId() == NO_MODAL_DIALOG
                and xbmc.getInfoLabel("Container.FolderPath") == path
                and not xbmc.getCondVisibility("Container.IsUpdating"))

    if not current():
        return
    if not xbmc.getCondVisibility("Container.SortMethod(23)"):
        xbmc.executebuiltin("Container.SetSortMethod(23)", True)
    # SetSortDirection toggles the current order. Only toggle a confirmed
    # descending episode sort, never a fallback or a newly opened directory.
    if (current() and xbmc.getCondVisibility("Container.SortMethod(23)")
            and xbmc.getCondVisibility("Container.SortDirection(descending)")):
        xbmc.executebuiltin("Container.SetSortDirection", True)


def default_view(path):
    if COLLECTION_MARKER in path and is_collection_folder(path):
        return int(COLLECTION_VIEW)
    if (xbmc.getCondVisibility("Container.Content(episodes)")
            and is_season_episode_folder(path)):
        return BIG_LIST_VIEW
    if xbmc.getCondVisibility(f"Control.IsVisible({POSTER_VIEW_AVAILABLE})"):
        return POSTER_VIEW
    return None


def stored_view_paths(path):
    if "://" in path:
        parts = urlsplit(path)
        if parts.path and not parts.path.endswith("/"):
            normalized = urlunsplit(parts._replace(path=parts.path + "/"))
            return path, normalized
    elif not path.endswith(("/", "\\")):
        separator = "\\" if re.match(r"[A-Za-z]:|\\\\", path) else "/"
        return path, path + separator
    return path, path


def has_saved_view(path, skin):
    # Read Kodi's view database to distinguish a user choice from its default.
    # Kodi itself writes the setting via Container.SetViewMode.
    try:
        import sqlite3

        directory = Path(xbmcvfs.translatePath("special://database"))
        databases = [p for p in directory.glob("ViewModes*.db") if p.stem[9:].isdigit()]
        if not databases:
            return None
        database = max(databases, key=lambda p: int(p.stem[9:]))
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
            return db.execute(
                "SELECT 1 FROM view WHERE window = ? AND path IN (?, ?) AND skin IN (?, '') LIMIT 1",
                (VIDEO_WINDOW, *stored_view_paths(path), skin),
            ).fetchone() is not None
    except (ImportError, OSError, ValueError):
        return None
    except sqlite3.Error:
        return None


def run():
    from intro_repair import UpdateCheck
    from scope_intro import Intro, ENABLED
    from season_art import SeasonArt
    from playback_chapters import ChapterKeys
    monitor = xbmc.Monitor()
    home = xbmcgui.Window(10000)
    video_window = xbmcgui.Window(10025)
    sorted_path = ""
    previous_path = ""
    checked_path = ""
    episode_player = EpisodePlayback(home)
    chapter_keys = ChapterKeys(home)
    startup_reload = StartupReload(monitor, home)
    library_keymap_checked = False
    scheduler = Scheduler(home, episode_player)
    repair_check = UpdateCheck()
    intro = Intro(home, episode_player)
    season_art = SeasonArt(home)
    intro_guard = IntroGuard(home, episode_player)
    widget_retry_delays = {embycon: iter((3, 5, 10, 20, 40, 60)) for embycon in (False, True)}
    next_widget_retry = {}
    while not monitor.abortRequested():
        episode_player.update()
        try:
            chapter_keys.update()
        except (ValueError, RuntimeError, OSError):
            chapter_keys.clear()
            chapter_keys.item = None
        skin = xbmc.getSkinDir()
        season_art.tick(skin == "skin.emp.embuary")
        if skin == "skin.emp.embuary":
            scheduler.tick()
            if xbmc.getCondVisibility(ENABLED):
                intro.tick()
            else:
                if intro.key:
                    intro.reset()
                intro_guard.tick()
                repair_check.tick(episode_player)
            configure_video_action()
            if not library_keymap_checked:
                configure_library_keymap()
                library_keymap_checked = True
            update_embycon_setup(home)
            if (xbmc.getCondVisibility("Window.IsActive(home)")
                    and xbmcgui.getCurrentWindowDialogId() == NO_MODAL_DIALOG):
                now = monotonic()
                for embycon, delays in widget_retry_delays.items():
                    if embycon and not home.getProperty(READY):
                        next_widget_retry.pop(True, None)
                        continue
                    if embycon not in next_widget_retry:
                        next_widget_retry[embycon] = now + 2
                    elif now >= next_widget_retry[embycon]:
                        refreshed, updating = refresh_startup_widgets(home, embycon=embycon)
                        if updating and not refreshed:
                            # Wait for the in-flight listing without using a retry.
                            next_widget_retry[embycon] = now + 2
                        else:
                            delay = next(delays, None)
                            next_widget_retry[embycon] = (
                                now + delay if delay is not None else float("inf")
                            )
        startup_reload.update(skin, episode_player)
        if (skin == "skin.emp.embuary" and xbmc.getCondVisibility("Window.IsActive(videos)")
                and video_window.getProperty(COLLECTION_VIEW_READY)):
            path = xbmc.getInfoLabel("Container.FolderPath")
            if not path or path != previous_path or xbmc.getCondVisibility("Container.IsUpdating"):
                sorted_path = ""
            elif (path != sorted_path and xbmcgui.getCurrentWindowDialogId() == NO_MODAL_DIALOG
                  and xbmc.getCondVisibility("Container.Content(episodes)")
                  and xbmc.getCondVisibility("Container.HasFiles")):
                sort_season(path)
                sorted_path = path
            if path != previous_path:
                previous_path = path
                checked_path = ""
                if is_collection_folder(path):
                    video_window.setProperty(COLLECTION_VIEW_ACTIVE, path)
                else:
                    video_window.clearProperty(COLLECTION_VIEW_ACTIVE)
            elif (path and path != checked_path
                  and xbmcgui.getCurrentWindowDialogId() == NO_MODAL_DIALOG):
                view = default_view(path)
                if view is not None:
                    saved = has_saved_view(path, skin)
                    if saved is not None:
                        checked_path = path
                    if saved is False and not xbmc.getCondVisibility(f"Control.IsVisible({view})"):
                        xbmc.executebuiltin(f"Container.SetViewMode({view})", True)
        else:
            previous_path = checked_path = sorted_path = ""
        if skin != "skin.emp.embuary" and intro.key:
            intro.reset()
        if monitor.waitForAbort(0.1 if intro.shown else 0.5):
            break
    intro.reset()
    season_art.clear()
    chapter_keys.clear()


if __name__ == "__main__":
    run()
