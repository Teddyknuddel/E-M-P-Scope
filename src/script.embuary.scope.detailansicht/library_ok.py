from urllib.parse import parse_qs, urlsplit

from details import COLLECTION_VIEW, is_embuary_4k, replace_atomic

PREVIOUS_KEYMAP = b"""<keymap>
  <Videos>
    <keyboard>
      <return>RunScript(script.embuary.scope.detailansicht,library-ok)</return>
      <enter>RunScript(script.embuary.scope.detailansicht,library-ok)</enter>
    </keyboard>
    <remote>
      <select>RunScript(script.embuary.scope.detailansicht,library-ok)</select>
    </remote>
  </Videos>
</keymap>
"""
KEYMAP = PREVIOUS_KEYMAP.replace(
    b"    </remote>\n",
    b"""    </remote>
    <mouse>
      <leftclick>RunScript(script.embuary.scope.detailansicht,library-ok)</leftclick>
      <doubleclick id="0">RunScript(script.embuary.scope.detailansicht,library-ok)</doubleclick>
    </mouse>
    <joystick profile="game.controller.default">
      <a>RunScript(script.embuary.scope.detailansicht,library-ok)</a>
    </joystick>
""",
)

VIDEO_WINDOW = 10025
VIDEO_SELECT_ACTION = "myvideos.selectaction"
SHOW_INFORMATION = 3
VIDEO_FOCUS = "[" + " | ".join(f"Control.HasFocus({number})" for number in range(50, int(COLLECTION_VIEW) + 1)) + "]"


def set_library_keymap(directory, enabled):
    path = directory / "empscope-detailansicht-library-ok.xml"
    if path.exists():
        existing = path.read_bytes()
        if existing not in (PREVIOUS_KEYMAP, KEYMAP):
            raise ValueError("Die Tastenzuordnung wurde manuell geändert und bleibt erhalten.")
        if not enabled:
            path.unlink()
            return True
        if existing == KEYMAP:
            return False
    if not enabled:
        return False
    directory.mkdir(parents=True, exist_ok=True)
    replace_atomic(path, KEYMAP)
    return True


VIDEO_TYPES = {"movie", "episode", "musicvideo"}
EMBYCON_PLAY = "plugin://plugin.video.embycon/"


def is_video_selection(xbmc):
    if xbmc.getCondVisibility("ListItem.IsParentFolder"):
        return False
    media_type = xbmc.getInfoLabel("ListItem.DBType").casefold()
    item_type = xbmc.getInfoLabel("ListItem.Property(ItemType)").casefold()
    if media_type in VIDEO_TYPES or item_type in VIDEO_TYPES:
        return True
    if xbmc.getCondVisibility("ListItem.IsFolder"):
        return False
    path = xbmc.getInfoLabel("ListItem.FileNameAndPath").casefold()
    if path.startswith(EMBYCON_PLAY) and "mode=play" in path:
        return True
    return bool(path) and (
        media_type == "video"
        or xbmc.getCondVisibility("Container.Content(files) | ListItem.Property(IsPlayable)")
    )


def is_embycon_extra(xbmc):
    if xbmc.getCondVisibility("ListItem.IsFolder | ListItem.IsParentFolder"):
        return False

    item_path = xbmc.getInfoLabel("ListItem.FileNameAndPath")
    folder_path = xbmc.getInfoLabel("Container.FolderPath")
    if not (item_path.casefold().startswith(EMBYCON_PLAY)
            and folder_path.casefold().startswith(EMBYCON_PLAY)):
        return False

    item = parse_qs(urlsplit(item_path).query)
    folder = parse_qs(urlsplit(folder_path).query)
    return (
        item.get("mode") == ["PLAY"]
        and folder.get("mode") == ["GET_CONTENT"]
        and folder.get("url", [""])[0].split("?", 1)[0].rstrip("/").casefold().endswith("/specialfeatures")
    )


def library_action(xbmc, xbmcgui):
    if xbmcgui.getCurrentWindowId() != VIDEO_WINDOW:
        return
    selected_video = (
        is_embuary_4k(xbmc.getSkinDir())
        and xbmcgui.getCurrentWindowDialogId() == 9999
        and xbmc.getCondVisibility(VIDEO_FOCUS)
        and not is_embycon_extra(xbmc)
        and is_video_selection(xbmc)
    )
    xbmc.executebuiltin("Action(Info)" if selected_video else "Action(Select)")
