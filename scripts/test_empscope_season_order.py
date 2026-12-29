"""Exercise the season-order commands without starting Kodi."""
import ast
from pathlib import Path
import unittest
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

SOURCE = Path(__file__).resolve().parents[1] / 'src/script.embuary.scope.detailansicht/collection_view.py'
SEASON = 'plugin://plugin.video.embycon/?mode=GET_CONTENT&media_type=Season&url=shows'


class SeasonOrder(unittest.TestCase):
    def setUp(self):
        tree = ast.parse(SOURCE.read_text(encoding="utf-8"))
        tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                     and n.name in ('sort_season', 'is_season_episode_folder')]
        self.api = Mock()
        self.gui = Mock()
        self.gui.getCurrentWindowDialogId.return_value = 9999
        self.api.getInfoLabel.return_value = SEASON
        self.flags = {'Container.Content(episodes)', 'Window.IsActive(videos)'}
        self.api.getCondVisibility.side_effect = self.flags.__contains__
        self.api.executebuiltin.side_effect = self.command
        self.rows = [(4, 10), (4, 4), (4, 2), (4, 5)]
        ns = dict(xbmc=self.api, xbmcgui=self.gui, NO_MODAL_DIALOG=9999,
                  parse_qs=parse_qs, urlsplit=urlsplit)
        exec(compile(tree, str(SOURCE), 'exec'), ns)
        self.sort = ns['sort_season']

    def command(self, name, wait):
        self.assertTrue(wait)
        if name == 'Container.SetSortMethod(23)':
            self.flags.add('Container.SortMethod(23)')
        elif name == 'Container.SetSortDirection':
            self.flags.remove('Container.SortDirection(descending)')
        else:
            self.fail(name)
        self.rows.sort(reverse='Container.SortDirection(descending)' in self.flags)

    def test_title_order(self):
        self.sort(SEASON)
        self.assertEqual(self.rows, [(4, 2), (4, 4), (4, 5), (4, 10)])
        self.sort(SEASON)
        self.assertEqual(self.api.executebuiltin.call_count, 1)

    def test_descending_flat_series(self):
        path = SEASON.replace('Season', 'Series')
        self.api.getInfoLabel.return_value = path
        self.rows.append((3, 12))
        self.flags.add('Container.SortDirection(descending)')
        self.sort(path)
        self.assertEqual(self.rows, [(3, 12), (4, 2), (4, 4), (4, 5), (4, 10)])

    def test_unrelated_views(self):
        for path in (SEASON.replace('Season','Episodes'), SEASON.replace('Season','Movies'),
                     SEASON.replace('embycon','other'), 'videodb://tvshows/titles/1/2/'):
            self.api.getInfoLabel.return_value = path
            self.sort(path)
        self.api.getInfoLabel.return_value = SEASON
        self.flags.remove('Window.IsActive(videos)')
        self.sort(SEASON)
        self.flags.add('Window.IsActive(videos)')
        self.flags.remove('Container.Content(episodes)')
        self.sort(SEASON)
        self.api.executebuiltin.assert_not_called()

    def test_navigation_during_sort(self):
        self.flags.add('Container.SortDirection(descending)')
        self.api.getInfoLabel.side_effect = [SEASON, 'other']
        self.sort(SEASON)
        self.api.executebuiltin.assert_called_once_with('Container.SetSortMethod(23)', True)
