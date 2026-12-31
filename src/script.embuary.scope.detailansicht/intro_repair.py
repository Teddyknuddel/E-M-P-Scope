"""One-time, user-invoked repair for the EmbyCon SkipIntroMonitor loop."""
import ast
import hashlib
import os
from pathlib import Path
import tempfile
import textwrap

TAG = '# E.M.P. Scope: close outstanding SkipIntroDialog'


def corrected(source):
    if TAG in source:
        return source
    tree = ast.parse(source)
    monitors = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'SkipIntroMonitor']
    runs = [n for cls in monitors for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'run']
    if len(runs) != 1:
        raise ValueError('unknown monitor')
    loops = [n for n in runs[0].body if isinstance(n, ast.While)]
    if len(loops) != 1:
        raise ValueError('unknown loop')
    loop = loops[0]
    lines = source.splitlines(keepends=True)
    start, stop = loop.lineno - 1, loop.end_lineno
    body = ''.join(lines[start:stop])
    expiry = 'if play_time > intro_end_sec:'
    close = ('                if skip_intro_dialog is not None:\n'
             '                    skip_intro_dialog.close()\n'
             '                break')
    if (lines[start].rstrip() != '        while not monitor.abortRequested():'
            or '        skip_intro_dialog = None\n' not in lines[runs[0].lineno:start]
            or body.count(expiry) != 1 or body.count(close) != 1
            or 'skip_intro_dialog.show()' not in body
            or 'not skip_intro_dialog.dialog_open' not in body
            or not body.rstrip().endswith('monitor.waitForAbort(1.0)')):
        raise ValueError('unsupported monitor')
    body = body.replace(expiry, 'if play_time >= intro_end_sec:').replace(close, '                break')
    wrapped = ('        ' + TAG + '\n        try:\n' + textwrap.indent(body, '    ').rstrip()
               + '\n        finally:\n'
               '            if skip_intro_dialog is not None and skip_intro_dialog.dialog_open:\n'
               '                skip_intro_dialog.close()\n')
    updated = ''.join(lines[:start]) + wrapped + ''.join(lines[stop:])
    compile(updated, 'skip_intro_dialog.py', 'exec')
    return updated


def install(path, backups):
    original = path.read_bytes()
    source = original.decode('utf-8').replace('\r\n', '\n')
    updated = corrected(source)
    if updated == source:
        return False
    if b'\r\n' in original:
        updated = updated.replace('\n', '\r\n')
    backups.mkdir(parents=True, exist_ok=True)
    backup = backups / ('skip_intro_dialog-' + hashlib.sha256(original).hexdigest()[:16] + '.py.bak')
    if not backup.exists():
        with backup.open('xb') as f:
            f.write(original)
    if backup.read_bytes() != original:
        raise OSError('backup mismatch')
    with tempfile.NamedTemporaryFile(dir=str(path.parent), delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(updated.encode('utf-8'))
        temp.chmod(path.stat().st_mode & 0o777)
        if path.read_bytes() != original:
            raise OSError('EmbyCon changed during repair')
        os.replace(temp, path)
    finally:
        if temp.exists():
            temp.unlink()
    return True


def repair():
    import xbmc
    import xbmcgui
    import xbmcvfs
    title = 'E.M.P. Scope – Skip Intro'
    dialog = xbmcgui.Dialog()
    if xbmc.Player().isPlaying():
        dialog.ok(title, 'Bitte zuerst die Wiedergabe beenden.')
        return
    if not dialog.yesno(title, 'EmbyCon lokal sichern und den Skip-Intro-Dialog beim Beenden '
                        'der Überwachung schließen? Ein EmbyCon-Update kann die Änderung ersetzen.'):
        return
    try:
        root = Path(xbmcvfs.translatePath('special://home/addons'))
        path = root / 'plugin.video.embycon/resources/lib/skip_intro_dialog.py'
        backups = Path(xbmcvfs.translatePath(
            'special://profile/addon_data/script.embuary.scope.detailansicht/intro-backup'))
        if path.resolve() != root.resolve() / 'plugin.video.embycon/resources/lib/skip_intro_dialog.py':
            raise ValueError('unexpected path')
        changed = install(path, backups)
    except (OSError, ValueError, SyntaxError) as error:
        xbmc.log('E.M.P. Scope: Skip Intro repair failed: ' + str(error), xbmc.LOGWARNING)
        dialog.ok(title, 'Keine Änderung. EmbyCon-Version oder Schreibrechte prüfen.')
        return
    dialog.ok(title, ('Korrektur installiert. Bitte Kodi neu starten.' if changed else
                      'Die Korrektur ist bereits installiert.'))
