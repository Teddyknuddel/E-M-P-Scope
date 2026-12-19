"""Remember EmbyCon music views by content, never by album/artist ID."""
import time
from urllib.parse import urlsplit, parse_qs

import xbmc

MODES = ("52", "50", "53")
SETTINGS = {"artists": "EmpScopeMusicViewArtists", "albums": "EmpScopeMusicViewAlbums",
            "songs": "EmpScopeMusicViewSongs"}
DEFAULTS = {"artists": "52", "albums": "52", "songs": "53"}
LEGACY = "EmpScopeMusicView"
SKIN = "skin.emp.embuary"


def music_context():
    """Only recognize actual EmbyCon music containers, not video or native dialogs."""
    if xbmc.getSkinDir() != SKIN or not xbmc.getCondVisibility("Window.IsActive(music)"):
        return None
    path = xbmc.getInfoLabel("Container.FolderPath")
    parsed = urlsplit(path)
    if parsed.scheme != "plugin":
        return None
    query = parse_qs(parsed.query)
    if parsed.netloc == "script.embuary.scope.helper":
        if query.get("info", [""])[0] != "embymusictracks":
            return None
    elif parsed.netloc != "plugin.video.embycon":
        return None
    for kind in SETTINGS:
        if xbmc.getCondVisibility("Container.Content(%s)" % kind):
            return path, kind
    # Some EmbyCon routes identify their content only via media_type.
    if parsed.netloc == "plugin.video.embycon":
        media = query.get("media_type", [""])[0].lower()
        kind = {"musicalbum": "albums", "musicalbums": "albums",
                "musicartist": "artists", "musicartists": "artists",
                "audio": "songs", "song": "songs", "songs": "songs"}.get(media)
        if kind:
            return path, kind
    return None


def preferred(kind):
    value = xbmc.getInfoLabel("Skin.String(%s)" % SETTINGS[kind])
    if value in MODES:
        return value
    old = xbmc.getInfoLabel("Skin.String(%s)" % LEGACY)
    return old if old in MODES else DEFAULTS[kind]


def choose_view(mode, context=None):
    if mode not in MODES or not xbmc.getCondVisibility("Window.IsActive(music)"):
        return
    context = context or music_context()
    setting = SETTINGS[context[1]] if context else LEGACY
    xbmc.executebuiltin("Skin.SetString(%s,%s)" % (setting, mode), True)
    xbmc.executebuiltin("Container.SetViewMode(%s)" % mode)


class MusicViewTracker:
    """Apply once per stable path, with one delayed verification for Kodi's
    asynchronous view restoration. No native Window/control access or reloads."""
    def __init__(self):
        self.target = None
        self.since = 0.0
        self.checks = 0

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        context = music_context()
        if not context:
            self.target = None
            self.checks = 0
            return
        mode = preferred(context[1])
        target = (context, mode)
        if target != self.target:
            self.target, self.since, self.checks = target, now, 0
            return
        if self.checks >= 2 or now - self.since < (0.50 if self.checks == 0 else 1.50):
            return
        if xbmc.getCondVisibility("Window.IsVisible(busydialog) | Window.IsVisible(busydialognocancel) | Window.IsVisible(progressdialog) | Window.IsVisible(extendedprogressdialog)"):
            return
        # Recheck path/category immediately before sending the built-in.
        if music_context() != context:
            return
        if not xbmc.getCondVisibility("Control.IsVisible(%s)" % mode):
            xbmc.executebuiltin("Container.SetViewMode(%s)" % mode)
        self.checks += 1
