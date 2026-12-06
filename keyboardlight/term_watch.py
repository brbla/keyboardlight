"""Terminal question highlighter: runs a command in a pseudo-terminal, passes everything through unchanged and,
when the program waits for an answer like "[Y/n]", "[A/n]", "(yes/no)" or "(ano/ne)", lights the answer
keys on a Keychron keyboard with the KeyBoardLight firmware: agree = bright green, disagree = bright red, the
default answer blinks together with Enter, the rest of the keyboard is dimmed to 20 %. Pressing any key ends it
and the keyboard returns to its own lighting (the highlight lives only in the keyboard's RAM).

Over Bluetooth the keyboard has no configuration interface, so the question is signalled through the Kana and
Compose keyboard LEDs instead (Kana = question, Compose = "yes" is A rather than Y); the firmware then lights Y or A,
N and Enter itself (no blinking default). Writing those LEDs needs the udev rule from udev/70-keyboardlight.rules.

Only the program's OUTPUT is inspected – keystrokes are forwarded, never stored or logged.

Usage:  keyboardlight --watch -- pacman -Syu
"""
from __future__ import annotations

import errno
import fcntl
import os
import pty
import re
import select
import signal
import struct
import sys
import termios
import time
import tty

GREEN = (85, 255, 255)
RED = (0, 255, 255)
YELLOW = (43, 255, 255)
YES_LETTERS = set('yYaAjJoOsS')          # yes / ano / ja / oui / sí
NO_LETTERS = set('nN')
ANSI = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07]*(\x07|\x1b\\)|\x1b[@-Z\\-_]')
REFRESH_S = 20.0                          # the keyboard forgets the highlight after 25.5 s – keep refreshing
IDLE_S = 0.15                             # output must pause this long before we look for a question

# (regex on the last line, kind) – first match wins
PATTERNS = [
    (re.compile(r'\(\s*yes\s*/\s*no(?:\s*/\s*\[fingerprint\])?\s*\)\s*\??\s*:?\s*$', re.I), 'yesno'),
    (re.compile(r'[(\[]\s*ano\s*/\s*ne\s*[)\]]\s*\??\s*:?\s*$', re.I), 'anone'),
    (re.compile(r'\[\s*([A-Za-z])\s*/\s*([A-Za-z])\s*\]\s*\??\s*:?\s*$'), 'letters'),
    (re.compile(r'\(\s*([A-Za-z])\s*/\s*([A-Za-z])\s*\)\s*\??\s*:?\s*$'), 'letters'),
]


def detect(tail: str):
    """None or (kind, [(letter, role)]) for the last line of program output; role = 'yes' / 'no' / 'other',
    upper-case letter = default answer."""
    line = ANSI.sub('', tail).replace('\r', '\n').rstrip('\n').split('\n')[-1]
    for rx, kind in PATTERNS:
        m = rx.search(line)
        if not m:
            continue
        if kind == 'yesno':
            return kind, [('y', 'yes'), ('n', 'no')]
        if kind == 'anone':
            return kind, [('a', 'yes'), ('n', 'no')]
        letters = []
        for ch in m.groups():
            role = 'yes' if ch in YES_LETTERS else 'no' if ch in NO_LETTERS else 'other'
            letters.append((ch, role))
        return kind, letters
    return None


class Highlighter:
    """Talks to the keyboard only while a question is shown; silently does nothing without a suitable one."""

    def __init__(self):
        self.dev = None
        self.led_of_hid: dict[int, int] = {}
        self.char_hid: dict[str, int] = {}
        self.active = False
        self.last = 0.0
        self.leds: list[tuple[list[int], tuple, bool]] = []
        self.bt_active = False

    def _open(self) -> bool:
        if self.dev:
            return True
        try:
            from keyboardlight.devices import keychron_layout as L
            from keyboardlight.devices.keychron import Keychron
            dev = Keychron()
            if not dev.kbl_info():
                dev.close()
                return False
            km = dev.read_keymap()
            layer = dev.default_layer()
            self.led_of_hid = {}
            for led, (r, c) in L.MATRIX_OF_LED.items():
                kc = km[layer][r][c]
                if kc < 0x100:
                    self.led_of_hid.setdefault(kc, led)
            self.char_hid = self._char_table()
            self.dev = dev
            self._sync_yes_key()
            return True
        except Exception:      # no keyboard / no access / stock firmware – the command must still work
            return False

    def _sync_yes_key(self):
        """Tell the firmware where 'y' is in this layout, for questions signalled over Bluetooth (EEPROM, only when
        it changed)."""
        try:
            info = self.dev.kbl_info() or {}
            led = self.led_of_hid.get(self.char_hid.get('y', -1))
            if info.get('caps', 0) & 0x40 and led is not None and self.dev.yes_key() != led:
                self.dev.set_yes_key(led)
        except Exception:
            pass

    @staticmethod
    def bluetooth_leds() -> dict[str, str] | None:
        """sysfs brightness files of the Kana / Compose LEDs of a Keychron K10 HE connected over Bluetooth."""
        import glob
        for kana in glob.glob('/sys/class/leds/input*::kana'):
            base = os.path.dirname(kana)
            try:
                dev = os.path.realpath(kana + '/device')
                name = open(dev + '/name').read()
                bus = open(dev + '/id/bustype').read().strip()
            except OSError:
                continue
            if 'K10 HE' not in name or bus != '0005':
                continue
            compose = os.path.join(base, os.path.basename(kana).replace('::kana', '::compose'))
            files = {'kana': kana + '/brightness', 'compose': compose + '/brightness'}
            if all(os.access(f, os.W_OK) for f in files.values()):
                return files
        return None

    @staticmethod
    def _write_led(path: str, on: bool):
        with open(path, 'w') as f:
            f.write('1' if on else '0')

    def _show_bluetooth(self, letters) -> None:
        leds = self.bluetooth_leds()
        yes = next((ch.lower() for ch, role in letters if role == 'yes'), None)
        if not leds or yes not in ('y', 'a'):
            return
        try:
            self._write_led(leds['compose'], yes == 'a')
            self._write_led(leds['kana'], True)
            self.bt_active = True
        except OSError:
            pass

    @staticmethod
    def _char_table() -> dict[str, int]:
        try:
            from keyboardlight.devices.odyssey_macros import layout_table, system_layout
            return {ch: code for ch, (code, _mods) in layout_table(system_layout()).items()}
        except Exception:
            return {chr(ord('a') + i): 0x04 + i for i in range(26)}

    def show(self, kind: str, letters):
        if not self._open():
            self._show_bluetooth(letters)
            return
        self.leds = []
        enter = [led for led in (self.led_of_hid.get(0x28), self.led_of_hid.get(0x58)) if led is not None]
        default_role = None
        for ch, role in letters:
            led = self.led_of_hid.get(self.char_hid.get(ch.lower(), -1))
            if led is None:
                continue
            is_default = ch.isupper() and len(letters) > 1
            if is_default:
                default_role = role
            colour = GREEN if role == 'yes' else RED if role == 'no' else YELLOW
            self.leds.append(([led], colour, is_default))
        if default_role:
            self.leds.append((enter, GREEN if default_role == 'yes' else RED if default_role == 'no' else YELLOW, True))
        if not self.leds:
            return
        self._send()
        self.active = True

    def _send(self):
        try:
            first = True
            for leds, colour, blink in self.leds:
                flags = (0 if first else 1) | (2 if blink else 0) | 4
                self.dev._kc(0xB0, 0x09, flags, *colour, 255, len(leds), *leds)
                first = False
            self.last = time.monotonic()
        except Exception:
            self.close()

    def refresh(self):
        if self.active and time.monotonic() - self.last > REFRESH_S:
            self._send()

    def clear(self):
        if self.active and self.dev:
            try:
                self.dev.overlay_clear()
            except Exception:
                pass
        self.active = False
        if self.bt_active:
            self.bt_active = False
            leds = self.bluetooth_leds()
            if leds:
                try:
                    self._write_led(leds['kana'], False)
                    self._write_led(leds['compose'], False)
                except OSError:
                    pass

    def close(self):
        self.clear()
        if self.dev:
            try:
                self.dev.close()
            except Exception:
                pass
        self.dev = None


def _copy_winsize(src: int, dst: int):
    try:
        fcntl.ioctl(dst, termios.TIOCSWINSZ, fcntl.ioctl(src, termios.TIOCGWINSZ, b'\0' * 8))
    except OSError:
        pass


class _Safe:
    """The Highlighter behind a guard: any error in it switches the highlighting off and nothing else – the
    wrapped command (sudo, pacman…) must keep running with its terminal whatever happens to the keyboard."""

    def __init__(self):
        try:
            self._hl: Highlighter | None = Highlighter()
        except Exception:                           # noqa: BLE001 – highlighting is optional
            self._hl = None

    def __getattr__(self, name):
        def call(*a, **kw):
            if self._hl is None:
                return None
            try:
                return getattr(self._hl, name)(*a, **kw)
            except Exception:                       # noqa: BLE001
                hl, self._hl = self._hl, None
                try:
                    hl.close()
                except Exception:                   # noqa: BLE001
                    pass
                return None
        return call


def run(argv: list[str]) -> int:
    if not argv:
        print('usage: keyboardlight --watch -- COMMAND [ARGS…]', file=sys.stderr)
        return 2
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        os.execvp(argv[0], argv)              # not interactive: nothing to highlight
    pid, master = pty.fork()
    if pid == 0:
        try:
            os.execvp(argv[0], argv)
        except OSError as e:
            sys.stderr.write(f'{argv[0]}: {e.strerror}\n')
            os._exit(127)
    stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()
    _copy_winsize(stdin, master)
    signal.signal(signal.SIGWINCH, lambda *_a: _copy_winsize(stdin, master))
    saved = termios.tcgetattr(stdin)
    hl = _Safe()
    tail = ''
    last_out = time.monotonic()
    checked = True
    try:
        tty.setraw(stdin)
        while True:
            try:
                r, _w, _x = select.select([master, stdin], [], [], 0.05)
            except InterruptedError:
                continue
            if master in r:
                try:
                    data = os.read(master, 65536)
                except OSError as e:
                    if e.errno == errno.EIO:
                        break
                    raise
                if not data:
                    break
                os.write(stdout, data)
                tail = (tail + data.decode('utf-8', 'replace'))[-400:]
                last_out, checked = time.monotonic(), False
                hl.clear()                    # program moved on
            if stdin in r:
                data = os.read(stdin, 1024)
                if not data:
                    break
                hl.clear()                    # user is answering
                tail = ''
                os.write(master, data)
            if not checked and time.monotonic() - last_out > IDLE_S:
                checked = True
                found = detect(tail)
                if found:
                    hl.show(*found)
            hl.refresh()
    finally:
        termios.tcsetattr(stdin, termios.TCSAFLUSH, saved)
        hl.close()
    _pid, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


# ---------------------------------------------------------------- shell integration
WRAPPED = ['pacman', 'paru', 'yay', 'sudo', 'apt', 'dnf', 'zypper', 'brew']
FISH_FILE = os.path.expanduser('~/.config/fish/conf.d/keyboardlight-watch.fish')
SH_FILE = os.path.expanduser('~/.config/keyboardlight/watch.sh')
MARK = '# keyboardlight terminal highlighter'
VERSION_MARK = '# keyboardlight wrappers v2 (plain command when KeyBoardLight is gone)'


def _launcher() -> tuple[str, str, str]:
    """(command, fish test, sh test) – the tests check that KeyBoardLight is still there."""
    import shlex
    import shutil
    pkg = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if shutil.which('keyboardlight') and pkg.startswith('/usr'):
        return 'keyboardlight', 'command -q keyboardlight', 'command -v keyboardlight >/dev/null 2>&1'
    q = shlex.quote(os.path.join(pkg, 'keyboardlight', '__main__.py'))
    return f'env PYTHONPATH={shlex.quote(pkg)} python3 -m keyboardlight', f'test -f {q}', f'[ -f {q} ]'


def _write_wrappers() -> list[str]:
    """Each wrapper runs the plain command when KeyBoardLight was removed or moved – sudo and pacman must never
    stop working because of us."""
    launch, fish_test, sh_test = _launcher()
    os.makedirs(os.path.dirname(FISH_FILE), exist_ok=True)
    with open(FISH_FILE, 'w') as f:
        f.write(f'{MARK} – remove this file to turn it off\n{VERSION_MARK}\n')
        for cmd in WRAPPED:
            f.write(f'function {cmd} --wraps {cmd}\n    if {fish_test}\n        {launch} --watch -- {cmd} $argv\n'
                    f'    else\n        command {cmd} $argv\n    end\nend\n')
    os.makedirs(os.path.dirname(SH_FILE), exist_ok=True)
    with open(SH_FILE, 'w') as f:
        f.write(f'{MARK}\n{VERSION_MARK}\n')
        for cmd in WRAPPED:
            f.write(f'{cmd}() {{ if {sh_test}; then {launch} --watch -- {cmd} "$@"; '
                    f'else command {cmd} "$@"; fi; }}\n')
    return [FISH_FILE, SH_FILE]


def refresh_shell() -> None:
    """Rewrite wrappers written by an older version (they had no fallback) – only our own two files."""
    try:
        old = [p for p in (FISH_FILE, SH_FILE) if os.path.exists(p) and VERSION_MARK not in open(p).read()]
        if old:
            _write_wrappers()
    except OSError:
        pass


def install_shell() -> list[str]:
    """Write fish conf.d + a sourceable sh/zsh/bash file; add one line to ~/.zshrc / ~/.bashrc if they exist."""
    done = _write_wrappers()
    for rc in ('~/.zshrc', '~/.bashrc'):
        rc = os.path.expanduser(rc)
        if os.path.exists(rc) and MARK not in open(rc).read():
            with open(rc, 'a') as f:
                f.write(f'\n{MARK}\n[ -f {SH_FILE} ] && . {SH_FILE}\n')
            done.append(rc)
    return done


def uninstall_shell() -> list[str]:
    done = []
    for path in (FISH_FILE, SH_FILE):
        if os.path.exists(path):
            os.remove(path)
            done.append(path)
    for rc in ('~/.zshrc', '~/.bashrc'):
        rc = os.path.expanduser(rc)
        if os.path.exists(rc):
            lines = open(rc).read().split('\n')
            keep = [ln for i, ln in enumerate(lines)
                    if ln != MARK and not (i > 0 and lines[i - 1] == MARK and SH_FILE in ln)]
            if keep != lines:
                with open(rc, 'w') as f:
                    f.write('\n'.join(keep))
                done.append(rc)
    return done


def is_installed() -> bool:
    return os.path.exists(FISH_FILE) or os.path.exists(SH_FILE)
