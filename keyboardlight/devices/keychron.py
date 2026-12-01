"""Keychron QMK keyboards with Hall-effect switches – first target: K10 HE ANSI (3434:0ea0).

The firmware is open source (GPL): https://github.com/Keychron/qmk_firmware branch ``2025q3``,
keyboards/keychron/k10_he + keyboards/keychron/common. Shipped v1.1.1 (2025-06-17) matches that branch.
Notes: docs/keychron-protocol.md.

Config channel = QMK raw HID (usage page 0xFF60), 32-byte reports, no report ID:
  VIA protocol v12          0x01–0x13
  Keychron                  0xA0–0xA3 info, 0xA7 misc, 0xA8 RGB, 0xA9 analog matrix (HE)

This module only reads for now; every write path must first take ``full_backup`` (see memory/hw-write-safety).
Never send 0x06 (dynamic keymap reset), 0x0A (eeprom reset), 0x0B (bootloader jump) or 0xA7 0x11 (factory reset).
"""
from __future__ import annotations

import glob
import json
import os
import re
import select
import struct
import time
from dataclasses import dataclass

from keyboardlight.i18n import _

VID = 0x3434
MODELS = {0x0EA0: ('Keychron K10 HE', 'ansi', 6, 21)}     # pid -> (name, layout, rows, cols)
REPORT = 32
BACKUP_DIR = os.path.expanduser('~/.local/share/keyboardlight/backups/keychron')


class KeychronError(RuntimeError):
    pass


def candidates() -> list[tuple[str, int, str]]:
    """[(/dev/hidrawN, usb/bt pid, how)] of every Keychron raw-HID interface (usage page 0xFF60), cable first.
    how = 'usb' (cable, a known keyboard PID), '2.4g' (Keychron receiver – another PID on USB) or 'bt'."""
    rank = {'usb': 0, '2.4g': 1, 'bt': 2}
    out = []
    for p in sorted(glob.glob('/sys/class/hidraw/hidraw*')):
        dev = os.path.realpath(p + '/device')
        try:
            ue = open(dev + '/uevent').read()
            desc = open(dev + '/report_descriptor', 'rb').read()
        except OSError:
            continue
        m = re.search(r'HID_ID=(0003|0005):0000([0-9A-F]{4}):0000([0-9A-F]{4})', ue)
        if not m or int(m.group(2), 16) != VID or b'\x06\x60\xff' not in desc[:3]:
            continue
        pid = int(m.group(3), 16)
        how = 'bt' if m.group(1) == '0005' else ('usb' if pid in MODELS else '2.4g')
        out.append(('/dev/' + os.path.basename(p), pid, how))
    return sorted(out, key=lambda x: rank[x[2]])


def bluetooth_without_config() -> bool:
    """A Keychron is paired over Bluetooth but exposes no configuration interface (keys only)."""
    for p in glob.glob('/sys/class/hidraw/hidraw*/device/uevent'):
        try:
            if re.search(rf'HID_ID=0005:0000{VID:04X}:', open(p).read()):
                return True
        except OSError:
            pass
    return False


def find_hidraw() -> tuple[str, int] | None:
    c = candidates()
    return (c[0][0], c[0][1]) if c else None


@dataclass
class KeychronInfo:
    name: str
    pid: int
    firmware: str          # "v1.1.1 2025-06-17-10:45:33"
    via_protocol: int
    kc_protocol: int
    features: int          # KC_GET_SUPPORT_FEATURE byte 0 (+ byte 1 << 8)
    misc_features: int     # 0xA7 0x01 bitmask (DFU info, language, debounce, …)

    @property
    def version(self) -> str:
        return self.firmware.split(' ')[0]


class Keychron:
    def __init__(self, path: str | None = None):
        self.tunnel = False     # KeyBoardLight commands wrapped in 0xA7 0xB0 (the 2.4 GHz receiver drops 0xB0)
        found = [(path, 0x0EA0, 'usb')] if path else candidates()
        if not found:
            if bluetooth_without_config():
                raise KeychronError(_('Klávesnice Keychron je připojená přes Bluetooth – tím ale posílá jen stisky '
                                      'kláves, nastavovat ji jde jen kabelem nebo přes 2,4GHz přijímač.'))
            raise KeychronError(_('Klávesnice Keychron nenalezena.'))
        self.path, self.pid, self.how = found[0]
        try:
            self.fd = os.open(self.path, os.O_RDWR)
        except PermissionError as e:
            raise KeychronError(_('Nemám přístup k {path} – chybí udev pravidlo (udev/70-keyboardlight.rules)')
                                .format(path=self.path)) from e
        if self.pid not in MODELS:
            # receiver / Bluetooth: the keyboard reports its own VID/PID in the VIA protocol reply (bytes 3..6)
            try:
                r = self.xfer([0x01])
            except KeychronError:
                self.close()
                raise KeychronError(_('Klávesnice je připojená přes 2,4GHz přijímač, ale na nastavení neodpovídá – '
                                      'její firmware konfiguraci bezdrátově nepředává (nebo klávesnice spí). '
                                      'Připojte ji kabelem.')) from None
            if (r[3] << 8 | r[4]) == VID:
                self.pid = r[5] << 8 | r[6]
        if self.pid not in MODELS:
            self.close()
            raise KeychronError(_('Tento model Keychron zatím aplikace nezná (PID {pid}).').format(pid=f'{self.pid:04x}'))
        self.name, self.layout, self.rows, self.cols = MODELS[self.pid]

    def close(self):
        if getattr(self, 'fd', None) is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- transport ----------------------------------------------------------------------------------
    def xfer(self, payload, timeout: float = 1.0) -> bytes:
        """Send one report, return the reply that echoes our command byte. Through the 2.4 GHz receiver about
        0.3 % of the replies get lost while typing – resend (all commands we use are idempotent)."""
        if self.how == 'usb':
            return self._xfer(payload, timeout)
        for attempt in range(3):
            try:
                return self._xfer(payload, min(timeout, 0.4) if attempt < 2 else timeout)
            except KeychronError:
                if attempt == 2:
                    raise
                time.sleep(0.15)          # a late reply to this request would be taken for the next one –
                self._drain()             # let it arrive and throw it away before resending
        raise AssertionError('unreachable')

    def _drain(self):
        while select.select([self.fd], [], [], 0)[0]:
            os.read(self.fd, REPORT)

    def _xfer(self, payload, timeout: float) -> bytes:
        payload = bytes(payload)
        wrapped = self.tunnel and payload[:1] == b'\xb0'
        if wrapped:
            if len(payload) >= REPORT:
                raise KeychronError(f'tunnelled command too long ({len(payload)} B)')
            payload = b'\xa7' + payload
        self._drain()
        os.write(self.fd, b'\0' + payload.ljust(REPORT, b'\0'))
        # Keychron groups (and the tunnel) echo group + sub-command: match both, not only the first byte
        key = payload[:2] if payload[:1] in (b'\xa7', b'\xa8', b'\xa9') else payload[:1]
        deadline = time.monotonic() + timeout
        while True:
            r, _w, _x = select.select([self.fd], [], [], max(0.0, deadline - time.monotonic()))
            if not r:
                raise KeychronError(_('Klávesnice neodpověděla na příkaz {cmd}').format(cmd=payload[:2].hex(' ')))
            rep = os.read(self.fd, REPORT)
            if wrapped:
                if rep[:1] == b'\xa7' and rep[1:2] == b'\xff' or rep[:3] == b'\xa7\xb0' + payload[2:3]:
                    return rep[1:] + b'\0'       # back to the plain [0xB0, cmd, status, …] layout
                continue
            if rep[:len(key)] == key or rep[:1] == b'\xff':
                return rep

    def _kc(self, group: int, sub: int, *args) -> bytes:
        """Keychron 0xA7/0xA8/0xA9 command – raises if the firmware reports failure."""
        rep = self.xfer(bytes([group, sub, *args]))
        if rep[0] == 0xFF:
            raise KeychronError(_('Firmware nezná příkaz {cmd}').format(cmd=f'{group:02x} {sub:02x}'))
        return rep

    # ---- info ---------------------------------------------------------------------------------------
    def info(self) -> KeychronInfo:
        via = self.xfer([0x01])
        kc = self.xfer([0xA0])
        fw = self.xfer([0xA1])[1:].split(b'\0')[0].decode('ascii', 'replace')
        feat = self.xfer([0xA2])
        misc = self.xfer([0xA7, 0x01])
        return KeychronInfo(name=self.name, pid=self.pid, firmware=fw, via_protocol=(via[1] << 8) | via[2],
                            kc_protocol=kc[1], features=feat[2] | (feat[3] << 8),
                            misc_features=misc[5] if misc[0] == 0xA7 else 0)

    # ---- VIA: keymap, macros, lighting ----------------------------------------------------------------
    def layer_count(self) -> int:
        return self.xfer([0x11])[1]

    def _via_buffer(self, cmd: int, total: int) -> bytes:
        out = bytearray()
        while len(out) < total:
            off, n = len(out), min(28, total - len(out))
            rep = self.xfer([cmd, off >> 8, off & 0xFF, n])
            out += rep[4:4 + n]
        return bytes(out)

    def read_keymap(self) -> list[list[list[int]]]:
        """[layer][row][col] -> 16-bit QMK keycode."""
        layers = self.layer_count()
        raw = self._via_buffer(0x12, layers * self.rows * self.cols * 2)
        codes = struct.unpack(f'>{len(raw) // 2}H', raw)
        n = self.rows * self.cols
        return [[list(codes[l * n + r * self.cols:l * n + (r + 1) * self.cols]) for r in range(self.rows)]
                for l in range(layers)]

    def read_macros_raw(self) -> tuple[int, bytes]:
        count = self.xfer([0x0C])[1]
        rep = self.xfer([0x0D])
        size = (rep[1] << 8) | rep[2]
        return count, self._via_buffer(0x0E, size)

    def read_via_lighting(self) -> dict:
        """QMK rgb_matrix via VIA channel 3: brightness, effect, speed, (hue, sat)."""
        g = lambda i: self.xfer([0x08, 0x03, i])[3:5]
        bri, eff, spd, col = g(1)[0], g(2)[0], g(3)[0], g(4)
        return {'brightness': bri, 'effect': eff, 'speed': spd, 'hue': col[0], 'sat': col[1]}

    # ---- Keychron RGB (0xA8) ------------------------------------------------------------------------
    def led_count(self) -> int:
        return self._kc(0xA8, 0x05)[3]

    def read_indicators(self) -> dict:
        r = self._kc(0xA8, 0x03)
        return {'available': r[3], 'disable': r[4], 'hue': r[5], 'sat': r[6], 'val': r[7]}

    def read_per_key_type(self) -> int:
        return self._kc(0xA8, 0x07)[3]

    def read_per_key_colors(self) -> list[tuple[int, int, int]]:
        """HSV of every LED in the 'per-key RGB' effect (LED index order)."""
        n, out = self.led_count(), []
        for start in range(0, n, 9):
            cnt = min(9, n - start)
            r = self._kc(0xA8, 0x09, start, cnt)
            out += [tuple(r[3 + 3 * i:6 + 3 * i]) for i in range(cnt)]
        return out

    def read_led_index_map(self) -> list[list[int]]:
        """[row][col] -> LED index (0xFF = no LED)."""
        out = []
        for row in range(self.rows):
            r = self._kc(0xA8, 0x06, row, 0xFF, 0xFF, 0xFF)
            out.append(list(r[3:3 + self.cols]))
        return out

    def read_mixed(self) -> dict:
        info = self._kc(0xA8, 0x0B)
        layers, per_layer = info[3], info[4]
        n, regions = self.led_count(), []
        for start in range(0, n, 29):
            cnt = min(29, n - start)
            regions += list(self._kc(0xA8, 0x0C, start, cnt)[3:3 + cnt])
        effects = []
        for region in range(layers):
            lst = []
            for start in range(0, per_layer, 3):
                cnt = min(3, per_layer - start)
                r = self._kc(0xA8, 0x0E, region, start, cnt)
                for i in range(cnt):
                    e = r[3 + 8 * i:11 + 8 * i]
                    lst.append({'effect': e[0], 'hue': e[1], 'sat': e[2], 'speed': e[3],
                                'time': struct.unpack('<I', e[4:8])[0]})
            effects.append(lst)
        return {'regions': regions, 'effects': effects}

    # ---- analog matrix / HE (0xA9) ------------------------------------------------------------------
    def he_profiles_info(self) -> dict:
        r = self._kc(0xA9, 0x10)
        return {'current': r[2], 'count': r[3], 'size': r[4] | (r[5] << 8), 'okmc': r[6], 'socd': r[7]}

    def read_he_profile_raw(self, index: int, size: int) -> bytes:
        out = bytearray()
        while len(out) < size:
            off, n = len(out), min(26, size - len(out))
            r = self._kc(0xA9, 0x12, index, off & 0xFF, off >> 8, n)
            if r[2:6] != bytes([index, off & 0xFF, off >> 8, n]):     # no status byte – the request is echoed
                raise KeychronError(f'HE profile {index} read failed at {off}')
            out += r[6:6 + n]
        return bytes(out)

    def read_he_misc(self) -> dict:
        return {'curve': self._kc(0xA9, 0x20)[2:2 + 8].hex(),
                'game_controller_mode': self._kc(0xA9, 0x22)[3],
                'calibrate_state': self._kc(0xA9, 0x41)[2:22].hex()}

    def read_calibration(self) -> list[list[dict]]:
        out = []
        for row in range(self.rows):
            line = []
            for col in range(self.cols):
                r = self._kc(0xA9, 0x42, row, col)
                line.append({'ok': r[4] == 0, 'zero': r[5] | (r[6] << 8), 'full': r[7] | (r[8] << 8),
                             'scale': struct.unpack('<f', r[9:13])[0]})
            out.append(line)
        return out

    # ---- writes: keymap / macros (VIA) --------------------------------------------------------------
    def _via_write(self, cmd: int, data: bytes) -> None:
        for off in range(0, len(data), 28):
            chunk = data[off:off + 28]
            self.xfer([cmd, off >> 8, off & 0xFF, len(chunk), *chunk])

    def write_keymap(self, keymap) -> None:
        raw = b''.join(struct.pack('>H', kc) for layer in keymap for row in layer for kc in row)
        self._via_write(0x13, raw)
        if self.read_keymap() != [[list(r) for r in layer] for layer in keymap]:
            raise KeychronError(_('ověření mapy kláves selhalo'))

    def write_macros_raw(self, buf: bytes) -> None:
        count, cur = self.read_macros_raw()
        buf = bytes(buf)[:len(cur)].ljust(len(cur), b'\0')
        self._via_write(0x0F, buf)
        if self.read_macros_raw()[1] != buf:
            raise KeychronError(_('ověření maker selhalo'))

    def set_keycode(self, layer: int, row: int, col: int, kc: int) -> None:
        self.xfer([0x05, layer, row, col, kc >> 8, kc & 0xFF])
        r = self.xfer([0x04, layer, row, col])
        if (r[4] << 8 | r[5]) != kc:
            raise KeychronError(_('ověření klávesy selhalo'))

    def default_layer(self) -> int:
        return self.xfer([0xA3])[1]

    # ---- analog matrix (HE) writes ------------------------------------------------------------------
    def he_profile(self, index: int) -> dict:
        size = self.he_profiles_info()['size']
        return parse_he_profile(self.read_he_profile_raw(index, size), self.rows, self.cols)

    def select_he_profile(self, index: int) -> None:
        if self._kc(0xA9, 0x11, index)[2] != 0:
            raise KeychronError(_('přepnutí profilu selhalo'))

    def set_he_travel(self, profile: int, mode: int, act: int, sens: int, rls: int, keys=None) -> None:
        """mode 0 = use the profile's global setting, 1 = fixed actuation, 2 = rapid trigger;
        act / sens / rls in 0.1 mm. keys = iterable of (row, col); None = the profile's global setting."""
        masks = [0] * self.rows
        for r, c in keys or ():
            masks[r] |= 1 << c
        payload = [profile, mode, act, sens, rls, 1 if keys is None else 0]
        for m in masks:
            payload += list(m.to_bytes(3, 'little'))
        if self._kc(0xA9, 0x14, *payload)[2] != 0:
            raise KeychronError(_('nastavení spínačů odmítnuto'))

    ADV_CLEAR, ADV_OKMC, ADV_GAMEPAD, ADV_TOGGLE = 0, 1, 2, 3

    def set_he_advance(self, profile: int, mode: int, row: int, col: int, index: int = 0, extra=()) -> None:
        if self._kc(0xA9, 0x15, profile, mode, row, col, index, *extra)[2] != 0:
            raise KeychronError(_('nastavení pokročilého režimu odmítnuto'))

    SOCD_TYPES = {1: 'deeper', 2: 'deeper_single', 3: 'last', 4: 'key1', 5: 'key2', 6: 'neutral'}

    def set_he_socd(self, profile: int, index: int, k1=(0, 0), k2=(0, 0), kind: int = 0) -> None:
        if self._kc(0xA9, 0x16, profile, k1[0], k1[1], k2[0], k2[1], index, kind)[2] != 0:
            raise KeychronError(_('nastavení SOCD odmítnuto'))

    def set_he_profile_name(self, index: int, name: str) -> None:
        raw = name.encode('utf-8')[:28]
        if self._kc(0xA9, 0x13, index, len(raw), *raw)[2] != 0:
            raise KeychronError(_('přejmenování profilu selhalo'))

    def save_he_profile(self, index: int) -> None:
        if self._kc(0xA9, 0x1F, index)[2] != 0:
            raise KeychronError(_('uložení profilu selhalo'))

    def reset_he_profile(self, index: int) -> None:
        if self._kc(0xA9, 0x1E, index)[2] != 0:
            raise KeychronError(_('obnovení profilu selhalo'))

    # DKS (firmware name OKMC): up to 4 keycodes, each with an action at 4 moments of one key stroke
    DKS_NONE, DKS_RELEASE, DKS_PRESS, DKS_TAP, DKS_REPRESS = 0b000, 0b001, 0b010, 0b110, 0b011
    DKS_STAGES = ('shallow_act', 'deep_act', 'deep_deact', 'shallow_deact')   # order in a key stroke

    def set_dks(self, profile: int, row: int, col: int, index: int, shallow: int, deep: int,
                keycodes, actions) -> None:
        """shallow / deep in 0.1 mm; keycodes = 4 basic/modifier keycodes (0 = unused);
        actions = 4 dicts {stage: DKS_*} for DKS_STAGES. Deactivation points equal the activation points."""
        kcs = (list(keycodes) + [0] * 4)[:4]
        raw = b''.join(struct.pack('<H', kc) for kc in kcs)
        acts = b''
        for a in (list(actions) + [{}] * 4)[:4]:
            acts += bytes([a.get('shallow_act', 0) | a.get('shallow_deact', 0) << 4,
                           a.get('deep_act', 0) | a.get('deep_deact', 0) << 4])
        self.set_he_advance(profile, self.ADV_OKMC, row, col, index, (shallow, shallow, deep, deep, *raw, *acts))

    # game controller: index = axis direction (GC_AXES) or button (GC_BUTTON_0 + n)
    GC_AXES = ('X −', 'X +', 'Y −', 'Y +', 'Z −', 'Z +', 'RX −', 'RX +', 'RY −', 'RY +', 'RZ −', 'RZ +')
    GC_BUTTON_0, GC_BUTTONS = 13, 16
    GC_XINPUT, GC_TYPING = 0x01, 0x02

    def set_gamepad_key(self, profile: int, row: int, col: int, index: int) -> None:
        self.set_he_advance(profile, self.ADV_GAMEPAD, row, col, index)

    def gamepad_curve(self) -> list[tuple[int, int]]:
        """4 points (travel in 0.1 mm, axis value 0–127)."""
        r = self._kc(0xA9, 0x20)
        return [(r[2 + 2 * i], r[3 + 2 * i]) for i in range(4)]

    def set_gamepad_curve(self, points) -> None:
        pts = [(int(x), int(y)) for x, y in points]
        if len(pts) != 4 or any(b[0] < a[0] for a, b in zip(pts, pts[1:])) or \
                any(not 0 <= x <= 40 or not 0 <= y <= 127 for x, y in pts):
            raise KeychronError(_('neplatná křivka'))
        self._kc(0xA9, 0x21, *[v for p in pts for v in p])
        if self.gamepad_curve() != pts:
            raise KeychronError(_('uložení křivky selhalo'))

    def game_controller_mode(self) -> int:
        return self._kc(0xA9, 0x22)[3]

    def set_game_controller_mode(self, mode: int) -> None:
        self._kc(0xA9, 0x23, mode)       # replies "fail" when nothing changes – ignore
        if self.game_controller_mode() != mode:
            raise KeychronError(_('nastavení herního ovladače selhalo'))

    def realtime_travel(self, row: int, col: int) -> tuple[float, bool]:
        """(travel in mm, actuated). Reply: status, row, col, travel/6, travel (1/60 mm), value, zero, full, state."""
        r = self._kc(0xA9, 0x30, row, col)
        if r[2] != 0:
            return 0.0, False
        return r[6] / 60, r[13] == 0x11

    def travel_row(self, row: int) -> list[float]:
        """KeyBoardLight firmware: travel (mm) of every key in a row in one report."""
        r = self._kc(0xB0, 0x0D, row)
        if r[2] != 0:
            raise KeychronError('travel row failed')
        return [b / 60 for b in r[3:3 + self.cols]]

    # ---- writes: lighting ----------------------------------------------------------------------------
    def set_via_lighting(self, brightness=None, effect=None, speed=None, hue=None, sat=None, save=True) -> None:
        """VIA channel 3 (QMK rgb_matrix): effect 0 = off. Saved to EEPROM with id_custom_save."""
        if effect is not None:
            self.xfer([0x07, 0x03, 0x02, effect])
        if brightness is not None:
            self.xfer([0x07, 0x03, 0x01, brightness])
        if speed is not None:
            self.xfer([0x07, 0x03, 0x03, speed])
        if hue is not None or sat is not None:
            cur = self.read_via_lighting()
            self.xfer([0x07, 0x03, 0x04, cur['hue'] if hue is None else hue, cur['sat'] if sat is None else sat])
        if save:
            self.xfer([0x09, 0x03])

    def write_per_key_colors(self, colors, save=True) -> None:
        """colors: list of (h, s, v) for every LED; written in chunks of 9, then saved and verified."""
        colors = [tuple(int(x) & 0xFF for x in c) for c in colors]
        for start in range(0, len(colors), 9):
            chunk = colors[start:start + 9]
            r = self._kc(0xA8, 0x0A, start, len(chunk), *[x for c in chunk for x in c])
            if r[2] != 0:
                raise KeychronError(_('zápis barev kláves selhal'))
        if self.read_per_key_colors() != colors and self.read_per_key_colors() != colors:   # 2nd read: radio
            raise KeychronError(_('ověření barev kláves selhalo'))
        if save:
            self.save_rgb()

    def save_rgb(self) -> None:
        self._kc(0xA8, 0x02)

    # ---- KeyBoardLight firmware extensions (0xB0) ----------------------------------------------------
    KBL_FLAGS = {'os_leds': 0x01, 'lock_leds': 0x02, 'caps_tint': 0x04, 'num_tint': 0x08, 'slot_key': 0x10}

    def kbl_info(self) -> dict | None:
        """None = stock firmware (no KeyBoardLight extensions)."""
        try:
            r = self._xfer([0xB0, 0x01], timeout=0.5)
        except KeychronError:      # the 2.4 GHz receiver drops unknown command ids – try the 0xA7 tunnel
            if self.how == 'usb':
                return None
            self.tunnel = True
            try:
                r = self.xfer([0xB0, 0x01], timeout=0.5)
            except KeychronError:  # stock firmware (or ours without the tunnel)
                self.tunnel = False
                return None
        if r[0] != 0xB0 or r[2] != 0:
            self.tunnel = False
            return None
        return {'version': r[3], 'slots': r[4], 'caps': r[5], 'extra_sets': r[6], 'current_set': r[7]}

    def kbl_settings(self) -> dict:
        r = self._kc(0xB0, 0x02)
        f = r[3]
        out = {k: bool(f & m) for k, m in self.KBL_FLAGS.items()}
        out.update(caps_hsv=tuple(r[4:7]), num_hsv=tuple(r[7:10]), active_slot=r[10])
        return out

    def set_kbl_settings(self, **changes) -> dict:
        cur = self.kbl_settings()
        cur.update(changes)
        flags = sum(m for k, m in self.KBL_FLAGS.items() if cur[k])
        self._kc(0xB0, 0x03, 0, flags, *cur['caps_hsv'], *cur['num_hsv'], cur['active_slot'])
        new = self.kbl_settings()
        if any(new[k] != cur[k] for k in list(self.KBL_FLAGS) + ['caps_hsv', 'num_hsv']):
            raise KeychronError(_('ověření nastavení klávesnice selhalo'))
        return new

    def kbl_slot(self, i: int) -> dict:
        r = self._kc(0xB0, 0x04, i)
        f, mode, h, s, v, speed, sset, pk = r[3:11]
        return {'used': bool(f & 1), 'on': bool(f & 2), 'mode': mode, 'hsv': (h, s, v), 'speed': speed,
                'set': sset, 'pk_type': pk}

    def set_kbl_slot(self, i: int, slot: dict) -> None:
        f = (1 if slot['used'] else 0) | (2 if slot['on'] else 0)
        self._kc(0xB0, 0x05, i, f, slot['mode'], *slot['hsv'], slot['speed'], slot['set'], slot['pk_type'])
        if self.kbl_slot(i) != {**slot, 'used': bool(slot['used']), 'on': bool(slot['on'])}:
            raise KeychronError(_('ověření režimu selhalo'))

    def capture_slot(self, i: int) -> None:
        if self._kc(0xB0, 0x06, i)[2] != 0:
            raise KeychronError(_('uložení režimu selhalo'))

    def activate_slot(self, i: int) -> None:
        if self._kc(0xB0, 0x07, i)[2] != 0:
            raise KeychronError(_('přepnutí režimu selhalo'))

    def active_slot(self) -> tuple[int, int]:
        r = self._kc(0xB0, 0x08)
        return r[3], r[4]

    def reset_finger_colors(self, table: int = 1) -> None:
        if self._kc(0xB0, 0x0B, table)[2] != 0:
            raise KeychronError(_('obnovení barev podle prstů selhalo'))

    def overlay(self, leds, hsv=(0, 255, 255), timeout_s: float = 5.0, blink=False, append=False) -> None:
        """Temporary highlight (RAM only, expires by itself, max 25.5 s – refresh to keep it)."""
        leds = list(leds)
        t = max(1, min(255, round(timeout_s * 10)))
        first = True
        chunk = 23 if self.tunnel else 24
        for i in range(0, max(1, len(leds)), chunk):
            part = leds[i:i + chunk]
            flags = (0 if first and not append else 1) | (2 if blink else 0)
            self._kc(0xB0, 0x09, flags, *hsv, t, len(part), *part)
            first = False

    def yes_key(self) -> int:
        """KeyBoardLight firmware (caps bit 6): LED of the key typing 'y' (0 = the firmware looks for KC_Y)."""
        return self._kc(0xB0, 0x10)[3]

    def set_yes_key(self, led: int) -> None:
        if self._kc(0xB0, 0x0F, led)[2] != 0:
            raise KeychronError('set yes key failed')

    TRANSPORTS = {1: 'usb', 2: 'bt', 4: '2.4g'}

    def battery(self) -> dict | None:
        """KeyBoardLight firmware (caps bit 5): {'percent', 'mv', 'charging', 'transport'}. The keyboard measures the
        battery only while running wirelessly – over the cable it is the last measured value."""
        r = self._kc(0xB0, 0x0E)
        if r[2] != 0:
            return None
        return {'percent': r[3], 'mv': r[4] | r[5] << 8, 'charging': bool(r[6]),
                'transport': self.TRANSPORTS.get(r[7], str(r[7]))}

    def overlay_clear(self) -> None:
        self._kc(0xB0, 0x0A)

    def jump_to_bootloader(self) -> None:
        """KeyBoardLight firmware only: ROM DFU without erasing settings (unlike holding Esc)."""
        try:
            self.xfer([0xB0, 0x0C, *b'KBL-DFU'], timeout=0.5)
        except (KeychronError, OSError):
            pass

    # ---- calibration (0xA9 0x40) --------------------------------------------------------------------
    CALIB_OFF, CALIB_ZERO, CALIB_FULL, CALIB_SAVE = 0, 2, 3, 4

    def set_calibration(self, state: int) -> None:
        if self._kc(0xA9, 0x40, state)[2] != 0:
            raise KeychronError(_('kalibrace: příkaz selhal'))

    def calibration_state(self) -> dict:
        r = self._kc(0xA9, 0x41)
        rows = [int.from_bytes(r[4 + 3 * i:7 + 3 * i], 'little') for i in range(self.rows)]
        return {'calibrated': r[2], 'state': r[3], 'done_rows': rows}

    # ---- misc (0xA7) --------------------------------------------------------------------------------
    MISC_WIRELESS_LPM = 0x10

    def wireless_lpm(self) -> tuple[int, int]:
        """(backlight off after s, sleep after s) while connected wirelessly."""
        r = self._kc(0xA7, 0x0B)
        return r[3] | r[4] << 8, r[5] | r[6] << 8

    def set_wireless_lpm(self, backlight_s: int, sleep_s: int) -> None:
        if backlight_s < 5 or sleep_s < 60:
            raise KeychronError(_('příliš krátký čas (podsvícení nejméně 5 s, uspání nejméně 1 min)'))
        self._kc(0xA7, 0x0C, backlight_s & 0xFF, backlight_s >> 8, sleep_s & 0xFF, sleep_s >> 8)
        if self.wireless_lpm() != (backlight_s, sleep_s):
            raise KeychronError(_('uložení času uspání selhalo'))

    def read_misc(self) -> dict:
        return {'dfu_info': self._kc(0xA7, 0x02)[2:].rstrip(b'\0').hex(),
                'language': self._kc(0xA7, 0x03)[3],
                'wireless_lpm': self._kc(0xA7, 0x0B)[2:9].hex()}


def _key_cfg(raw: bytes) -> dict:
    v = int.from_bytes(raw[:4], 'little')
    return {'mode': v & 0x3, 'act': (v >> 2) & 0x3F, 'sens': (v >> 8) & 0x3F, 'rls': (v >> 14) & 0x3F,
            'adv': (v >> 20) & 0xF, 'adv_data': (v >> 24) & 0xFF}


def parse_he_profile(raw: bytes, rows: int, cols: int, okmc: int = 20, socd: int = 20) -> dict:
    """analog_matrix_profile_t (keyboards/keychron/common/analog_matrix/analog_matrix_type.h)."""
    p = 4
    keys = []
    for _r in range(rows):
        keys.append([_key_cfg(raw[p + 4 * c:p + 4 * c + 4]) for c in range(cols)])
        p += 4 * cols
    okmcs = []
    for _i in range(okmc):
        t = int.from_bytes(raw[p:p + 3], 'little')
        okmcs.append({'shallow_act': t & 0x3F, 'shallow_deact': (t >> 6) & 0x3F, 'deep_act': (t >> 12) & 0x3F,
                      'deep_deact': (t >> 18) & 0x3F, 'keycodes': list(struct.unpack('<4H', raw[p + 3:p + 11])),
                      'actions': [{'shallow_act': raw[p + 11 + 2 * i] & 0xF, 'shallow_deact': raw[p + 11 + 2 * i] >> 4,
                                   'deep_act': raw[p + 12 + 2 * i] & 0xF, 'deep_deact': raw[p + 12 + 2 * i] >> 4}
                                  for i in range(4)]})
        p += 19
    socds = []
    for _i in range(socd):
        a, b, kind = raw[p], raw[p + 1], raw[p + 2]
        socds.append({'k1': (a & 0x7, a >> 3), 'k2': (b & 0x7, b >> 3), 'type': kind})
        p += 3
    name = raw[p:p + 30].split(b'\0')[0].decode('utf-8', 'replace')
    return {'global': _key_cfg(raw[:4]), 'keys': keys, 'okmc': okmcs, 'socd': socds, 'name': name}


def full_backup(dev: Keychron, out_path: str | None = None) -> str:
    """Read-only snapshot of everything we can read, as JSON (keymap, macros, lighting, HE profiles…)."""
    info = dev.info()
    hp = dev.he_profiles_info()
    count, macros = dev.read_macros_raw()
    data = {
        'device': f'{VID:04x}:{dev.pid:04x}', 'name': dev.name, 'time': time.strftime('%F %T'),
        'info': info.__dict__,
        'keymap': dev.read_keymap(),
        'macros': {'count': count, 'buffer': macros.hex()},
        'via_lighting': dev.read_via_lighting(),
        'indicators': dev.read_indicators(),
        'per_key_type': dev.read_per_key_type(),
        'per_key_colors': [list(c) for c in dev.read_per_key_colors()],
        'led_index_map': dev.read_led_index_map(),
        'mixed': dev.read_mixed(),
        'he_profiles_info': hp,
        'he_profiles': [dev.read_he_profile_raw(i, hp['size']).hex() for i in range(hp['count'])],
        'he_misc': dev.read_he_misc(),
        'calibration': dev.read_calibration(),
        'misc': dev.read_misc(),
    }
    if out_path is None:
        out_path = os.path.join(BACKUP_DIR, f'k10he_{time.strftime("%Y%m%d_%H%M%S")}.json')
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, 'w') as fh:
        json.dump(data, fh, indent=1)
    return out_path


def restore(dev: Keychron, path: str, only_via: bool = False) -> list[str]:
    """Write back what differs from a full_backup() file: key map, macros, lighting, per-key colours.
    HE profiles and calibration are not restorable this way (the firmware has no raw write for them).
    only_via: just the key map and macros – a firmware built on another day resets those two (QMK keeps a VIA
    "magic" derived from the build date), everything else survives a flash."""
    data = json.load(open(path, encoding='utf-8'))
    done = []
    if only_via:
        data = {k: data[k] for k in ('keymap', 'macros') if k in data}
    if data.get('keymap') and dev.read_keymap() != data['keymap']:
        dev.write_keymap(data['keymap'])
        done.append(_('mapa kláves'))
    if data.get('macros'):
        buf = bytes.fromhex(data['macros']['buffer'])
        if dev.read_macros_raw()[1].rstrip(b'\0') != buf.rstrip(b'\0'):
            dev.write_macros_raw(buf)
            done.append(_('makra'))
    if data.get('per_key_colors'):
        colors = [tuple(c) for c in data['per_key_colors']]
        if dev.read_per_key_colors() != colors:
            dev.write_per_key_colors(colors)
            done.append(_('barvy kláves'))
    if data.get('via_lighting'):
        want, cur = data['via_lighting'], dev.read_via_lighting()
        if want != cur:
            dev.set_via_lighting(**want)
            done.append(_('podsvícení'))
    return done
