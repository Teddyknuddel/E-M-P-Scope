"""Emby playback information, active only while Kodi's PPI is open."""
import json
from time import monotonic_ns
from urllib.parse import urlencode
from urllib.request import Request, build_opener

import xbmc
import xbmcgui

from collection import emby_session, NoRedirect
from episode_playback import EMBY_PLAYING_ID

PREFIX = "EmpScope.PPI."
DEVICE = "plugin.video.embycon-client_id"
FIELDS = ("Method", "Protocol", "Video", "Audio", "Server", "Version", "Reason")
METHODS = {"DirectPlay": "Direct Play", "DirectStream": "Direct Stream",
           "Transcode": "Transcoding", "Transcoding": "Transcoding"}
REASONS = {"VideoCodecNotSupported": "Videocodec nicht unterstützt",
           "AudioCodecNotSupported": "Audiocodec nicht unterstützt",
           "SubtitleCodecNotSupported": "Untertitelformat nicht unterstützt",
           "ContainerNotSupported": "Container nicht unterstützt",
           "ContainerBitrateExceedsLimit": "Bitratenlimit überschritten",
           "VideoBitrateNotSupported": "Videobitrate nicht unterstützt",
           "AudioChannelsNotSupported": "Kanalzahl nicht unterstützt",
           "VideoResolutionNotSupported": "Auflösung nicht unterstützt"}


def protocol(path):
    if path.startswith("\\\\"):
        return "SMB"
    scheme = path.partition("://")[0].lower()
    return scheme.upper() if scheme in ("smb", "http", "https", "nfs", "ftp", "ftps", "sftp") else ""


def clean(value):
    if not isinstance(value, str) or "://" in value:
        return ""
    return " ".join(value.replace("[", "(").replace("]", ")").split())[:160]


def describe(sessions, device, user, item, transport):
    matches = [s for s in sessions if isinstance(s, dict) and device and item and user
               and s.get("DeviceId") == device and s.get("UserId") == user
               and str((s.get("NowPlayingItem") or {}).get("Id", "")) == item]
    data = {"Protocol": transport}
    if len(matches) == 1:
        row = matches[0]
        method = (row.get("PlayState") or {}).get("PlayMethod")
        info = row.get("TranscodingInfo") or {}
    else:
        method, info = None, {}
    if transport in ("SMB", "NFS"):
        method, info = "DirectPlay", {}
    data["Method"] = METHODS.get(method, "")
    for stream in ("Video", "Audio"):
        direct = info.get("Is" + stream + "Direct")
        if method == "DirectPlay" or direct is True:
            data[stream] = "Original"
        elif direct is False:
            codec = clean(info.get(stream + "Codec")).upper()
            data[stream] = "Transkodiert" + (" · " + codec if codec else "")
    if method in ("Transcode", "Transcoding", "DirectStream"):
        reasons = info.get("TranscodeReasons") or info.get("TranscodingReasons") or []
        if isinstance(reasons, str):
            reasons = reasons.split(",")
        data["Reason"] = " · ".join(REASONS.get(r.strip(), r.strip()) for r in reasons
                                    if isinstance(r, str) and r.strip())
    return data


def fetch(server, endpoint, token=""):
    headers = {"Accept": "application/json"}
    if token:
        headers["X-Emby-Token"] = token
    req = Request(server + "/emby/" + endpoint, headers=headers)
    try:
        with build_opener(NoRedirect()).open(req, timeout=2) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def show():
    home = xbmcgui.Window(10000)
    player = xbmc.Player()
    monitor = xbmc.Monitor()
    owner = str(monotonic_ns())
    home.setProperty(PREFIX + "Owner", owner)

    def active():
        return (home.getProperty(PREFIX + "Owner") == owner and
                xbmc.getCondVisibility("Window.IsVisible(playerprocessinfo)") and
                player.isPlayingVideo())

    def display(values):
        for key in FIELDS:
            home.setProperty(PREFIX + key, clean(values.get(key)))
        home.setProperty(PREFIX + "Visible", "true")

    try:
        server_info = {}
        last_server = ""
        for _ in range(10):
            if active():
                break
            if monitor.waitForAbort(0.05):
                return
        while active():
            item = home.getProperty(EMBY_PLAYING_ID)
            device = home.getProperty(DEVICE)
            session = emby_session() if item else None
            if not session:
                return
            server, user, token = session
            path = player.getPlayingFile()
            transport = protocol(path)
            if server != last_server:
                server_info = {}
                last_server = server
            if not home.getProperty(PREFIX + "Visible"):
                display(describe([], device, user, item, transport))
            if not server_info:
                info = fetch(server, "System/Info/Public")
                if isinstance(info, dict):
                    server_info = {"Server": info.get("ServerName"), "Version": info.get("Version")}
            if not active():
                return
            sessions = []
            if device and transport not in ("SMB", "NFS"):
                sessions = fetch(server, "Sessions?" + urlencode({"DeviceId": device}), token)
            if not active() or home.getProperty(EMBY_PLAYING_ID) != item or player.getPlayingFile() != path:
                return
            values = describe(sessions if isinstance(sessions, list) else [], device, user, item, transport)
            display(dict(server_info, **values))
            for _ in range(48 if values.get("Method") else 12):
                if monitor.waitForAbort(0.25) or not active() or home.getProperty(EMBY_PLAYING_ID) != item:
                    return
            if transport in ("SMB", "NFS") and server_info:
                while active() and home.getProperty(EMBY_PLAYING_ID) == item:
                    if monitor.waitForAbort(0.25):
                        return
                return
    except (RuntimeError, ValueError, TypeError, AttributeError, OSError):
        xbmc.log("E.M.P. Scope: Emby playback information unavailable", xbmc.LOGDEBUG)
    finally:
        if home.getProperty(PREFIX + "Owner") == owner:
            for field in ("Visible", "Owner") + FIELDS:
                home.clearProperty(PREFIX + field)
