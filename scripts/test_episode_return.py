"""Check the real return path with an Emby catalogue and Kodi callbacks simulated."""
from pathlib import Path
from urllib.request import HTTPRedirectHandler
import runpy
import sys
import unittest
from unittest.mock import Mock, patch

SOURCE = Path(__file__).resolve().parents[1] / 'src/script.embuary.scope.detailansicht/episode_playback.py'


def episode(season, number, **extra):
    return dict(Id=f'{season}_{number}', SeriesId='series', ParentIndexNumber=season,
                IndexNumber=number, Type='Episode', **extra)


class ReturnTests(unittest.TestCase):
    def setUp(self):
        kodi, gui, data = Mock(), Mock(), Mock()
        class Player:
            def isPlaying(self):
                return kodi.playing
        kodi.Player, kodi.Monitor = Player, object
        kodi.playing = False
        kodi.getSkinDir.return_value = 'skin.emp.embuary'
        gui.getCurrentWindowId.return_value = 10025
        gui.getCurrentWindowDialogId.return_value = 9999
        gui.Window.return_value.getProperty.return_value = ''
        data.emby_session.return_value = ('server', 'user', 'token')
        data.NoRedirect = HTTPRedirectHandler
        data.fetch_item.return_value = episode(1, 9)
        data.read_items.return_value = [episode(2, 1), episode(1, 10), episode(1, 9)]
        with patch.dict(sys.modules, xbmc=kodi, xbmcgui=gui, collection=data):
            self.show = runpy.run_path(str(SOURCE))['return_to_episode']
        self.kodi, self.gui, self.data = kodi, gui, data

    def check_target(self, expected, ended=True):
        self.show('1_9', ended, 10025)
        self.data.open_episode_info.assert_called_once()
        self.assertEqual(self.data.open_episode_info.call_args.args[0], expected)

    def test_end_without_preview(self):
        self.check_target('1_10')

    def test_stopped_with_resume(self):
        self.data.fetch_item.return_value['UserData'] = dict(Played=True, PlaybackPositionTicks=300000000)
        self.check_target('1_9', False)

    def test_stopped_near_start(self):
        self.data.fetch_item.return_value['UserData'] = dict(Played=False, PlaybackPositionTicks=0)
        self.check_target('1_9', False)

    def test_marked_watched_by_emby(self):
        self.data.fetch_item.return_value['UserData'] = dict(Played=True, PlaybackPositionTicks=0)
        self.check_target('1_10', False)

    def test_cross_season(self):
        self.data.read_items.return_value = [episode(1, 10, IsMissing=True), episode(2, 1)]
        self.check_target('2_1')

    def test_final_episode(self):
        self.data.read_items.return_value = [episode(1, 9), episode(0, 1)]
        self.check_target('1_9')

    def test_start_pending(self):
        self.gui.Window.return_value.getProperty.return_value = '1_10'
        self.show('1_9', True, 10025)
        self.data.open_episode_info.assert_not_called()

    def test_playback_during_lookup(self):
        def start(*args, **kwargs):
            self.kodi.playing = True
            return [episode(1, 10)]
        self.data.read_items.side_effect = start
        self.show('1_9', True, 10025)
        self.data.open_episode_info.assert_not_called()

    def test_catalogue_unavailable(self):
        self.data.read_items.side_effect = OSError()
        self.check_target('1_9')

    def test_both_neighbors_one_lookup(self):
        self.data.read_items.return_value = [episode(1, 10), episode(1, 7), episode(0, 3),
                                             episode(1, 8, IsMissing=True), episode(1, 9)]
        neighbors = self.show.__globals__['episode_neighbors']
        self.assertEqual(neighbors('1_9'), ('1_7', '1_10'))
        self.data.read_items.assert_called_once()

    def test_previous_season_and_boundaries(self):
        neighbors = self.show.__globals__['episode_neighbors']
        self.assertEqual(neighbors('2_1', episode=episode(2, 1)), ('1_10', None))
        self.assertEqual(neighbors('1_9'), (None, '1_10'))

    def test_detail_controls(self):
        from xml.etree import ElementTree as ET
        xml = SOURCE.parents[1] / 'skin.emp.embuary/xml'
        info = ET.parse(xml / 'Embuary_InfoDialog.xml')
        dialog = ET.parse(xml / 'DialogVideoInfo.xml')
        for label, direction in [('Vorherige Folge', 'Previous'), ('Nächste Folge', 'Next')]:
            key = 'ScopeDetail' + direction + 'Episode'
            button = info.find(f".//item[label='{label}']")
            self.assertIn(key + 'For', button.findtext('visible'))
            self.assertIn('related-select,episodes,', button.findtext('onclick'))
            self.assertIn(key + ')', button.findtext('onclick'))
            for event in ('onload', 'onunload'):
                for suffix in ('', 'For'):
                    self.assertIn(f'ClearProperty({key}{suffix},movieinformation)',
                                  [x.text for x in dialog.findall(event)])
