"""Walk the skin's real window/view declarations, including EmbyCon subfolders."""
from pathlib import Path
import ast
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / 'src'
XML = ROOT / 'skin.emp.embuary/xml'
DETAIL = ROOT / 'script.embuary.scope.detailansicht'
FILES = {p.stem: ET.parse(p).getroot() for p in XML.glob('*.xml')}
EXP = {e.get('name'): e.text for e in FILES['Includes'].findall('expression')}
CHOICES = {}
for control in FILES['Embuary_Includes'].findall("./include[@name='AvailableViews']/definition/control"):
    m = re.fullmatch(r'Container.SetViewMode\((\d+)\)', control.findtext('onclick', ''))
    if m:
        CHOICES[int(m[1])] = control.findtext('visible')


def visible(expr, window, kind='', season=False, collection=False, kiosk=False):
    def expand(m):
        key = m[1]
        if key in ('SeasonEpisodeList', 'ScopeCollectionGrid'):
            return str(int(season if key == 'SeasonEpisodeList' else collection))
        return '(' + re.sub(r'\$EXP\[(\w+)\]', expand, EXP[key]) + ')'

    def condition(m):
        name, arg = m.groups()
        if name == 'Window.IsVisible':
            return str(int(arg.lower() == window.lower()+'.xml' or
                           (arg == 'tvchannels' and window == 'MyPVRChannels') or
                           (arg == 'tvrecordings' and window == 'MyPVRRecordings')))
        if name == 'Container.Content':
            return str(int(arg == kind))
        if name == 'Skin.HasSetting':
            return str(int(kiosk and arg == 'KioskMode'))
        if name == 'String.IsEqual':
            return str(int(arg == 'Container.Content,'+kind))
        return '0'

    s = re.sub(r'\$EXP\[(\w+)\]', expand, expr).replace('Skin.String(EPGar)', 'ratio')
    s = re.sub(r'([A-Za-z.]+)\(([^()]*)\)', condition, s)
    assert re.fullmatch(r'[\s01!+|()\[\]]+', s), s
    s = s.translate(str.maketrans({'[':'(', ']':')', '!':' not ', '+':' and ', '|':' or '}))
    return bool(eval('(' + s + ')', {'__builtins__': {}}))


class ViewMenu(unittest.TestCase):
    def test_windows(self):
        for name, win in FILES.items():
            modes = set(map(int, win.findtext('views', '').split(','))) if win.findtext('views') else set()
            with self.subTest(window=name):
                self.assertEqual(visible(EXP['ScopeViewMenu'], name), len(modes) > 1)
                self.assertFalse(visible(EXP['ScopeViewMenu'], name, kiosk=True))
                if len(modes) < 2:
                    continue
                includes = {i.get('content') or i.text for i in win.iter('include')}
                self.assertTrue({'HeaderBar', 'ViewSelector', 'SidePanel'} <= includes)
                for kind in ('movies','tvshows','seasons','episodes','sets','videos','files','artists','albums','songs','genres','tags','musicvideos','') if name=='MyVideoNav' else ('',):
                    for season, collection in [(False,False)]+([(True,False)] if kind=='episodes' else [])+([(False,True)] if kind=='movies' else []):
                        options = {k for k, exp in CHOICES.items() if visible(exp,name,kind,season,collection)}
                        self.assertTrue(options <= modes, (kind, options-modes))
                        self.assertGreaterEqual(len(options), 2, (name,kind))
                        if season:
                            self.assertTrue({53,55,59,60} <= options)
                        if collection:
                            self.assertTrue({51,53,60,61} <= options)
                        if name == 'MyMusicNav':
                            self.assertEqual(options,{50,52,53})

    def test_entries(self):
        for file in ('Embuary_Sidebar','Embuary_HeaderBar'):
            node = FILES[file].find(".//onclick[.='SetFocus(4100)']/..")
            self.assertIn('$EXP[ScopeViewMenu]',node.findtext('visible'))
            self.assertEqual(node.findtext('label'),'$LOCALIZE[31800]')

    def test_defaults(self):
        source = (DETAIL/'collection_view.py').read_text(encoding='utf8')
        tree = ast.parse(source)
        tree.body = [f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name=='default_view']
        ctx = dict(COLLECTION_VIEW='61', COLLECTION_MARKER='empscope_collection=1',
                   is_collection_folder=lambda p: True, is_season_episode_folder=lambda p:p=='season',
                   BIG_LIST_VIEW=59, POSTER_VIEW=60, POSTER_VIEW_AVAILABLE=6099,
                   xbmc=type('Kodi',(),dict(getCondVisibility=lambda c:True)))
        exec(compile(tree,'defaults','exec'),ctx)
        for path, mode in [('season',59),('movies',60),('series',60),('sets',60),('x?empscope_collection=1',61)]:
            self.assertEqual(ctx['default_view'](path),mode)
        self.assertIn('if saved is False',source)
        self.assertNotIn('Container.SetViewMode', (DETAIL/'collection.py').read_text(encoding='utf8'))


if __name__ == '__main__':
    unittest.main()
