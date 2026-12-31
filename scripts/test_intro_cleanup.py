import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

module = Path(__file__).resolve().parents[1] / 'src/script.embuary.scope.detailansicht/intro_repair.py'
repair = runpy.run_path(str(module))
sample = """class SkipIntroMonitor:
    def run(self):
        skip_intro_dialog = None
        intro_end_sec = 10
        while not monitor.abortRequested():
            play_time = player.getTime()
            if player.getPlayingFile() != 'episode':
                break
            if skip_intro_dialog is None and 1 < play_time < intro_end_sec:
                skip_intro_dialog = prompt
                skip_intro_dialog.show()
            if play_time > intro_end_sec:
                if skip_intro_dialog is not None:
                    skip_intro_dialog.close()
                break
            if skip_intro_dialog is not None and not skip_intro_dialog.dialog_open:
                if skip_intro_dialog.confirm:
                    player.seekTime(intro_end_sec)
                break
            monitor.waitForAbort(1.0)
"""


class Cleanup(unittest.TestCase):
    def setUp(self):
        self.player = Mock()
        self.player.getTime.side_effect = [2, 10]
        self.player.getPlayingFile.return_value = 'episode'
        self.prompt = Mock(dialog_open=True)
        self.monitor = Mock()
        self.monitor.abortRequested.side_effect = [False, False, True]
        self.kodi, self.gui = Mock(), Mock()
        self.kodi.getSkinDir.return_value = 'skin.emp.embuary'
        env = dict(player=self.player, prompt=self.prompt, monitor=self.monitor,
                   xbmc=self.kodi, xbmcgui=self.gui)
        exec(repair['corrected'](sample), env)
        instance = env['SkipIntroMonitor']()
        instance.original_play_path = 'episode'
        self.play = instance.run

    def test_draw_behind_button_once_before_close(self):
        events = []
        self.player.getTime.side_effect = [2, 8, 9, 10]
        self.monitor.abortRequested.side_effect = [False] * 4
        self.prompt.close.side_effect = lambda: events.append('closed')
        self.monitor.waitForAbort.side_effect = lambda delay: events.append(delay)
        notify = self.gui.Dialog.return_value.notification
        notify.side_effect = lambda *a, **k: events.append('toast')
        self.play()
        self.assertEqual(events, [1.0, 'toast', 1.0, 1.0, 'closed'])
        notify.assert_called_once_with('E.M.P. Scope', 'EMP.Scope.IntroRefresh.2',
                                       time=3000, sound=False)
        self.player.seekTime.assert_not_called()
        self.prompt.getControl.assert_not_called()

    def test_guard_dismissal(self):
        self.player.getTime.side_effect = [9]
        self.prompt.confirm = self.prompt.dialog_open = False
        self.play()
        self.gui.Dialog.assert_not_called()

    def test_other_skin(self):
        self.player.getTime.side_effect = [9, 10]
        self.kodi.getSkinDir.return_value = 'skin.estuary'
        self.play()
        self.gui.Dialog.assert_not_called()

    def test_filter_internal_message_only(self):
        from xml.etree import ElementTree as ET
        tree = ET.parse(module.parents[1] / 'skin.emp.embuary/xml/DialogNotification.xml')
        match = 'String.IsEqual(Control.GetLabel(402),EMP.Scope.IntroRefresh.2)'
        toast, normal = tree.findall('./controls/control[@type="group"]')
        self.assertIn('!' + match, normal.findtext('visible'))
        self.assertEqual(toast.findtext('visible'), match + ' + Window.IsVisible(SkipIntroDialog.xml)')
        self.assertLess(int(tree.findtext('zorder')), 200)
        x,y,w,h = [int(toast.findtext(k)) for k in ('left','top','width','height')]
        self.assertTrue(3180 < x < x+w < 3720 and 1755 < y < y+h < 1965)
        self.assertTrue(toast.find('control/texture').get('colordiffuse').startswith('FF'))

    def test_end(self):
        self.play()
        self.prompt.close.assert_called_once()
        self.player.seekTime.assert_not_called()
        self.gui.Dialog.assert_not_called()

    def test_notification_error_still_closes(self):
        self.player.getTime.side_effect = [9, 10]
        self.gui.Dialog.return_value.notification.side_effect = RuntimeError()
        self.play()
        self.prompt.close.assert_called_once()

    def test_manual_close_during_wait(self):
        def wait(delay):
            self.prompt.dialog_open = False
        self.monitor.waitForAbort.side_effect = wait
        self.play()
        self.prompt.close.assert_not_called()

    def test_error(self):
        self.player.getTime.side_effect = [2, RuntimeError()]
        with self.assertRaises(RuntimeError):
            self.play()
        self.prompt.close.assert_called_once()

    def test_changed_file(self):
        self.player.getPlayingFile.side_effect = ['episode', 'other']
        self.play()
        self.prompt.close.assert_called_once()

    def test_abort(self):
        self.monitor.abortRequested.side_effect = [False, True]
        self.play()
        self.prompt.close.assert_called_once()

    def test_confirm(self):
        self.prompt.dialog_open = False
        self.prompt.confirm = True
        self.play()
        self.player.seekTime.assert_called_once_with(10)
        self.gui.Dialog.assert_not_called()
        self.prompt.close.assert_not_called()

    def test_install(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'skip_intro_dialog.py'
            backup = Path(folder) / 'backup'
            path.write_bytes(sample.encode())
            self.assertTrue(repair['install'](path, backup))
            self.assertFalse(repair['install'](path, backup))
            self.assertEqual(next(backup.iterdir()).read_bytes(), sample.encode())
            path.write_bytes(b'unknown = True')
            with self.assertRaises(ValueError):
                repair['install'](path, backup)
            self.assertEqual(path.read_bytes(), b'unknown = True')


class UpdateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.file = Path(directory.name) / 'skip_intro_dialog.py'
        self.backups = self.file.parent / 'backups'
        self.file.write_bytes(sample.encode())
        self.checker = repair['UpdateCheck']()

    def check(self):
        return self.checker.check(self.file, self.backups)

    def test_opt_in_and_disable(self):
        self.check()
        self.check()
        self.assertEqual(self.file.read_bytes(), sample.encode())
        self.assertTrue(repair['enable'](self.file, self.backups))
        (self.backups / repair['FLAG']).unlink()
        self.file.write_bytes(sample.encode())
        self.check()
        self.check()
        self.assertEqual(self.file.read_bytes(), sample.encode())

    def test_previous_repair_and_repeated_updates(self):
        repair['install'](self.file, self.backups)
        self.assertFalse(repair['enable'](self.file, self.backups))
        for _ in range(2):
            self.file.write_bytes(sample.encode())
            self.assertIsNone(self.check())
            self.assertEqual(self.file.read_bytes(), sample.encode())
            self.assertIn('erneut repariert', self.check())
            self.assertEqual(self.file.read_text(), repair['corrected'](sample))
            self.assertIsNone(self.check())
            self.assertIsNone(self.check())

    def test_changed_monitor_left_intact(self):
        repair['enable'](self.file, self.backups)
        changed = sample.replace('intro_end_sec = 10', 'intro_end_sec = 12').encode()
        self.file.write_bytes(changed)
        self.assertIsNone(self.check())
        self.assertIn('prüfen', self.check())
        self.assertIsNone(self.check())
        self.assertEqual(self.file.read_bytes(), changed)

    def test_no_backup_no_enrollment(self):
        self.file.write_text(repair['corrected'](sample))
        with self.assertRaises(ValueError):
            repair['enable'](self.file, self.backups)
        self.assertFalse((self.backups / repair['FLAG']).exists())

    def test_playback_defers_repair(self):
        import sys
        from unittest.mock import patch
        repair['enable'](self.file, self.backups)
        self.file.write_bytes(sample.encode())
        self.check()
        player = Mock()
        player.isPlaying.return_value = True
        with patch.dict(sys.modules, xbmc=Mock(), xbmcgui=Mock()):
            self.checker.tick(player)
        self.assertIsNone(self.check())
        self.assertEqual(self.file.read_bytes(), sample.encode())

    def test_replacement_during_install(self):
        changed = b'new_version = True'
        self.file.write_bytes(changed)
        with self.assertRaises(OSError):
            repair['install'](self.file, self.backups, expected=sample.encode())
        self.assertEqual(self.file.read_bytes(), changed)

    def test_legacy_auto_migration(self):
        repair['enable'](self.file, self.backups)
        old = repair['corrected'](sample, legacy=True)
        self.file.write_text(old)
        self.assertIsNone(self.check())
        self.assertIn('erneut repariert', self.check())
        self.assertEqual(self.file.read_text(), repair['corrected'](sample))
        self.assertFalse(repair['install'](self.file, self.backups))
        self.assertFalse(repair['enable'](self.file, self.backups))

    def test_legacy_manual_migration(self):
        repair['install'](self.file, self.backups)
        self.file.write_text(repair['corrected'](sample, legacy=True))
        self.assertTrue(repair['install'](self.file, self.backups))
        self.assertIn('IntroRefresh.2', self.file.read_text())
        self.assertFalse((self.backups / repair['FLAG']).exists())

    def test_legacy_unknown_edit(self):
        repair['enable'](self.file, self.backups)
        old = repair['corrected'](sample, legacy=True) + '# modified'
        self.file.write_text(old)
        self.check()
        self.assertIn('prüfen', self.check())
        self.assertEqual(self.file.read_text(), old)

    def test_migrate_hide_patch(self):
        repair['enable'](self.file, self.backups)
        old = repair['corrected'](sample, legacy='hide')
        self.assertNotIn('IntroRefresh', old)
        self.file.write_text(old)
        self.assertIsNone(self.check())
        self.assertIn('erneut repariert', self.check())
        self.assertIn('IntroRefresh', self.file.read_text())
        self.assertFalse(repair['install'](self.file, self.backups))

    def test_migrate_transparent_notification(self):
        repair['enable'](self.file, self.backups)
        old = repair['corrected'](sample, legacy='after')
        self.assertIn('IntroRefresh.1', old)
        self.file.write_text(old)
        self.assertIsNone(self.check())
        self.assertIn('erneut repariert', self.check())
        self.assertIn('IntroRefresh.2', self.file.read_text())
        self.assertNotIn('IntroRefresh.1', self.file.read_text())
