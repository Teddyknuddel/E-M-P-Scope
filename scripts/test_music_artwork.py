import importlib.util
import json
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
    def __init__(self):
        self.calls = []
        self.pages = []

    def get_user_id(self):
        return "user"

    def download_url(self, url, suppress=False):
        self.calls.append(url)
        return json.dumps(self.pages.pop(0))

    def get_artwork(self, item, kind, parent, server, maxwidth):
        return "parent-fanart" if parent else "own-fanart"

    def image_url(self, item_id, kind, index, width, height, tag, server):
        assert tag, "Never request a tagless image"
        return f"{server}/Items/{item_id}/Images/{kind}?MaxWidth={width}&Tag={tag}"


class MusicArtTest(unittest.TestCase):
    def test_existing_patch_migrates_and_is_idempotent(self):
        old = fix.single_insert(UPSTREAM, 'def get_art(\n',
                                MODULE.with_name("embycon_fanart_patch.txt").read_text(encoding="utf-8") + '\n')
        old = fix.single_insert(old, fix.ART_ANCHOR, fix.ART_CODE_V1)
        new = fix.patch_art(old)
        v2 = fix.single_upgrade(old, fix.ART_CODE_V1, fix.ART_CODE_V2)
        self.assertEqual(new, fix.patch_art(v2))
        self.assertEqual(new, fix.patch_art(UPSTREAM))
        self.assertEqual(new, fix.patch_art(new))

    def test_album_direct_and_inherited_covers(self):
        namespace = {}
        exec(compile(fix.patch_art(UPSTREAM), "<test>", "exec"), namespace)
        get_art = namespace["get_art"]
        download = Download()
        base = {"Id": "123", "Type": "MusicAlbum"}
        server = "http://example.test/emby"
        for item, expected in (
            (dict(base, thumb="existing"), "existing"),
            (dict(base, PrimaryImageItemId="track7", PrimaryImageTag="abc"),
             server + "/Items/track7/Images/Primary?MaxWidth=400&Tag=abc"),
            (dict(base, PrimaryImageTag="def"),
             server + "/Items/123/Images/Primary?MaxWidth=400&Tag=def"),
        ):
            art = get_art(item, server, 400, download)
            self.assertEqual(art["thumb"], expected)
            self.assertEqual(art["poster"], expected)
            self.assertEqual(art["album.thumb"], expected)
            self.assertEqual(art["fanart"], "own-fanart")
        self.assertEqual(download.calls, [])
        self.assertEqual(get_art({"Type": "Movie", "thumb": "poster"}, "", 400, download),
                         {"thumb": "poster", "poster": "", "fanart": "parent-fanart"})

    def test_album_track_fallback_and_cache(self):
        namespace = {}
        exec(compile(fix.patch_art(UPSTREAM), "<test>", "exec"), namespace)
        get_art = namespace["get_art"]
        download = Download()
        download.pages = [
            {"Items": [{"Type": "Audio", "Id": "trackA", "AlbumId": "123",
                        "ImageTags": {"Primary": "embedded"}},
                       {"Type": "Audio", "Id": "trackB", "AlbumId": "456",
                        "PrimaryImageItemId": "artist", "PrimaryImageTag": "wrong"}],
             "TotalRecordCount": 3},
            {"Items": [{"Type": "Audio", "Id": "trackC", "AlbumId": "789",
                        "ImageTags": {"Primary": "second-page"}}], "TotalRecordCount": 3},
        ]
        server = "http://example.test/emby"
        for album, expected in (("123", "trackA/Images/Primary?MaxWidth=400&Tag=embedded"),
                                ("789", "trackC/Images/Primary?MaxWidth=400&Tag=second-page"),
                                ("456", ""), ("missing", "")):
            art = get_art({"Id": album, "Type": "MusicAlbum"}, server, 400, download)
            self.assertEqual(art["thumb"], server + "/Items/" + expected if expected else "")
        self.assertEqual(len(download.calls), 2)
        self.assertIn("StartIndex=2", download.calls[1])

    def test_album_missing_image_and_server_failure(self):
        namespace = {}
        exec(compile(fix.patch_art(UPSTREAM), "<test>", "exec"), namespace)
        download = Download()
        download.pages = [{"error": "server unavailable"}]
        art = namespace["get_art"]({"Id": "123", "Type": "MusicAlbum"}, "server", 400, download)
        self.assertEqual(art["thumb"], "")
        self.assertEqual(art["fanart"], "own-fanart")

    def test_cache_upgrade(self):
        for old_version in ("emp-music-art-v2", "emp-music-fanart-v1"):
            old = fix.CACHE_ANCHOR + fix.CACHE_CODE.replace("emp-music-art-v3", old_version)
            new = fix.patch_cache(old)
            self.assertIn("emp-music-art-v3", new)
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
