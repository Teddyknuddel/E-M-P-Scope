import json
from pathlib import Path
from time import time_ns

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from library_ok import SHOW_INFORMATION, VIDEO_SELECT_ACTION, set_library_keymap


EMBYCON = "plugin.video.embycon"
EMBYCON_REPOSITORY = "repository.embycon"
LOGIN_PENDING = "EmpScopeEmbyConLoginPending"
VIDEO_ACTION_SET = "EmpScopeVideoActionSet"
READY = "EmpScopeEmbyConReady"
NO_MODAL_DIALOG = 9999


def embycon_authenticated(home):
    return bool(home.getProperty(f"{EMBYCON}-AccessToken") and home.getProperty(f"{EMBYCON}-userid"))


def configure_video_action():
    if xbmc.getCondVisibility(f"Skin.HasSetting({VIDEO_ACTION_SET})"):
        return
    response = xbmc.executeJSONRPC(json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "Settings.SetSettingValue",
        "params": {"setting": VIDEO_SELECT_ACTION, "value": SHOW_INFORMATION},
    }))
    if json.loads(response).get("result") is True:
        xbmc.executebuiltin(f"Skin.SetBool({VIDEO_ACTION_SET})", True)


def configure_library_keymap():
    directory = Path(xbmcvfs.translatePath("special://profile/keymaps"))
    try:
        if set_library_keymap(directory, enabled=True):
            xbmc.executebuiltin("ReloadKeymaps()", True)
    except (OSError, ValueError):
        xbmc.log("E.M.P. Scope: Could not install the video-library keymap", xbmc.LOGWARNING)


def open_embycon(startup_window=None):
    home = xbmcgui.Window(10000)
    if not embycon_authenticated(home):
        xbmc.executebuiltin(f"Skin.SetBool({LOGIN_PENDING})", True)
    if startup_window is not None:
        xbmc.executebuiltin("Skin.SetBool(EmbuaryInitMessage)", True)
        xbmc.executebuiltin(f"ReplaceWindow({startup_window or 'home'})", True)
    xbmc.executebuiltin(f"ActivateWindow(Videos,plugin://{EMBYCON}/,return)")


def update_embycon_setup(home):
    enabled = xbmc.getCondVisibility(f"System.AddonIsEnabled({EMBYCON})")
    authenticated = enabled and embycon_authenticated(home)
    pending = xbmc.getCondVisibility(f"Skin.HasSetting({LOGIN_PENDING})")
    if enabled and not authenticated and not pending:
        try:
            unconfigured = not xbmcaddon.Addon(EMBYCON).getSetting("ipaddress").strip()
        except RuntimeError:
            unconfigured = False
        if unconfigured:
            xbmc.executebuiltin(f"Skin.SetBool({LOGIN_PENDING})", True)
            pending = True

    if not authenticated or pending:
        home.clearProperty(READY)
    if not authenticated:
        return
    if pending:
        if xbmcgui.getCurrentWindowDialogId() != NO_MODAL_DIALOG or not xbmc.getCondVisibility("Window.IsActive(home)"):
            return
        restart = xbmcgui.Dialog().ok(
            "EmbyCon ist eingerichtet",
            "Bestätigen Sie mit OK. Kodi startet neu und lädt danach Ihre Emby-Inhalte auf der Startseite.",
        )
        xbmc.executebuiltin(f"Skin.Reset({LOGIN_PENDING})", True)
        if restart:
            xbmc.executebuiltin("RestartApp()")
            return
    if not home.getProperty(READY):
        home.setProperty(READY, "true")
        home.setProperty("EmbuaryWidgetUpdate", str(time_ns()))


def refresh_startup_widgets(home):
    refresh_properties = {
        "W_NextUp": "EmpScopeNextUpRefresh",
        "W_EmbyCon_NextUp": "EmpScopeNextUpRefresh",
        "W_NewEpisodes": "EmpScopeNewSeriesRefresh",
        "W_EmbyCon_NewEpisodes": "EmpScopeNewSeriesRefresh",
        "W_InProgressMedia": "EmpScopeInProgressRefresh",
        "W_EmbyCon_InProgressMedia": "EmpScopeInProgressRefresh",
    }
    embycon_ready = bool(home.getProperty(READY))
    pending = set()
    for position in range(1, 32):
        widget = xbmc.getInfoLabel(f"Skin.String(home_widget_pos_{position})")
        property_name = refresh_properties.get(widget)
        if not property_name or (widget.startswith("W_EmbyCon_") and not embycon_ready):
            continue
        control = 199 + position
        if not xbmc.getCondVisibility(
            f"Integer.IsGreater(Container({control}).NumItems,0) | Container({control}).IsUpdating"
        ):
            pending.add(property_name)
    for property_name in pending:
        home.setProperty(property_name, str(time_ns()))
