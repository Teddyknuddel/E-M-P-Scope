import sys

import xbmc
import xbmcgui

from library_ok import library_action


from first_run import open_embycon


def install_embycon(startup_window=None):
    xbmc.executebuiltin("InstallAddon(plugin.video.embycon)", True)
    if xbmc.getCondVisibility("System.AddonIsEnabled(plugin.video.embycon)"):
        open_embycon(startup_window)
    elif startup_window is not None:
        xbmc.executebuiltin("SetFocus(401)")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1].isdecimal() and sys.argv[2].startswith("?"):
        from chapter_directory import open_directory

        open_directory(int(sys.argv[1]), sys.argv[2])
    elif sys.argv[1:2] == ["install-embycon"]:
        install_embycon(next(iter(sys.argv[2:]), None))
    elif sys.argv[1:] == ["open-embycon"]:
        open_embycon()
    elif sys.argv[1:] == ["library-ok"]:
        library_action(xbmc, xbmcgui)
    elif len(sys.argv) == 4 and sys.argv[1] == "media-info":
        from media_info import show_media_info

        show_media_info(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "play-chapter":
        from collection import play_chapter

        play_chapter(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 5 and sys.argv[1] == "return-to-episode":
        from episode_playback import return_to_episode

        return_to_episode(sys.argv[2], sys.argv[3] == "ended", int(sys.argv[4]))
    elif len(sys.argv) == 4 and sys.argv[1] == "related-select":
        from collection import select_related

        select_related(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] in ("collection", "season", "chapters", "chapter-row"):
        from collection import show_metadata

        show_metadata(sys.argv[1], sys.argv[2])
