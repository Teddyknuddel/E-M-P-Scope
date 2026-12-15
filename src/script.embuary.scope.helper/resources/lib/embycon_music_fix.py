"""Repair the known EmbyCon nullable track number crash, including after updates."""
import os
import re
import tempfile
import time
from pathlib import Path
import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs
from resources.lib.embycon_fanart_fix import check_fanart_fix

_last_check = -60.0
_original = re.compile(rb"(?m)^( {8})info_tag_music\.setTrack\(item_details\.track_number\)(\r?\n)")
_replacement = rb"\1info_tag_music.setTrack(int(item_details.track_number or 0))\2"

def check_music_fix():
    global _last_check
    now = time.monotonic()
    if now - _last_check < 30:
        return
    if xbmc.getSkinDir() != "skin.emp.embuary" or xbmc.Player().isPlaying():
        return
    _last_check = now
    temp = None
    try:
        if not xbmc.getCondVisibility("System.HasAddon(plugin.video.embycon)"):
            return
        emby = xbmcaddon.Addon("plugin.video.embycon")
        check_fanart_fix(emby)
        target = Path(xbmcvfs.translatePath(emby.getAddonInfo("path"))) / "resources" / "lib" / "item_functions.py"
        original = target.read_bytes()
        patched, count = _original.subn(_replacement, original)
        if count != 1:
            return
        compile(patched, str(target), "exec")
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(patched)
        if target.read_bytes() != original:
            return
        os.chmod(temp, target.stat().st_mode)
        os.replace(temp, target)
        xbmc.log("E.M.P. Scope: EmbyCon missing track number fix applied; restart Kodi", xbmc.LOGINFO)
        message = ("Musikfehler behoben. Bitte Kodi neu starten." if xbmc.getLanguage(xbmc.ISO_639_1).lower() == "de"
                   else "Music fix applied. Please restart Kodi.")
        xbmcgui.Dialog().notification("EmbyCon", message, xbmcgui.NOTIFICATION_INFO, 10000)
    except Exception as exc:
        xbmc.log("E.M.P. Scope: EmbyCon music fix: " + type(exc).__name__, xbmc.LOGWARNING)
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
