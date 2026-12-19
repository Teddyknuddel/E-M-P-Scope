import os
import sys
from pathlib import Path
from time import monotonic, time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from first_run import NO_MODAL_DIALOG, READY


SKIN_ID = "skin.emp.embuary"
DETAILS_ID = "script.embuary.scope.detailansicht"
WATCHED_ADDONS = (SKIN_ID, DETAILS_ID, "script.embuary.scope.helper", "plugin.video.embycon")
BUSY_WINDOWS = (
    "Window.IsVisible(progressdialog) | "
    "Window.IsVisible(busydialog) | Window.IsVisible(busydialognocancel) | "
    "System.ScreenSaverActive"
)


PVR_PROGRESS_DIALOG = 10151
PVR_PROGRESS_HEADINGS = (19004, 19235, 19239)


def pvr_background_progress():
    """Only allow the non-modal PVR progress, not scans, installs or errors."""
    if (not xbmc.getCondVisibility("Window.IsVisible(extendedprogressdialog)")
            or xbmc.getCondVisibility("Skin.HasSetting(EmpScopeShowPvrProgress)")):
        return False
    try:
        heading = xbmcgui.Window(PVR_PROGRESS_DIALOG).getControl(30).getLabel()
        return bool(heading) and heading in {xbmc.getLocalizedString(i) for i in PVR_PROGRESS_HEADINGS}
    except (RuntimeError, AttributeError, TypeError):
        return False


def startup_busy():
    if xbmc.getCondVisibility(BUSY_WINDOWS):
        return True
    is_pvr = pvr_background_progress()
    if xbmcgui.getCurrentWindowDialogId() not in ((NO_MODAL_DIALOG, PVR_PROGRESS_DIALOG) if is_pvr else (NO_MODAL_DIALOG,)):
        return True
    return xbmc.getCondVisibility("Window.IsVisible(extendedprogressdialog)") and not is_pvr


def kodi_process():
    """Return a stable process ID and age, including across Python service restarts."""
    if sys.platform == "win32":
        import ctypes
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

    if 0 <= age < 120:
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
        self.home_since = None
        self.expires = None
        try:
            self.boot_started = claim_kodi_session()
            if self.boot_started is not None:
                self.addons = installed_addons()
                if all(modified < self.boot_started for _, _, modified in self.addons):
                    self.expires = monotonic() + 180
                    xbmc.log("E.M.P. Scope: Automatisches Neuladen nach Kodi-Kaltstart vorgemerkt",
                             xbmc.LOGINFO)
                else:
                    xbmc.log("E.M.P. Scope: Neuladen übersprungen, Add-on-Installation im Kodi-Prozess",
                             xbmc.LOGINFO)
        except (OSError, ValueError, RuntimeError, IndexError, AttributeError, ImportError):
            xbmc.log("E.M.P. Scope: Kodi-Kaltstart konnte nicht sicher erkannt werden",
                     xbmc.LOGWARNING)

    def update(self, skin, player):
        if self.expires is None:
            return

        now = monotonic()
        if now >= self.expires:
            self.expires = None
            xbmc.log("E.M.P. Scope: Kein sicherer Zeitpunkt zum Neuladen beim Kodi-Start",
                     xbmc.LOGINFO)
            return

        if (skin != SKIN_ID or xbmcgui.getCurrentWindowId() != 10000
                or startup_busy() or player.isPlaying()
                or xbmc.getCondVisibility("Skin.HasSetting(EmpScopeEmbyConLoginPending)")):
            self.home_since = None
            return

        if self.home_since is None:
            self.home_since = now
            return

        # A stuck widget can stay "updating" until a full skin refresh.
        # Wait on the main window and connection instead of those widget states.
        delay = 12 if (self.home.getProperty(READY)
                       or not xbmc.getCondVisibility("System.AddonIsEnabled(plugin.video.embycon)")) else 40
        if now - self.home_since < delay:
            return

        self.expires = None
        try:
            if self.addons != installed_addons() or self.monitor.abortRequested():
                return
        except (OSError, RuntimeError):
            return
        xbmc.log("E.M.P. Scope: Startseite nach Kodi-Kaltstart einmalig neu laden", xbmc.LOGINFO)
        xbmc.executebuiltin("ReloadSkin()")
