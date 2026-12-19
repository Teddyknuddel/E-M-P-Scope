import importlib.util
import pathlib
import sys
import types
import unittest
from unittest.mock import patch, MagicMock

SOURCE = pathlib.Path(__file__).resolve().parents[1] / "src/script.embuary.scope.helper/resources/lib/emby_music_tracks.py"

class AlbumArtworkTests(unittest.TestCase):
    def setUp(self):
        modules = {n: MagicMock() for n in ("xbmc", "xbmcaddon", "xbmcgui", "xbmcplugin")}
        self.modules = modules
        with patch.dict(sys.modules, modules):
            spec = importlib.util.spec_from_file_location("album_artwork", SOURCE)
            self.module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.module)
        modules["xbmc"].Monitor.return_value.abortRequested.return_value = False

    def test_inherited_owner(self):
        m = self.module
        url = m.primary_image("http://server", {"Id":"album", "PrimaryImageItemId":"track", "PrimaryImageTag":"tag"})
        self.assertIn("/Items/track/Images/Primary?", url)

    def test_album_list_uses_scoped_fallback_and_preserves_direct_cover(self):
        m = self.module
        albums = [{"Id":"a","Type":"MusicAlbum","Name":"A","ImageTags":{"Primary":"direct"}},
                  {"Id":"b","Type":"MusicAlbum","Name":"B","ImageTags":{}},
                  {"Id":"c","Type":"MusicAlbum","Name":"C","ImageTags":{}}]
        tracks = [{"Id":"wrong","Type":"Audio","AlbumId":"b","PrimaryImageItemId":"unrelated","PrimaryImageTag":"wrong"},
                  {"Id":"track","Type":"Audio","AlbumId":"b","ImageTags":{"Primary":"cover"}},
                  {"Id":"other","Type":"Audio","AlbumId":"else","ImageTags":{"Primary":"other"}}]
        calls = []
        def pages(opener, endpoint, filters, token, monitor):
            calls.append(filters)
            return iter(albums if filters["IncludeItemTypes"] == "MusicAlbum" else tracks)
        rows = []
        def li(**kwargs):
            item = MagicMock()
            rows.append(item)
            return item
        self.modules["xbmcgui"].ListItem.side_effect = li
        with patch.object(m, "fetch_pages", side_effect=pages):
            self.assertTrue(m.list_albums(1, "http://server", "u", "token", "library"))
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["ParentId"], "library")
        art = [row.setArt.call_args.args[0] for row in rows]
        self.assertIn("/Items/a/", art[0]["thumb"])
        self.assertIn("/Items/track/", art[1]["thumb"])
        self.assertEqual(art[1]["album.thumb"], art[1]["icon"])
        self.assertNotIn("thumb", art[2])

    def test_no_extra_query_when_every_album_has_art(self):
        m = self.module
        with patch.object(m, "fetch_pages", return_value=iter([{"Id":"a","Type":"MusicAlbum","ImageTags":{"Primary":"tag"}}])) as f:
            self.assertTrue(m.list_albums(1, "http://server", "u", "token", ""))
        self.assertEqual(f.call_count, 1)

if __name__ == "__main__":
    unittest.main()
