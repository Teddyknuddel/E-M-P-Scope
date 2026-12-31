from pathlib import Path
import runpy
import sys
import unittest
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / 'src'
SCRIPT = ROOT / 'script.embuary.scope.detailansicht/scope_intro.py'
XML = ROOT / 'skin.emp.embuary/xml/Custom_1160_Intro.xml'


def item(start=4, end=12):
    return {'Type': 'Episode', 'Chapters': [
        {'MarkerType': 'IntroEnd', 'StartPositionTicks': str(end * 10000000)},
        {'MarkerType': 'Chapter', 'StartPositionTicks': 0},
        {'MarkerType': 'IntroStart', 'StartPositionTicks': start * 10000000}]}


class ScopeIntroTest(unittest.TestCase):
    def setUp(self):
        self.home, self.player, self.kodi, self.gui = Mock(), Mock(), Mock(), Mock()
        self.addon, self.data = Mock(), Mock()
        ep = Mock(EMBY_PLAYING_ID='id')
        with patch.dict(sys.modules, xbmc=self.kodi, xbmcgui=self.gui, xbmcaddon=self.addon,
                        episode_playback=ep, collection=self.data):
            self.mod = runpy.run_path(str(SCRIPT))
        self.state = {'id': '123'}
        self.home.getProperty.side_effect = lambda prop: self.state.get(prop, '')
        self.home.clearProperty.side_effect = lambda prop: self.state.pop(prop, None)
        self.home.setProperty.side_effect = self.state.__setitem__
        self.player.isPlayingVideo.return_value = True
        self.player.getTime.return_value = 5
        self.player.getTotalTime.return_value = 1250
        self.player.getPlayingFile.return_value = 'same'
        self.kodi.getSkinDir.return_value = 'skin.emp.embuary'
        self.conditions = {self.mod['ENABLED'], 'Window.IsActive(fullscreenvideo)',
                           'Window.IsVisible(fullscreenvideo)'}
        self.kodi.getCondVisibility.side_effect = self.conditions.__contains__
        self.gui.getCurrentWindowDialogId.return_value = 9999
        self.addon.Addon.return_value.getSetting.return_value = '0'
        self.ctrl = self.mod['Intro'](self.home, self.player)
        self.worker = Mock()
        self.worker.is_alive.return_value = False
        self.worker.bounds = (4, 12)
        self.worker.failed = False
        self.mod['Intro'].update.__globals__['Markers'] = Mock(return_value=self.worker)
        self.ctrl.tick()

    def test_bounds(self):
        bounds = self.mod['intro_bounds']
        self.assertEqual(bounds(item()), (4, 12))
        self.assertEqual(bounds(item(0)), (0, 12))
        self.assertIsNone(bounds(item(12)))
        self.assertIsNone(bounds(item(-1)))
        self.assertIsNone(bounds(item(15)))
        self.assertIsNone(bounds({'Chapters': []}))
        self.assertIsNone(bounds(dict(item(), Type='Movie')))

    def test_visible_interval(self):
        for t, shown in [(1,False), (4,True), (9.99,True), (10,False), (12,False), (15,False)]:
            self.player.getTime.return_value = t
            self.ctrl.tick()
            self.assertEqual('ScopeIntroItem' in self.state, shown)
        self.player.seekTime.assert_not_called()
        self.gui.Dialog.assert_not_called()

    def test_seek_once(self):
        self.ctrl.tick()
        self.state['ScopeIntroClick'] = '123'
        self.ctrl.tick()
        self.ctrl.tick()
        self.player.seekTime.assert_called_once_with(10)
        self.assertNotIn('ScopeIntroItem', self.state)

    def test_short_intro(self):
        self.worker.bounds = (4, 6)
        self.ctrl.tick()
        self.assertNotIn('ScopeIntroItem', self.state)
        self.player.seekTime.assert_not_called()

    def test_fractional_target(self):
        self.worker.bounds = (4, 12.75)
        self.ctrl.tick()
        self.state['ScopeIntroClick'] = '123'
        self.ctrl.tick()
        self.player.seekTime.assert_called_once_with(10.75)

    def test_back(self):
        self.ctrl.tick()
        self.state['ScopeIntroDismiss'] = '123'
        self.ctrl.tick()
        self.ctrl.tick()
        self.assertNotIn('ScopeIntroItem', self.state)
        self.player.seekTime.assert_not_called()

    def test_late_click(self):
        self.ctrl.tick()
        self.state['ScopeIntroClick'] = '123'
        self.player.getTime.side_effect = [9.99,10.01]
        self.ctrl.tick()
        self.player.seekTime.assert_not_called()

    def test_seek_past(self):
        self.ctrl.tick()
        self.player.getTime.return_value = 250
        self.ctrl.tick()
        self.assertNotIn('ScopeIntroItem', self.state)

    def test_change_file(self):
        self.ctrl.tick()
        self.state['ScopeIntroClick'] = '123'
        self.player.getPlayingFile.return_value = 'other'
        self.ctrl.tick()
        self.player.seekTime.assert_not_called()
        self.assertNotIn('ScopeIntroItem', self.state)

    def test_change_episode(self):
        self.ctrl.tick()
        self.state['ScopeIntroClick'] = '123'
        self.state['id'] = '124'
        self.ctrl.tick()
        self.player.seekTime.assert_not_called()
        self.assertNotIn('ScopeIntroItem', self.state)

    def test_stop(self):
        self.ctrl.tick()
        self.player.isPlayingVideo.return_value = False
        self.ctrl.tick()
        self.assertNotIn('ScopeIntroItem', self.state)

    def test_no_markers(self):
        self.worker.bounds = None
        self.ctrl.tick()
        self.assertNotIn('ScopeIntroItem', self.state)

    def test_osd(self):
        self.gui.getCurrentWindowDialogId.return_value = 12901
        self.ctrl.tick()
        self.assertNotIn('ScopeIntroItem', self.state)
        self.gui.getCurrentWindowDialogId.return_value = 9999
        self.ctrl.tick()
        self.assertIn('ScopeIntroItem', self.state)

    def test_conflict(self):
        self.ctrl.reset()
        self.addon.Addon.return_value.getSetting.return_value = '1'
        self.ctrl.tick()
        self.ctrl.tick()
        self.assertNotIn('ScopeIntroItem', self.state)

    def test_settings(self):
        self.kodi.Player.return_value.isPlaying.return_value = False
        self.gui.Dialog.return_value.select.return_value = 0
        addon = self.addon.Addon.return_value
        addon.getSetting.side_effect = ['1', '0']
        self.mod['settings']()
        addon.setSetting.assert_called_once_with('skip_intros', '0')
        self.kodi.executebuiltin.assert_any_call('Skin.SetBool(ScopeIntroEnabled)', True)

    def test_xml(self):
        xml = ET.parse(XML)
        self.assertEqual(xml.getroot().get('modality'), 'modal')
        button = xml.find('.//control[@type="button"]')
        self.assertEqual(button.get('id'), xml.findtext('defaultcontrol'))
        self.assertEqual(button.findtext('label'), 'Intro überspringen')
        self.assertIn('ScopeIntroClick', button.findtext('onclick'))
        self.assertIn('ScopeIntroDismiss', button.findtext('onback'))
        self.assertIn('ScopeIntroItem', xml.findtext('visible'))
        self.assertIn('plugin.video.embycon-currently_playing_id', xml.findtext('visible'))
