import re
import runpy
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / 'src'
XML = ROOT / 'skin.emp.embuary/xml'


class SeasonArtTest(unittest.TestCase):
    def setUp(self):
        self.items = {
            '1': dict(Id='1', Type='Series', BackdropImageTags=['series']),
            '2': dict(Id='2', Type='Season', SeriesId='1', BackdropImageTags=['season']),
            '3': dict(Id='3', Type='Episode', SeriesId='1', SeasonId='2', BackdropImageTags=['still']),
        }
        self.data = Mock()
        self.data.fetch_item.side_effect = lambda *args: self.items.get(args[3], {})
        self.session = ('http://example.test', 'user', 'private')
        self.data.emby_session.return_value = self.session
        self.kodi = Mock()
        with patch.dict(sys.modules, xbmc=self.kodi, collection=self.data):
            self.mod = runpy.run_path(str(ROOT / 'script.embuary.scope.detailansicht/season_art.py'))
        self.mod['resolve'].__globals__['build_opener'] = Mock()

    def art(self, key):
        return self.mod['resolve'](self.session, key, {})

    def test_season(self):
        self.assertIn('/2/Images/Backdrop/0?Tag=season', self.art('2'))

    def test_episode(self):
        self.assertIn('/2/Images/Backdrop/0?Tag=season', self.art('3'))

    def test_series(self):
        del self.items['2']['BackdropImageTags']
        self.assertIn('/1/Images/Backdrop/0?Tag=series', self.art('3'))

    def test_missing(self):
        del self.items['2'], self.items['1']
        self.assertEqual(self.art('3'), '')

    def test_inherited(self):
        self.items['2'].update(BackdropImageTags=[], ParentBackdropItemId='1', ParentBackdropImageTags=['abc'])
        self.assertIn('/1/Images/Backdrop/0?Tag=abc', self.art('2'))

    def test_switch(self):
        home, props = Mock(), {}
        home.setProperty.side_effect = props.__setitem__
        home.clearProperty.side_effect = lambda k: props.pop(k, None)
        home.getProperty.return_value = 'user'
        labels = {'ListItem.Property(id)': '2', 'Container.FolderPath': 'plugin://plugin.video.embycon/'}
        self.kodi.getInfoLabel.side_effect = lambda k: labels.get(k, '')
        art = self.mod['SeasonArt'](home)
        for key in ('2', '4'):
            labels['ListItem.Property(id)'] = key
            art.tick(True)
            if art.worker:
                art.worker.join(2)
            art.tick(True)
            if key == '2':
                self.assertEqual(props['ScopeArtId'], key)
                self.assertNotIn('private', props['ScopeArtUrl'])
        self.assertEqual(props, {})

    def test_counters(self):
        tree = ET.parse(XML / 'Embuary_Overlays.xml')
        sources = tree.findall(".//include[@content='ScopeEpisodeCount']/param[@name='count']")
        self.assertEqual(len({x.get('value') for x in sources}), 3)
        groups = tree.findall("include[@name='ScopeEpisodeCount']/definition/control")
        self.assertEqual(len(groups), 3)
        for group in groups:
            size = int(group.findtext('width'))
            self.assertEqual(size, int(group.findtext('height')))
            self.assertEqual(int(group.findtext('left')) + size, 44)
            label = group.find("control[@type='label']")
            self.assertEqual(label.findtext('font'), 'ScopeCountFont')
            self.assertEqual(label.findtext('align'), 'center')
            self.assertEqual(label.findtext('aligny'), 'center')
            self.assertEqual(label.findtext('width'), '100%')
        for n, expected in [(0, []), (1, [57]), (99, [57]), (100, [72]), (121, [72]),
                            (999, [72]), (1000, [90]), (9999, [90])]:
            sizes = []
            for group in groups:
                rules = group.findtext('visible').split(' + ')
                def applies(rule):
                    op, bound = re.fullmatch(r'Integer[.]Is(Greater|Less)[(][$]PARAM\[count\],([0-9]+)[)]', rule).groups()
                    return n > int(bound) if op == 'Greater' else n < int(bound)
                if all(map(applies, rules)):
                    sizes.append(int(group.findtext('width')))
            self.assertEqual(sizes, expected)
        for fonts in ET.parse(XML / 'Font.xml').iter('fontset'):
            self.assertIn('ScopeCountFont', [f.findtext('name') for f in fonts.findall('font')])

    def test_background(self):
        ET.parse(XML / 'Includes.xml')
        root = ET.parse(XML / 'Embuary_Variables.xml')
        rules = root.find("variable[@name='BackgroundSource']")
        order = [x.text for x in rules if 'ScopeSeasonBrowser' in x.get('condition', '')]
        self.assertLess(order.index('$INFO[ListItem.Art(season.fanart)]'), order.index('$INFO[ListItem.Art(tvshow.fanart)]'))
        self.assertIsNone(order[-1])
