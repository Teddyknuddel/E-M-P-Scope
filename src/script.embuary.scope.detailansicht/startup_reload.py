import ctypes
import os
import sys
from pathlib import Path
from time import monotonic, time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from first_run import NO_MODAL_DIALOG, READY, startup_widget_positions


SKIN_ID = "skin.emp.embuary"
DETAILS_ID = "script.embuary.scope.detailansicht"
WATCHED_ADDONS = (SKIN_ID, DETAILS_ID, "script.embuary.scope.helper", "plugin.video.embycon")
RECOVERY_WIDGETS = {"W_NextUp", "W_EmbyCon_NextUp", "W_NewEpisodes", "W_EmbyCon_NewEpisodes"}
BUSY_WINDOWS = (
    "Window.IsVisible(progressdialog) | Window.IsVisible(extendedprogressdialog) | "
    "Window.IsVisible(busydialog) | Window.IsVisible(busydialognocancel) | "
    "System.ScreenSaverActive"
)


def kodi_process():
    """Return a stable process ID and age, including across Python service restarts."""
    if sys.platform == "win32":
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        kernel.GetProcessTimes.restype = wintypes.BOOL
        created, exited, kernel_time, user_time = (wintypes.FILETIME() for _ in range(4))
        if not kernel.GetProcessTimes(kernel.GetCurrentProcess(), ctypes.byref(created),
                                      ctypes.byref(exited), ctypes.byref(kernel_time),
                                      ctypes.byref(user_time)):
            raise OSError("Kodi process creation time unavailable")
        ticks = (created.dwHighDateTime << 32) | created.dwLowDateTime
        return f"{os.getpid()}-{ticks}", time() - (ticks / 10_000_000 - 11_644_473_600)

    if sys.platform.startswith("linux"):
        uptime = float(Path("/proc/uptime").read_text().split()[0])
        fields = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()
        ticks = int(fields[19])
        age = uptime - ticks / os.sysconf("SC_CLK_TCK")
        return f"{os.getpid()}-{ticks}", age
    raise OSError("Kodi process creation time unavailable")


def claim_kodi_session():
    key, age = kodi_process()
    folder = Path(xbmcvfs.translatePath("special://temp"))
    marker = folder / f"emp-scope-startup-{key}.lock"
    try:
        # Keep the claim across a skin reload and any restart of the add-on service.
        marker.touch(exist_ok=False)
    except FileExistsError:
        return None

    for stale in folder.glob("emp-scope-startup-*.lock"):
        try:
            if time() - stale.stat().st_mtime > 172_800:
                stale.unlink()
        except OSError:
            pass

    if 0 <= age < 45:
        return time() - age
    return None


def installed_addons():
    addons = []
    for addon_id in WATCHED_ADDONS:
        try:
            addon = xbmcaddon.Addon(addon_id)
            path = xbmcvfs.translatePath(addon.getAddonInfo("path"))
            manifest = (Path(path) / "addon.xml").stat()
            addons.append((addon_id, addon.getAddonInfo("version"),
                           max(manifest.st_ctime, manifest.st_mtime)))
        except RuntimeError:
            if addon_id != "plugin.video.embycon":
                raise
    return addons


class StartupReload:
    def __init__(self, monitor, home):
        self.monitor = monitor
        self.home = home
        self.ready_at = None
        self.expires = None
        try:
            self.boot_started = claim_kodi_session()
            if self.boot_started is not None:
                self.addons = installed_addons()
                if all(modified < self.boot_started for _, _, modified in self.addons):
                    self.expires = monotonic() + 150
        except (OSError, ValueError, RuntimeError, IndexError, AttributeError):
            xbmc.log("E.M.P. Scope: Startseiten-Neuladen konnte nicht sicher vorbereitet werden",
                     xbmc.LOGDEBUG)

    def update(self, skin, player):
        if self.expires is None:
            return

        now = monotonic()
        if now >= self.expires:
            self.expires = None
            return
        if (skin != SKIN_ID or not xbmc.getCondVisibility("Window.IsActive(home)")
                or xbmcgui.getCurrentWindowDialogId() != NO_MODAL_DIALOG
                or xbmc.getCondVisibility(BUSY_WINDOWS) or player.isPlaying()
                or xbmc.getCondVisibility("Skin.HasSetting(EmpScopeEmbyConLoginPending)")):
            self.ready_at = None
            return

        controls = []
        for position, widget in startup_widget_positions():
            if widget not in RECOVERY_WIDGETS:
                continue
            needs_embycon = widget.startswith("W_EmbyCon_") or (
                widget == "W_NextUp" and not xbmc.getCondVisibility("Library.HasContent(tvshows)")
            )
            if needs_embycon and not self.home.getProperty(READY):
                self.ready_at = None
                return
            controls.append(199 + position)
        if not controls:
            return
        if all(xbmc.getCondVisibility(f"Integer.IsGreater(Container({control}).NumItems,0)")
               for control in controls):
            self.expires = None
            return
        if self.ready_at is None:
            self.ready_at = now
            return
        if (now - self.ready_at < 20 or not xbmc.getCondVisibility("System.IdleTime(5)")
                or any(xbmc.getCondVisibility(f"Container({control}).IsUpdating")
                       for control in controls)):
            return

        self.expires = None
        try:
            if self.addons != installed_addons() or self.monitor.abortRequested():
                return
        except (OSError, RuntimeError):
            return
        xbmc.log("E.M.P. Scope: Startseite nach Kodi-Kaltstart einmalig neu laden", xbmc.LOGINFO)
        xbmc.executebuiltin("ReloadSkin()")
