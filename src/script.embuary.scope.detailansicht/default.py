import json
import sys

import xbmc
import xbmcgui

from library_ok import library_action


from first_run import EMBYCON, EMBYCON_REPOSITORY, open_embycon


def install_embycon_repository():
    enabled = f"System.AddonIsEnabled({EMBYCON_REPOSITORY})"
    if xbmc.getCondVisibility(enabled):
        return True

    installed = f"System.HasAddon({EMBYCON_REPOSITORY})"
    action = "EnableAddon" if xbmc.getCondVisibility(installed) else "InstallAddon"
    xbmc.executebuiltin(f"{action}({EMBYCON_REPOSITORY})", True)
    if xbmc.getCondVisibility(enabled):
        return True
    if xbmc.getCondVisibility(installed) or xbmc.Monitor().abortRequested():
        return False

    open_zip = xbmcgui.Dialog().yesno(
        "EmbyCon Addons",
        "Laden Sie repository.embycon.zip von https://faush01.github.io/embycon_kodi_repo/ "
        "auf ein Laufwerk, das Kodi erreichen kann. Wählen Sie die ZIP-Datei in Kodi aus und "
        "öffnen Sie danach den Einrichtungsdialog erneut.",
        nolabel="Später",
        yeslabel="ZIP-Auswahl öffnen",
    )
    if open_zip:
        xbmc.executebuiltin("InstallFromZip", True)
    return xbmc.getCondVisibility(enabled)


def wait_for_embycon():
    request = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "Addons.GetAddons",
        "params": {"type": "xbmc.python.pluginsource", "installed": False},
    })
    monitor = xbmc.Monitor()
    for _ in range(24):
        addons = json.loads(xbmc.executeJSONRPC(request)).get("result", {}).get("addons", [])
        if any(addon.get("addonid") == EMBYCON for addon in addons):
            return True
        if monitor.waitForAbort(0.5):
            break
    return False


def browse_embycon_repository():
    xbmc.executebuiltin(f"ActivateWindow(AddonBrowser,addons://{EMBYCON_REPOSITORY}/,return)")


def install_embycon(startup_window=None):
    if not install_embycon_repository():
        if startup_window is not None:
            xbmc.executebuiltin("SetFocus(401)")
        return
    if xbmc.getCondVisibility(f"System.AddonIsEnabled({EMBYCON})"):
        open_embycon(startup_window)
        return
    if xbmc.getCondVisibility(f"System.HasAddon({EMBYCON})"):
        xbmc.executebuiltin(f"EnableAddon({EMBYCON})", True)
    else:
        xbmc.executebuiltin("UpdateAddonRepos", True)
        if wait_for_embycon():
            xbmc.executebuiltin(f"InstallAddon({EMBYCON})", True)
        elif not xbmc.Monitor().abortRequested():
            browse_embycon_repository()
            return
    if xbmc.getCondVisibility(f"System.AddonIsEnabled({EMBYCON})"):
        open_embycon(startup_window)
    elif startup_window is not None:
        xbmc.executebuiltin("SetFocus(401)")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1].isdecimal() and sys.argv[2].startswith("?"):
        from chapter_directory import open_directory

        open_directory(int(sys.argv[1]), sys.argv[2])
    elif sys.argv[1:] == ["intro-settings"]:
        from scope_intro import settings
        settings()
    elif sys.argv[1:] == ["repair-intro"]:
        from intro_repair import repair
        repair()
    elif sys.argv[1:] == ["next-settings"]:
        from emp_next import settings
        settings()
    elif len(sys.argv) == 3 and sys.argv[1] == "next-preview":
        from emp_next import preview
        preview(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] == "episode-jump":
        from episode_jump import jump
        jump(sys.argv[2])
    elif sys.argv[1:] == ["emby-ppi"]:
        from playback_info import show
        show()
    elif len(sys.argv) == 4 and sys.argv[1] == "prefetch-chapters":
        from playback_chapters import prefetch
        prefetch(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] == "player-chapters":
        from playback_chapters import open_strip
        open_strip(sys.argv[2])
    elif sys.argv[1:2] == ["install-embycon"]:
        install_embycon(next(iter(sys.argv[2:]), None))
    elif sys.argv[1:] == ["install-embycon-repository"]:
        if install_embycon_repository():
            browse_embycon_repository()
    elif sys.argv[1:] == ["open-embycon"]:
        open_embycon()
    elif sys.argv[1:] == ["library-ok"]:
        library_action(xbmc, xbmcgui)
    elif len(sys.argv) == 3 and sys.argv[1] == "detail-header":
        from detail_header import show_header

        show_header(sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == "detail-tag":
        from detail_header import select_tag

        select_tag(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 4 and sys.argv[1] == "media-info":
        from media_info import show_media_info

        show_media_info(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] == "load-local-trailers":
        from collection import load_local_trailers

        load_local_trailers(sys.argv[2])
    elif len(sys.argv) == 3 and sys.argv[1] in ("show-extras", "show-local-trailers"):
        from collection import show_bonus_video

        show_bonus_video(sys.argv[2], local_trailers=sys.argv[1] == "show-local-trailers")
    elif len(sys.argv) == 3 and sys.argv[1] in ("choose-film-version", "play-film-version", "play-film-from-start"):
        from film_versions import film_action

        film_action(sys.argv[1], sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == "play-chapter":
        from collection import play_chapter

        play_chapter(sys.argv[2], sys.argv[3])
    elif len(sys.argv) in (5, 6) and sys.argv[1] == "return-to-episode":
        from episode_playback import return_to_episode

        return_to_episode(sys.argv[2], sys.argv[3] == "ended", int(sys.argv[4]),
                          sys.argv[5] if len(sys.argv) == 6 else None)
    elif len(sys.argv) == 4 and sys.argv[1] == "related-select":
        from collection import select_related

        select_related(sys.argv[2], sys.argv[3])
    elif len(sys.argv) == 3 and sys.argv[1] in ("collection", "season", "chapters", "chapter-row"):
        from collection import show_metadata

        show_metadata(sys.argv[1], sys.argv[2])
