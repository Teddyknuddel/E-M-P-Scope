import importlib.util
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from build_empscope_actions import ARROW_ID, ARROW_VERSION, ARROW_ZIP, add_arrow_package

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src/script.embuary.scope.helper/resources/lib/embycon_fanart_fix.py"
spec = importlib.util.spec_from_file_location("music_fix", MODULE)
fix = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fix)

UPSTREAM = '''def get_art(
    item, server, maxwidth, download_utils
):
    art = {"thumb": item.get("thumb", ""), "poster": "", "fanart": ""}
    item_type = item["Type"]
    def set_artwork(keys, kind, parent=False):
        for key in keys:
            art[key] = download_utils.get_artwork(item, kind, parent=parent, server=server, maxwidth=maxwidth)
    if not art["fanart"]:
        art["fanart"] = download_utils.get_artwork(
            item, "Backdrop", parent=True, server=server, maxwidth=maxwidth
        )
    return art
'''


class Download:
    def get_artwork(self, item, kind, parent, server, maxwidth):
        return "parent-fanart" if parent else "own-fanart"

    def image_url(self, item_id, kind, index, width, height, tag, server):
        return f"{server}/Items/{item_id}/Images/{kind}?MaxWidth={width}"


class MusicArtTest(unittest.TestCase):
    def test_existing_patch_migrates_and_is_idempotent(self):
        old = fix.single_insert(UPSTREAM, 'def get_art(\n',
                                MODULE.with_name("embycon_fanart_patch.txt").read_text(encoding="utf-8") + '\n')
        old = fix.single_insert(old, fix.ART_ANCHOR, fix.ART_CODE_V1)
        new = fix.patch_art(old)
        self.assertEqual(new, fix.patch_art(UPSTREAM))
        self.assertEqual(new, fix.patch_art(new))

    def test_album_without_tag_and_existing_cover(self):
        namespace = {}
        exec(compile(fix.patch_art(UPSTREAM), "<test>", "exec"), namespace)
        get_art = namespace["get_art"]
        download = Download()
        for thumb in ("", "existing"):
            item = {"Id": "123", "Type": "MusicAlbum", "thumb": thumb}
            art = get_art(item, "http://example.test/emby", 400, download)
            expected = thumb or "http://example.test/emby/Items/123/Images/Primary?MaxWidth=400"
            self.assertEqual(art["thumb"], expected)
            self.assertEqual(art["poster"], expected)
            self.assertEqual(art["album.thumb"], expected)
            self.assertEqual(art["fanart"], "own-fanart")
        self.assertEqual(get_art({"Type": "Movie", "thumb": "poster"}, "", 400, download),
                         {"thumb": "poster", "poster": "", "fanart": "parent-fanart"})

    def test_cache_upgrade(self):
        old = fix.CACHE_ANCHOR + fix.CACHE_CODE.replace("emp-music-art-v2", "emp-music-fanart-v1")
        new = fix.patch_cache(old)
        self.assertIn("emp-music-art-v2", new)
        self.assertEqual(new, fix.patch_cache(new))

    def test_skin_xml(self):
        skin = ROOT / "src/skin.emp.embuary"
        manifest = ET.parse(skin / "addon.xml").getroot()
        self.assertEqual(manifest.find("./requires/import[@addon='script.module.arrow']").get("version"), ARROW_VERSION)
        square = ET.parse(skin / "xml/Embuary_Variables.xml").find("./variable[@name='IconSquare']")
        self.assertIn("$INFO[ListItem.Art(album.thumb)]", [v.text for v in square])
        self.assertIn("$INFO[ListItem.Art(poster)]", [v.text for v in square])

    def test_arrow_package_and_dependencies(self):
        catalog = ET.fromstring('<addons><addon id="script.module.dateutil" version="2.8.2"/><addon id="script.module.typing_extensions" version="4.7.1"/><addon id="script.module.arrow" version="1.2.4"/></addons>')
        with tempfile.TemporaryDirectory() as folder:
            add_arrow_package(ROOT / "src", catalog, Path(folder))
            self.assertEqual(len(catalog.findall(f"./addon[@id='{ARROW_ID}']")), 1)
            self.assertEqual(catalog.find(f"./addon[@id='{ARROW_ID}']").get("version"), ARROW_VERSION)
            self.assertEqual((Path(folder) / ARROW_ID / ARROW_ZIP).read_bytes(), (ROOT / "src" / ARROW_ZIP).read_bytes())


if __name__ == "__main__":
    unittest.main()
