"""Opt-in repair for the EmbyCon SkipIntroMonitor loop."""
import ast
import hashlib
import os
from pathlib import Path
from time import monotonic
import tempfile
import textwrap

OLD_TAG = '# E.M.P. Scope: close outstanding SkipIntroDialog'
HIDE_TAG = '# E.M.P. Scope: hide SkipIntroDialog before closing'
AFTER_TAG = '# E.M.P. Scope: refresh overlay after SkipIntroDialog'
TAG = '# E.M.P. Scope: notification behind SkipIntroDialog'


def corrected(source, *, legacy=False):
    if TAG in source:
        return source
    if OLD_TAG in source or HIDE_TAG in source or AFTER_TAG in source:
        raise ValueError('original required for upgrade')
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
    cleanup = '''                try:
                    skip_intro_dialog.getControl(1).setVisible(False)
                    monitor.waitForAbort(0.15)
                except (RuntimeError, TypeError, AttributeError):
                    pass
                finally:
                    if skip_intro_dialog.dialog_open:
                        skip_intro_dialog.close()
'''
    if legacy is True or not legacy:
        cleanup = '                skip_intro_dialog.close()\n'
    tag = OLD_TAG if legacy is True else HIDE_TAG if legacy == 'hide' else TAG
    if not legacy:
        # Keep the button opaque until the window closes. Both controls then
        # disappear together, including on early dismissal or a late toast.
        trigger = """            if (skip_intro_dialog is not None and skip_intro_dialog.dialog_open
                    and not refresh_sent and 0 < intro_end_sec - play_time <= 2):
                refresh_sent = True
                try:
                    if xbmc.getSkinDir() == 'skin.emp.embuary':
                        xbmcgui.Dialog().notification('E.M.P. Scope', 'EMP.Scope.IntroRefresh.2',
                                                      time=3000, sound=False)
                except (RuntimeError, AttributeError, TypeError):
                    pass
"""
        anchor = '            if play_time >= intro_end_sec:'
        if body.count(anchor) != 1:
            raise ValueError('unsupported expiry')
        body = '        refresh_sent = False\n' + body.replace(anchor, trigger + anchor)
    elif legacy == 'after':
        tag = AFTER_TAG
        cleanup += """            if skip_intro_dialog is not None and not skip_intro_dialog.confirm:
                try:
                    if (xbmc.getSkinDir() == 'skin.emp.embuary' and player.isPlayingVideo()
                            and player.getPlayingFile() == self.original_play_path
                            and not monitor.waitForAbort(0.20)):
                        xbmcgui.Dialog().notification('E.M.P. Scope', 'EMP.Scope.IntroRefresh.1',
                                                      time=3000, sound=False)
                except (RuntimeError, AttributeError, TypeError):
                    pass
"""
    wrapped = ('        ' + tag + '\n        try:\n' + textwrap.indent(body, '    ').rstrip()
               + '\n        finally:\n'
               '            if skip_intro_dialog is not None and skip_intro_dialog.dialog_open:\n'
               + cleanup)
    updated = ''.join(lines[:start]) + wrapped + ''.join(lines[stop:])
    compile(updated, 'skip_intro_dialog.py', 'exec')
    return updated


def install(path, backups, expected=None):
    original = path.read_bytes()
    if expected is not None and original != expected:
        raise OSError('EmbyCon changed during verification')
    source = original.decode('utf-8').replace('\r\n', '\n')
    if OLD_TAG in source or HIDE_TAG in source or AFTER_TAG in source:
        source = matching_original(original, backups).decode('utf-8').replace('\r\n', '\n')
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


TITLE = 'E.M.P. Scope – Skip Intro'
FLAG = 'auto-repair.sha256'


def locations():
    import xbmcvfs
    root = Path(xbmcvfs.translatePath('special://home/addons'))
    relative = 'plugin.video.embycon/resources/lib/skip_intro_dialog.py'
    path = root / relative
    if path.resolve() != root.resolve() / relative:
        raise ValueError('unexpected path')
    backups = Path(xbmcvfs.translatePath(
        'special://profile/addon_data/script.embuary.scope.detailansicht/intro-backup'))
    return path, backups


def digest(data):
    return hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()


def matching_original(data, backups, approved=None):
    """Only migrate an exact copy of our previous output from a verified backup."""
    legacy = "hide" if HIDE_TAG.encode() in data else OLD_TAG.encode() in data
    if AFTER_TAG.encode() in data:
        legacy = 'after'
    if not legacy and TAG.encode() not in data:
        return data
    for copy in backups.glob('skip_intro_dialog-*.py.bak'):
        candidate = copy.read_bytes()
        if approved is not None and digest(candidate) != approved:
            continue
        try:
            source = candidate.decode('utf-8').replace('\r\n', '\n')
            if TAG in source or OLD_TAG in source or HIDE_TAG in source or AFTER_TAG in source:
                continue
            if digest(corrected(source, legacy=legacy).encode()) == digest(data):
                return candidate
        except (ValueError, SyntaxError):
            continue
    raise ValueError('no matching original')


def enable(path, backups):
    data = path.read_bytes()
    original = matching_original(data, backups)
    changed = install(path, backups, expected=data)
    (backups / FLAG).write_text(digest(original), encoding='ascii')
    return changed


def repair():
    import xbmc
    import xbmcgui
    dialog = xbmcgui.Dialog()
    if xbmc.Player().isPlaying():
        dialog.ok(TITLE, 'Bitte zuerst die Wiedergabe beenden.')
        return
    try:
        path, backups = locations()
        flag = backups / FLAG
        active = flag.is_file()
        action = dialog.select(TITLE, ['Einmalig reparieren',
                                'Automatik ausschalten' if active else
                                'Nach EmbyCon-Updates automatisch reparieren'])
        if action < 0:
            return
        if action == 1 and active:
            flag.unlink()
            dialog.ok(TITLE, 'Automatik aus. Die aktuelle Reparatur bleibt erhalten.')
            return
        question = ('Die Dialogdatei sichern und reparieren? Nach Updates wird die Reparatur '
                    'nur bei bekannter Originaldatei automatisch wiederholt.' if action == 1 else
                    'Die EmbyCon-Dialogdatei sichern und einmalig reparieren?')
        if not dialog.yesno(TITLE, question):
            return
        changed = enable(path, backups) if action == 1 else install(path, backups)
    except (OSError, ValueError, SyntaxError) as error:
        xbmc.log('E.M.P. Scope: Skip Intro repair failed: ' + str(error), xbmc.LOGWARNING)
        dialog.ok(TITLE, 'Reparatur nicht abgeschlossen. EmbyCon-Version oder Sicherung prüfen.')
        return
    dialog.ok(TITLE, ('Automatik aktiv. ' if action == 1 else '') +
              ('Korrektur installiert. Bitte Kodi neu starten.' if changed else
               'Die Korrektur ist bereits installiert.'))


class UpdateCheck:
    """Wait for a stable file after the addon installer finishes. Never interrupt playback."""
    def __init__(self):
        self.due = 0
        self.pending = self.done = None

    def check(self, path, backups):
        flag = backups / FLAG
        if not flag.is_file() or not path.is_file():
            self.pending = self.done = None
            return
        approved = flag.read_text(encoding='ascii').strip()
        info = path.stat()
        key = (str(path), approved, info.st_ino, info.st_size, info.st_mtime_ns)
        if key == self.done:
            self.pending = None
            return
        if key != self.pending:
            self.pending = key
            return
        data = path.read_bytes()
        if TAG.encode() in data:
            self.done = key
            return
        try:
            verified = digest(matching_original(data, backups, approved)) == approved
        except ValueError:
            verified = False
        if not verified:
            self.done = key
            return 'EmbyCon hat den Dialog geändert. Bitte Skip Intro prüfen.'
        if install(path, backups, expected=data):
            self.done = key
            return 'Skip Intro erneut repariert. Bitte Kodi neu starten.'

    def tick(self, player):
        import xbmc
        import xbmcgui
        now = monotonic()
        if now < self.due:
            return
        self.due = now + 30
        try:
            if player.isPlaying() or not xbmc.getCondVisibility('System.AddonIsEnabled(plugin.video.embycon)'):
                self.pending = None
                return
            message = self.check(*locations())
            if message:
                xbmc.log('E.M.P. Scope: ' + message, xbmc.LOGINFO)
                xbmcgui.Dialog().notification(TITLE, message, time=7500)
        except (OSError, ValueError, RuntimeError, SyntaxError) as error:
            self.pending = None
            self.due = now + 300
            xbmc.log('E.M.P. Scope: Skip Intro update check: ' + str(error), xbmc.LOGWARNING)
