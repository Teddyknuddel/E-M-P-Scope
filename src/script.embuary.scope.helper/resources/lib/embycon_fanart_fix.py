# coding: utf-8
"""Small, reversible source-level patch; never replace the whole EmbyCon addon."""
import hashlib
import os
import pathlib

MARKER = '# EMP_SCOPE_MUSIC_FANART_V1'
CACHE_MARKER = '# EMP_SCOPE_MUSIC_FANART_CACHE_V1'
ALBUM_MARKER = '# EMP_SCOPE_ALBUM_COVER_V3'
ALBUM_MARKER_V2 = '# EMP_SCOPE_ALBUM_COVER_V2'
ART_ANCHOR = '    if not art["fanart"]:\n        art["fanart"] = download_utils.get_artwork('
ART_CODE_V1 = '''    # EMP_SCOPE_MUSIC_FANART_V1: only music, preserve all other artwork code.
    if item_type in ("MusicArtist", "MusicAlbum", "Audio"):
        set_artwork(["fanart"], "Backdrop", parent=False)
        if not art["fanart"] and item_type in ("MusicAlbum", "Audio"):
            art["fanart"] = _emp_music_artist_fanart(item, server, maxwidth, download_utils)
        return art

'''
ALBUM_CODE_V2 = '''        # EMP_SCOPE_ALBUM_COVER_V2: Emby may expose generated primary art without a tag.
        if item_type == "MusicAlbum":
            cover = art["thumb"] or art["poster"]
            if not cover and item.get("Id"):
                cover = download_utils.image_url(
                    str(item["Id"]), "Primary", 0, maxwidth, 0, "", server
                )
            if cover:
                art["thumb"] = art["poster"] = art["album.thumb"] = cover
'''
ART_CODE_V2 = ART_CODE_V1.replace('        set_artwork(["fanart"]', ALBUM_CODE_V2 + '        set_artwork(["fanart"]', 1)
ALBUM_CODE = '''        # EMP_SCOPE_ALBUM_COVER_V3: resolve the actual tagged Emby image source.
        if item_type == "MusicAlbum":
            cover = art["thumb"] or art["poster"]
            if not cover:
                cover = _emp_album_cover(item, server, maxwidth, download_utils)
            if cover:
                art["thumb"] = art["poster"] = art["album.thumb"] = cover
'''
ART_CODE = ART_CODE_V1.replace('        set_artwork(["fanart"]', ALBUM_CODE + '        set_artwork(["fanart"]', 1)
ALBUM_HELPER = '''# EMP_SCOPE_ALBUM_SOURCE_V3
_emp_album_track_cache = {}


def _emp_album_cover(item, server, maxwidth, download_utils):
    """Use server-declared primary art, then genuine artwork from a track of this album."""
    try:
        album_id = item.get("Id")
        if not album_id:
            return ""
        tag = item.get("PrimaryImageTag")
        if tag:
            source_id = item.get("PrimaryImageItemId") or album_id
            return download_utils.image_url(str(source_id), "Primary", 0, maxwidth, 0, tag, server)
        identity = (server, download_utils.get_user_id())
        now = time.monotonic()
        cached = _emp_album_track_cache.get(identity)
        if cached is None or now >= cached[0]:
            tracks = {}
            start = 0
            try:
                while True:
                    payload = json.loads(download_utils.download_url(
                        "{server}/emby/Users/{userid}/Items?Recursive=true"
                        "&IncludeItemTypes=Audio&EnableImageTypes=Primary&ImageTypeLimit=1"
                        "&EnableTotalRecordCount=true&SortBy=SortName&Limit=1000&StartIndex="
                        + str(start) + "&format=json", suppress=True))
                    if not isinstance(payload, dict) or not isinstance(payload.get("Items"), list):
                        raise ValueError("Invalid audio response")
                    batch = payload["Items"]
                    for track in batch:
                        if track.get("Type") != "Audio" or not track.get("AlbumId"):
                            continue
                        tid = track.get("Id")
                        tags = track.get("ImageTags") or {}
                        tag = tags.get("Primary")
                        if not tag:
                            tag = track.get("PrimaryImageTag")
                            tid = track.get("PrimaryImageItemId") or tid
                        if not tid or not tag:
                            continue
                        aid = str(track["AlbumId"])
                        # Prefer a real track source, not a generic artist or other album.
                        # An inherited source is accepted only when it is this track or album.
                        if str(tid) not in (str(track.get("Id")), aid):
                            continue
                        tracks.setdefault(aid, (str(tid), tag))
                    start += len(batch)
                    if not batch or start >= int(payload.get("TotalRecordCount", start)):
                        break
                    if start >= 100000:
                        break
                cached = (now + 300, tracks)
            except Exception:
                cached = (now + 30, cached[1] if cached else tracks)
            _emp_album_track_cache[identity] = cached
        source = cached[1].get(str(album_id))
        if source:
            return download_utils.image_url(source[0], "Primary", 0, maxwidth, 0, source[1], server)
    except Exception:
        # Optional artwork must never block music browsing.
        pass
    return ""


'''
CACHE_ANCHOR = '        line = user_id + "|" + str(server) + "|" + url\n'
CACHE_CODE = '''        # EMP_SCOPE_MUSIC_FANART_CACHE_V1: discard stale artwork references only for music lists.
        if any(part in url.lower() for part in ("/artists", "musicartist", "musicalbum", "artistids", "albumartistids", "includeitemtypes=audio", "media_type=audio")):
            line += "|emp-music-art-v3"
'''


def single_insert(text, anchor, code):
    if text.count(anchor) != 1:
        raise ValueError('EmbyCon structure changed; no modification made')
    return text.replace(anchor, code + anchor, 1)


def single_upgrade(text, old, new):
    if text.count(old) != 1:
        raise ValueError('EmbyCon patch structure changed; no modification made')
    return text.replace(old, new, 1)


def patch_art(text):
    if MARKER in text:
        if text.count(MARKER) != 2 or '_emp_music_artist_fanart(item, server, maxwidth, download_utils)' not in text:
            raise ValueError('Incomplete existing fanart patch')
        if ALBUM_MARKER in text:
            if '# EMP_SCOPE_ALBUM_SOURCE_V3' not in text:
                raise ValueError('Incomplete existing album patch')
            return text
        old = ART_CODE_V2 if ALBUM_MARKER_V2 in text else ART_CODE_V1
        text = single_upgrade(text, old, ART_CODE)
        return single_insert(text, 'def get_art(\n', ALBUM_HELPER)
    snippet = pathlib.Path(__file__).with_name('embycon_fanart_patch.txt').read_text(encoding='utf-8')
    text = single_insert(text, 'def get_art(\n', snippet + '\n' + ALBUM_HELPER)
    return single_insert(text, ART_ANCHOR, ART_CODE)


def patch_cache(text):
    if CACHE_MARKER in text:
        if '|emp-music-art-v3' in text:
            return text
        old = '|emp-music-art-v2' if '|emp-music-art-v2' in text else '|emp-music-fanart-v1'
        return single_upgrade(text, old, '|emp-music-art-v3')
    if text.count(CACHE_ANCHOR) != 1:
        # This optimization is optional on future EmbyCon versions.
        return text
    return text.replace(CACHE_ANCHOR, CACHE_ANCHOR + CACHE_CODE, 1)


def apply(root, backups):
    root = pathlib.Path(root) / 'resources' / 'lib'
    backups = pathlib.Path(backups)
    planned = []
    for name, transform in (('utils.py', patch_art), ('datamanager.py', patch_cache)):
        target = root / name
        original = target.read_bytes()
        text = original.decode('utf-8-sig').replace('\r\n', '\n')
        updated = transform(text)
        if updated == text:
            continue
        compile(updated, str(target), 'exec')
        if b'\r\n' in original:
            updated = updated.replace('\n', '\r\n')
        planned.append((target, original, updated.encode('utf-8')))
    if not planned:
        return False
    backups.mkdir(parents=True, exist_ok=True)
    for target, original, new in planned:
        digest = hashlib.sha256(original).hexdigest()[:16]
        backup = backups / (target.name + '.' + digest + '.bak')
        if not backup.exists():
            backup.write_bytes(original)
        if backup.read_bytes() != original:
            raise OSError('Backup verification failed')
    installed = []
    try:
        for target, original, new in planned:
            if target.read_bytes() != original:
                raise OSError('EmbyCon is being updated, please retry')
            temp = target.with_name(target.name + '.empfanart.tmp')
            temp.write_bytes(new)
            os.chmod(temp, target.stat().st_mode)
            os.replace(str(temp), str(target))
            installed.append((target, original))
    except Exception:
        for target, original in reversed(installed):
            temp = target.with_name(target.name + '.empfanart.rollback')
            temp.write_bytes(original)
            os.chmod(temp, target.stat().st_mode)
            os.replace(str(temp), str(target))
        raise
    return True


def check_fanart_fix(emby):
    """Run within the established E.M.P. Scope music repair service."""
    import xbmc
    import xbmcaddon
    import xbmcgui
    import xbmcvfs
    try:
        helper = xbmcaddon.Addon('script.embuary.scope.helper')
        root = xbmcvfs.translatePath(emby.getAddonInfo('path'))
        profile = pathlib.Path(xbmcvfs.translatePath(helper.getAddonInfo('profile')))
        if apply(root, profile / 'embycon-fanart-backup'):
            xbmc.log('E.M.P. Scope: EmbyCon music artwork fix applied; restart Kodi', xbmc.LOGINFO)
            message = ('Musikbilder korrigiert. Bitte Kodi neu starten.'
                       if xbmc.getLanguage(xbmc.ISO_639_1).lower() == 'de'
                       else 'Music artwork fixed. Please restart Kodi.')
            xbmcgui.Dialog().notification('EmbyCon', message, xbmcgui.NOTIFICATION_INFO, 10000)
    except Exception as exc:
        xbmc.log('E.M.P. Scope: EmbyCon fanart fix: ' + type(exc).__name__, xbmc.LOGWARNING)
