# coding: utf-8
"""Small, reversible source-level patch; never replace the whole EmbyCon addon."""
import hashlib
import os
import pathlib

MARKER = '# EMP_SCOPE_MUSIC_FANART_V1'
CACHE_MARKER = '# EMP_SCOPE_MUSIC_FANART_CACHE_V1'
ART_ANCHOR = '    if not art["fanart"]:\n        art["fanart"] = download_utils.get_artwork('
ART_CODE = '''    # EMP_SCOPE_MUSIC_FANART_V1: only music, preserve all other artwork code.
    if item_type in ("MusicArtist", "MusicAlbum", "Audio"):
        set_artwork(["fanart"], "Backdrop", parent=False)
        if not art["fanart"] and item_type in ("MusicAlbum", "Audio"):
            art["fanart"] = _emp_music_artist_fanart(item, server, maxwidth, download_utils)
        return art

'''
CACHE_ANCHOR = '        line = user_id + "|" + str(server) + "|" + url\n'
CACHE_CODE = '''        # EMP_SCOPE_MUSIC_FANART_CACHE_V1: discard stale artwork references only for music lists.
        if any(part in url.lower() for part in ("/artists", "musicartist", "musicalbum", "artistids", "albumartistids", "includeitemtypes=audio", "media_type=audio")):
            line += "|emp-music-fanart-v1"
'''


def single_insert(text, anchor, code):
    if text.count(anchor) != 1:
        raise ValueError('EmbyCon structure changed; no modification made')
    return text.replace(anchor, code + anchor, 1)


def patch_art(text):
    if MARKER in text:
        if text.count(MARKER) != 2 or '_emp_music_artist_fanart(item, server, maxwidth, download_utils)' not in text:
            raise ValueError('Incomplete existing fanart patch')
        return text
    snippet = pathlib.Path(__file__).with_name('embycon_fanart_patch.txt').read_text(encoding='utf-8')
    text = single_insert(text, 'def get_art(\n', snippet + '\n')
    return single_insert(text, ART_ANCHOR, ART_CODE)


def patch_cache(text):
    if CACHE_MARKER in text:
        return text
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
            xbmc.log('E.M.P. Scope: EmbyCon music fanart fix applied; restart Kodi', xbmc.LOGINFO)
            message = ('Musik-Fanart korrigiert. Bitte Kodi neu starten.'
                       if xbmc.getLanguage(xbmc.ISO_639_1).lower() == 'de'
                       else 'Music fanart fixed. Please restart Kodi.')
            xbmcgui.Dialog().notification('EmbyCon', message, xbmcgui.NOTIFICATION_INFO, 10000)
    except Exception as exc:
        xbmc.log('E.M.P. Scope: EmbyCon fanart fix: ' + type(exc).__name__, xbmc.LOGWARNING)
