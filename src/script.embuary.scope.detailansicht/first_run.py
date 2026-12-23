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
UPNEXT = "service.upnext"
UPNEXT_PENDING = "EmpScopeUpNextSetupPending"
UPNEXT_DONE = "EmpScopeUpNextSetupDone"
READY = "EmpScopeEmbyConReady"
NO_MODAL_DIALOG = 9999


def embycon_authenticated(home):
    return bool(home.getProperty(f"{EMBYCON}-AccessToken") and home.getProperty(f"{EMBYCON}-userid"))


def configure_upnext():
    """Only enable the service during first setup. Never change its preferences."""
    def marked(name):
        return xbmc.getCondVisibility(f"Skin.HasSetting({name})")

    try:
        if marked(UPNEXT_DONE):
            return True
        if not marked(UPNEXT_PENDING):
            # Existing profiles predate this feature. Respect their disabled services.
            if marked(VIDEO_ACTION_SET):
                return True
            xbmc.executebuiltin(f"Skin.SetBool({UPNEXT_PENDING})", True)
        if not xbmc.getCondVisibility(f"System.AddonIsEnabled({UPNEXT})"):
            response = json.loads(xbmc.executeJSONRPC(json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "Addons.SetAddonEnabled",
                "params": {"addonid": UPNEXT, "enabled": True},
            })))
            if not isinstance(response, dict) or response.get("result") != "OK":
                return False
        xbmc.executebuiltin(f"Skin.SetBool({UPNEXT_DONE})", True)
        xbmc.executebuiltin(f"Skin.Reset({UPNEXT_PENDING})", True)
        return True
    except (RuntimeError, ValueError, TypeError):
        return False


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


def startup_widget_positions():
    for position in range(1, 32):
        yield position, xbmc.getInfoLabel(f"Skin.String(home_widget_pos_{position})")


def refresh_startup_widgets(home, *, embycon):
    refresh_properties = {
        # The Home.NextUp override consumes the common reload property.
        "W_NextUp": "EmbuaryWidgetUpdate",
        "W_EmbyCon_NextUp": "EmpScopeNextUpRefresh",
        "W_NewEpisodes": "EmpScopeNewSeriesRefresh",
        "W_EmbyCon_NewEpisodes": "EmpScopeNewSeriesRefresh",
        "W_InProgressMedia": "EmpScopeInProgressRefresh",
        "W_EmbyCon_InProgressMedia": "EmpScopeInProgressRefresh",
    }
    pending = set()
    updating = set()
    for position, widget in startup_widget_positions():
        property_name = refresh_properties.get(widget)
        if not property_name:
            continue
        uses_embycon = widget.startswith("W_EmbyCon_") or (
            widget == "W_NextUp" and not xbmc.getCondVisibility("Library.HasContent(tvshows)")
        )
        if uses_embycon != embycon:
            continue
        control = 199 + position
        if xbmc.getCondVisibility(f"Container({control}).IsUpdating"):
            updating.add(property_name)
        elif not xbmc.getCondVisibility(f"Integer.IsGreater(Container({control}).NumItems,0)"):
            pending.add(property_name)

    for name in pending - updating:
        home.setProperty(name, str(time_ns()))
    return bool(pending - updating), bool(updating)
