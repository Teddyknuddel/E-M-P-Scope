"""Show file metadata for the selected title before playback."""
import json
import re
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, build_opener

import xbmc
import xbmcgui
import xbmcvfs

from collection import NoRedirect, emby_session


def read_emby_item(item_id):
    session = emby_session()
    if not session:
        return {}
    server, user_id, token = session
    url = f"{server}/emby/Users/{quote(user_id, safe='')}/Items/{item_id}?format=json"
    request = Request(url, headers={"X-Emby-Token": token})
    with build_opener(NoRedirect()).open(request, timeout=4) as response:
        return json.load(response)


def read_kodi_item(kind, item_id):
    response = json.loads(xbmc.executeJSONRPC(json.dumps({
        "jsonrpc": "2.0", "id": 1,
        "method": f"VideoLibrary.Get{kind.title()}Details",
        "params": {f"{kind}id": int(item_id), "properties": ["title", "file", "streamdetails"]},
    })))
    details = response.get("result", {}).get(f"{kind}details", {})
    if not details:
        return {}
    streams = []
    for stream_type, entries in details.get("streamdetails", {}).items():
        for entry in entries:
            streams.append({**{key.title(): value for key, value in entry.items()}, "Type": stream_type})
    path = details.get("file", "")
    return {
        "Name": details.get("title"),
        "Path": path,
        "Container": Path(path).suffix.lstrip("."),
        "MediaStreams": streams,
    }


def coreelec():
    if not xbmc.getCondVisibility("System.Platform.Linux"):
        return False
    try:
        release = Path("/etc/os-release").read_text(encoding="utf-8")
    except OSError:
        return False
    return any(line.partition("=")[2].strip("\"'").lower() == "coreelec"
               for line in release.splitlines() if line.startswith("ID="))


def hdr_label(stream, show_dv_layers):
    hint = " ".join(str(stream.get(key) or "") for key in
                    ("ExtendedVideoType", "ExtendedVideoSubType", "ExtendedVideoSubTypeDescription",
                     "VideoRange", "VideoRangeType", "Hdrtype", "DisplayTitle"))
    profile = str(stream.get("DoviProfile") or stream.get("DvProfile") or "").strip()
    subtype = re.search(r"\bdoviprofile(\d)(\d)\b", hint, re.IGNORECASE)
    if subtype:
        profile = f"{subtype[1]}.{subtype[2]}"
    elif not re.fullmatch(r"\d+(?:\.\d+)?", profile):
        match = re.search(r"\b(?:dolby\s*vision|dovi|dv)\s*(?:profile|profil|p)?\s*(\d+(?:\.\d+)?)\b",
                          hint, re.IGNORECASE)
        profile = match[1] if match else ""
    if profile or re.search(r"dolby\s*vision|dovi|\bdv\b", hint, re.IGNORECASE):
        if profile:
            label = f"Dolby Vision {profile}"
            if not show_dv_layers or profile.split(".")[0] != "7":
                return label
            layers = {value.upper() for value in re.findall(r"\b(?:FEL|MEL)\b", hint, re.IGNORECASE)}
            return f"{label} {next(iter(layers))}" if len(layers) == 1 else label
        return "Dolby Vision"
    if re.search(r"\bhdr\s*10\s*(?:\+|plus)", hint, re.IGNORECASE):
        return "HDR10+"
    if re.search(r"\bhdr\s*10\b", hint, re.IGNORECASE):
        return "HDR10"
    transfer = str(stream.get("ColorTransfer") or "").lower().strip()
    if transfer in ("arib-std-b67", "hlg") or re.search(r"hyper\s*log\s*gamma|\bhlg\b", hint, re.IGNORECASE):
        return "HLG"
    if transfer in ("smpte2084", "pq"):
        return "HDR (PQ)"
    if re.search(r"\bhdr\b", hint, re.IGNORECASE):
        return "HDR"
    return "SDR" if re.search(r"\bsdr\b", hint, re.IGNORECASE) else ""


def text(value):
    return str(value).replace("[", "(").replace("]", ")").replace("\r", " ").replace("\n", " ")


def rate(value):
    return f"{value / 1000000:.2f} Mbit/s" if isinstance(value, (int, float)) and value > 0 else ""


def values_line(*values):
    return "  ·  ".join(text(value) for value in values if value)


def video_line(stream):
    width, height = stream.get("Width"), stream.get("Height")
    fps = stream.get("RealFrameRate") or stream.get("AverageFrameRate")
    depth = stream.get("BitDepth")
    return values_line(
        str(stream.get("Codec") or "").upper(),
        f"{width} × {height}" if width and height else "",
        f"{fps:.3f}".rstrip("0").rstrip(".") + " fps" if isinstance(fps, (int, float)) and fps > 0 else "",
        f"{depth} bit" if depth else "",
        stream.get("AspectRatio") or stream.get("Aspect"), stream.get("ColorSpace"), rate(stream.get("BitRate")),
    )


def render_report(item, show_dv_layers, german):
    file_label, subtitle, track, channels, default, forced = (
        ("DATEI", "UNTERTITEL", "Spur", "Kanäle", "Standard", "Erzwungen") if german else
        ("FILE", "SUBTITLES", "Track", "channels", "Default", "Forced"))
    sources = item.get("MediaSources") or [item]
    sections = []
    for source in sources:
        name = source.get("Name") if len(sources) > 1 else ""
        size = source.get("Size")
        path = source.get("Path") or item.get("Path")
        groups = {}
        for stream in source.get("MediaStreams") or item.get("MediaStreams") or []:
            kind = str(stream.get("Type") or "").lower()
            if kind == "video":
                line = video_line(stream)
                dynamic_range = hdr_label(stream, show_dv_layers)
                if dynamic_range:
                    range_label = "Dynamikumfang" if german else "Dynamic range"
                    line = "\n".join(filter(None, (line, values_line(range_label, dynamic_range))))
            elif kind in ("audio", "subtitle"):
                index = stream.get("Index")
                count = stream.get("Channels")
                line = values_line(
                    f"{track} {index}" if index is not None else "", stream.get("Language"),
                    str(stream.get("Codec") or "").upper(), str(stream.get("Profile") or "").upper(),
                    f"{count} {channels}" if count else "", default if stream.get("IsDefault") else "",
                    forced if stream.get("IsForced") else "",
                )
            else:
                continue
            if line:
                groups.setdefault(kind, []).append(line)
        section = [text(name)] if name else []
        for kind, heading in (("video", "VIDEO"), ("audio", "AUDIO"), ("subtitle", subtitle)):
            if groups.get(kind):
                section.append(f"[B]{heading}[/B]\n" + "\n".join(groups[kind]))
        file_line = values_line(str(source.get("Container") or item.get("Container") or "").upper(),
                                f"{size / 2**30:.2f} GiB" if isinstance(size, (int, float)) and size > 0 else "",
                                rate(source.get("BitRate")))
        if file_line or path:
            section.append(f"[B]{file_label}[/B]\n" + "\n".join(x for x in (file_line, text(path) if path else "") if x))
        if section:
            sections.append("\n\n".join(section))
    return "\n\n".join(sections)


class MediaInfoDialog(xbmcgui.WindowXMLDialog):
    def onInit(self):
        self.getControl(10).setLabel(self.heading)
        self.getControl(20).setText(self.report)


def show_media_info(kind, item_id):
    german = xbmc.getLanguage(xbmc.ISO_639_1).lower() == "de"
    try:
        if kind == "emby" and re.fullmatch(r"[A-Za-z0-9_-]+", item_id):
            item = read_emby_item(item_id)
        elif kind in ("movie", "episode") and item_id.isdecimal():
            item = read_kodi_item(kind, item_id)
        else:
            return
        report = render_report(item, coreelec(), german)
    except (OSError, ValueError, RuntimeError):
        report = ""
    if not report:
        xbmcgui.Dialog().ok("Media Info", "Keine technischen Dateidaten verfügbar."
                            if german else "No technical file information is available.")
        return

    heading = "Media Info"
    if item.get("Name"):
        heading += "  ·  " + text(item["Name"])
    dialog = MediaInfoDialog("script-empscope-media-info.xml",
                            xbmcvfs.translatePath("special://skin/xml/"), "default")
    dialog.heading = heading
    dialog.report = report
    dialog.doModal()
