import ast
import pathlib
import unittest

SOURCE = pathlib.Path(__file__).resolve().parents[1] / "src/script.embuary.scope.detailansicht/startup_reload.py"

class StartupSafetyTests(unittest.TestCase):
    def test_startup_never_accesses_native_dialog_controls(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        attrs = {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)}
        self.assertNotIn("getControl", attrs)
        self.assertNotIn("Window", attrs)

    def test_native_progress_blocks_automatic_skin_reload(self):
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn("Window.IsVisible(extendedprogressdialog)", source)
        self.assertIn("or xbmc.getCondVisibility(BUSY_WINDOWS)", source)
        self.assertIn("getCurrentWindowDialogId() != NO_MODAL_DIALOG", source)
