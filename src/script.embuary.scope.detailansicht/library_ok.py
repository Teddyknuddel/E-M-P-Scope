import json

from details import COLLECTION_VIEW, is_embuary_4k, replace_atomic

KEYMAP = b"""<keymap>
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

VIDEO_WINDOW = 10025
VIDEO_SELECT_ACTION = "myvideos.selectaction"
SHOW_INFORMATION = 3
VIDEO_FOCUS = "[" + " | ".join(f"Control.HasFocus({number})" for number in range(50, int(COLLECTION_VIEW) + 1)) + "]"


def set_library_keymap(directory, enabled):
    path = directory / "empscope-detailansicht-library-ok.xml"
    if path.exists():
        if path.read_bytes() != KEYMAP:
            raise ValueError("Die Tastenzuordnung wurde manuell geändert und bleibt erhalten.")
        if not enabled:
            path.unlink()
            return True
        return False
    if not enabled:
        return False
    directory.mkdir(parents=True, exist_ok=True)
    replace_atomic(path, KEYMAP)
    return True


def library_action(xbmc, xbmcgui):
    if xbmcgui.getCurrentWindowId() != VIDEO_WINDOW:
        return
    selected_video = (
        is_embuary_4k(xbmc.getSkinDir())
        and xbmcgui.getCurrentWindowDialogId() == 9999
        and xbmc.getCondVisibility(VIDEO_FOCUS)
        and not xbmc.getCondVisibility("ListItem.IsFolder")
        and any(
            xbmc.getInfoLabel(label).lower().startswith("plugin://plugin.video.embycon")
            for label in ("ListItem.Path", "ListItem.FolderPath", "ListItem.FileNameAndPath",
                          "Container.FolderPath")
        )
        and bool(xbmc.getInfoLabel("ListItem.Property(id)"))
        and any(
            xbmc.getInfoLabel(label).casefold() == "episode"
            for label in ("ListItem.DBType", "ListItem.Property(ItemType)")
        )
    )
    if selected_video:
        response = xbmc.executeJSONRPC(json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "Settings.GetSettingValue",
            "params": {"setting": VIDEO_SELECT_ACTION},
        }))
        selected_video = json.loads(response).get("result", {}).get("value") == SHOW_INFORMATION
    xbmc.executebuiltin("Action(Info)" if selected_video else "Action(Select)")
