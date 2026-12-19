import ast
import importlib.util
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "src/script.embuary.scope.helper/resources/lib/music_views.py"


class FakeKodi(types.ModuleType):
    def __init__(self):
        super().__init__("xbmc")
        self.skin = "skin.emp.embuary"
        self.active = True
        self.path = "plugin://script.embuary.scope.helper/?info=embymusictracks&album_id=1"
        self.kind = "albums"
        self.view = "52"
        self.settings = {}
        self.actions = []
        self.busy = False

    def getSkinDir(self):
        return self.skin

    def getInfoLabel(self, label):
        if label == "Container.FolderPath":
            return self.path
        return self.settings.get(label.removeprefix("Skin.String(").removesuffix(")"), "")

    def getCondVisibility(self, condition):
        if condition == "Window.IsActive(music)":
            return self.active
        if condition.startswith("Container.Content("):
            return condition == "Container.Content(%s)" % self.kind
        if condition.startswith("Control.IsVisible("):
            return condition == "Control.IsVisible(%s)" % self.view
        return self.busy

    def executebuiltin(self, command, wait=False):
        self.actions.append(command)
        if command.startswith("Skin.SetString("):
            key, value = command[15:-1].split(",")
            self.settings[key] = value
        elif command.startswith("Container.SetViewMode("):
            self.view = command[22:-1]


class MusicViewsTest(unittest.TestCase):
    def setUp(self):
        self.kodi = FakeKodi()
        spec = importlib.util.spec_from_file_location("music_views", MODULE)
        self.module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {"xbmc": self.kodi}):
            spec.loader.exec_module(self.module)

    def test_separate_preferences_and_legacy_migration(self):
        m, k = self.module, self.kodi
        self.assertEqual(m.preferred("songs"), "53")
        k.settings[m.LEGACY] = "50"
        self.assertEqual(m.preferred("artists"), "50")
        m.choose_view("53")
        self.assertEqual(m.preferred("albums"), "53")
        self.assertEqual(m.preferred("artists"), "50")
        k.kind = "songs"
        m.choose_view("52")
        self.assertEqual(m.preferred("songs"), "52")
        self.assertEqual(m.preferred("albums"), "53")

    def test_different_album_and_cd_paths_share_preferred_view(self):
        k, m = self.kodi, self.module
        k.settings[m.SETTINGS["albums"]] = "53"
        watcher = m.MusicViewTracker()
        watcher.tick(0)
        watcher.tick(0.6)
        self.assertEqual(k.view, "53")
        k.view = "52"  # Kodi's late cached restoration.
        watcher.tick(1.6)
        self.assertEqual(k.view, "53")
        k.path += "&disc=1"
        k.view = "52"
        watcher.tick(2)
        watcher.tick(2.6)
        self.assertEqual(k.view, "53")
        k.path = "plugin://plugin.video.embycon/?media_type=MusicAlbum&url=other"
        k.view = "52"
        watcher.tick(3)
        watcher.tick(3.6)
        self.assertEqual(k.view, "53")

    def test_no_actions_during_busy_dialog_or_other_skin(self):
        k, m = self.kodi, self.module
        k.settings[m.SETTINGS["albums"]] = "53"
        w = m.MusicViewTracker()
        k.busy = True
        w.tick(0)
        w.tick(1)
        self.assertEqual(k.actions, [])
        k.busy = False
        k.active = False
        w.tick(2)
        k.active = True
        k.skin = "skin.estuary"
        w.tick(3)
        w.tick(4)
        self.assertEqual(k.actions, [])

    def test_other_plugins_and_video_are_not_changed(self):
        k, m = self.kodi, self.module
        for path in ("plugin://unrelated/?media_type=MusicAlbum",
                     "plugin://script.embuary.scope.helper/?info=widget"):
            k.path = path
            self.assertIsNone(m.music_context())
        k.path = "plugin://plugin.video.embycon/?media_type=movies"
        k.kind = "movies"
        self.assertIsNone(m.music_context())

    def test_no_native_window_access_or_reload(self):
        source = MODULE.read_text(encoding="utf-8")
        attrs = {node.attr for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Attribute)}
        self.assertNotIn("getControl", attrs)
        self.assertNotIn("Window", attrs)
        self.assertNotIn("ReloadSkin", source)


if __name__ == "__main__":
    unittest.main()
