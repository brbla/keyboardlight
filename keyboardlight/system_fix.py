"""Fixes the app can offer when the system is not ready: the udev rule for keyboard access, missing programs.

Everything that needs root runs through pkexec (the desktop asks for the password); the caller checks afterwards
whether the fix helped. Without pkexec the user gets the exact command to run instead.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess

RULE = '70-keyboardlight.rules'
RULE_DIRS = ('/etc/udev/rules.d', '/usr/lib/udev/rules.d', '/lib/udev/rules.d')
_RELOAD = ('udevadm control --reload-rules && udevadm trigger --subsystem-match=hidraw '
           '--subsystem-match=leds')


def rule_source() -> str | None:
    """The rule shipped with this copy of the app (git checkout or package)."""
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'udev', RULE)
    for path in (here, os.path.join('/usr/lib/udev/rules.d', RULE)):
        if os.path.exists(path):
            return path
    return None


def installed_rule() -> str | None:
    for d in RULE_DIRS:
        path = os.path.join(d, RULE)
        if os.path.exists(path):
            return path
    return None


def rule_outdated() -> bool:
    """The installed rule differs from the one this version ships (an older copy in /etc from a git checkout)."""
    src, inst = rule_source(), installed_rule()
    if not src or not inst or os.path.realpath(src) == os.path.realpath(inst):
        return False
    try:
        return open(src, 'rb').read() != open(inst, 'rb').read()
    except OSError:
        return False


def access_fix_script() -> str:
    """Shell script (run as root) that gives the user access to the keyboards."""
    src = rule_source()
    if src and (not installed_rule() or rule_outdated()):
        return f'install -Dm644 {shlex.quote(src)} /etc/udev/rules.d/{RULE} && {_RELOAD}'
    return _RELOAD


def packages_script(packages: list[str]) -> str:
    # -S without -y: no partial upgrade on Arch (the package database is not refreshed)
    return 'pacman -S --needed --noconfirm ' + ' '.join(shlex.quote(p) for p in packages)


def manual_command(script: str) -> str:
    return f'sudo sh -c {shlex.quote(script)}'


def can_elevate() -> bool:
    return shutil.which('pkexec') is not None


def run_as_root(script: str) -> tuple[bool, str]:
    """(ok, error text). The user may cancel the password dialog – that is ok=False."""
    try:
        r = subprocess.run(['pkexec', 'sh', '-c', script], capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)
    if r.returncode in (126, 127) and not r.stderr.strip():
        return False, 'cancelled'
    return r.returncode == 0, (r.stderr or r.stdout).strip()[-800:]
