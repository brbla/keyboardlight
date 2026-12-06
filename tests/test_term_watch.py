import os
import shutil
import subprocess

import pytest

from keyboardlight import term_watch


@pytest.fixture
def wrappers(tmp_path, monkeypatch):
    monkeypatch.setattr(term_watch, 'FISH_FILE', str(tmp_path / 'watch.fish'))
    monkeypatch.setattr(term_watch, 'SH_FILE', str(tmp_path / 'watch.sh'))
    return tmp_path


@pytest.mark.parametrize('present', [True, False])
def test_wrappers_fall_back_to_the_plain_command(wrappers, monkeypatch, present):
    """KeyBoardLight removed or moved: sudo / pacman in the shell must still work."""
    marker = wrappers / 'kbl_ran'
    gone = wrappers / 'gone' / '__main__.py'
    real = wrappers / 'kbl' / '__main__.py'
    real.parent.mkdir()
    real.write_text('')
    target = real if present else gone
    fake = f'sh -c \'touch {marker}; shift; exec "$@"\' x'      # stands in for "keyboardlight" (drops "--watch")
    monkeypatch.setattr(term_watch, '_launcher', lambda: (fake, f'test -f {target}', f'[ -f {target} ]'))
    term_watch._write_wrappers()
    shells = [('bash', f'. {term_watch.SH_FILE}; sudo -- true')]
    if shutil.which('fish'):
        shells.append(('fish', f'source {term_watch.FISH_FILE}; sudo -- true'))
    for sh, script in shells:
        if marker.exists():
            marker.unlink()
        # "sudo -- true" → the wrapper runs "<launcher> --watch -- sudo -- true"; replace sudo by a no-op
        env = dict(os.environ, PATH=f'{wrappers}:' + os.environ['PATH'])
        (wrappers / 'sudo').write_text('#!/bin/sh\nexit 0\n')
        (wrappers / 'sudo').chmod(0o755)
        r = subprocess.run([sh, '-c', script], env=env, capture_output=True, text=True, timeout=20)
        assert r.returncode == 0, (sh, r.stderr)
        assert marker.exists() == present, sh


def test_old_wrappers_are_rewritten(wrappers):
    open(term_watch.FISH_FILE, 'w').write(term_watch.MARK + '\nfunction sudo\n    keyboardlight --watch -- sudo $argv\nend\n')
    term_watch.refresh_shell()
    assert term_watch.VERSION_MARK in open(term_watch.FISH_FILE).read()
    assert 'command sudo' in open(term_watch.FISH_FILE).read()


def test_highlighter_failure_does_not_stop_the_command(monkeypatch):
    class Broken:
        def __init__(self):
            pass

        def show(self, *a):
            raise RuntimeError('keyboard gone')

        def close(self):
            pass
    monkeypatch.setattr(term_watch, 'Highlighter', Broken)
    s = term_watch._Safe()
    assert s.show('x') is None and s.refresh() is None and s.close() is None


def test_access_fix_installs_a_missing_or_outdated_rule(tmp_path, monkeypatch):
    from keyboardlight import system_fix
    src = tmp_path / 'src.rules'
    src.write_text('new\n')
    etc = tmp_path / 'etc'
    monkeypatch.setattr(system_fix, 'rule_source', lambda: str(src))
    monkeypatch.setattr(system_fix, 'RULE_DIRS', (str(etc),))
    assert system_fix.access_fix_script().startswith('install -Dm644')          # missing
    etc.mkdir()
    (etc / system_fix.RULE).write_text('old\n')
    assert system_fix.rule_outdated() and system_fix.access_fix_script().startswith('install')
    (etc / system_fix.RULE).write_text('new\n')
    assert system_fix.access_fix_script().startswith('udevadm')                 # only reload + apply
    assert '-y' not in system_fix.packages_script(['dfu-util'])                   # no partial upgrade
