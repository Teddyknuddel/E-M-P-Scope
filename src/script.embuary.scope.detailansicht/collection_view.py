import re
from urllib.parse import parse_qs, urlsplit

import xbmc
import xbmcgui

from episode_playback import EpisodePlayback
from first_run import (
    NO_MODAL_DIALOG, READY, configure_library_keymap, configure_video_action, update_embycon_setup,
)
from details import COLLECTION_MARKER, COLLECTION_VIEW, COLLECTION_VIEW_ACTIVE, COLLECTION_VIEW_READY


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


def run():
    monitor = xbmc.Monitor()
    home = xbmcgui.Window(10000)
    video_window = xbmcgui.Window(10025)
    previous_path = ""
    attempts = 0
    episode_player = EpisodePlayback(home)
    library_keymap_checked = False
    home_reloaded = False
    while not monitor.abortRequested():
        episode_player.update()
        if xbmc.getSkinDir() == "skin.emp.embuary":
            configure_video_action()
            if not library_keymap_checked:
                configure_library_keymap()
                library_keymap_checked = True
            update_embycon_setup(home)
            if (not home_reloaded and home.getProperty(READY)
                    and xbmc.getCondVisibility("Window.IsActive(home)")
                    and xbmcgui.getCurrentWindowDialogId() == NO_MODAL_DIALOG
                    and not episode_player.isPlaying()):
                home_reloaded = True
                xbmc.executebuiltin("ReloadSkin()", True)
        if xbmc.getCondVisibility("Window.IsActive(videos)") and video_window.getProperty(COLLECTION_VIEW_READY):
            path = xbmc.getInfoLabel("Container.FolderPath")
            if path != previous_path:
                previous_path = path
                attempts = 0
                if is_collection_folder(path):
                    video_window.setProperty(COLLECTION_VIEW_ACTIVE, path)
                else:
                    video_window.clearProperty(COLLECTION_VIEW_ACTIVE)
            if (path and video_window.getProperty(COLLECTION_VIEW_ACTIVE) == path and attempts < 5
                    and not xbmc.getCondVisibility(f"Control.IsVisible({COLLECTION_VIEW})")):
                xbmc.executebuiltin(f"Container.SetViewMode({COLLECTION_VIEW})", True)
                attempts += 1
        else:
            previous_path = ""
            attempts = 0
        if monitor.waitForAbort(0.5):
            break


if __name__ == "__main__":
    run()
