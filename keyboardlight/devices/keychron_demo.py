"""Keychron K10 HE demo: a keyboard that lives only in memory, for trying the Keychron page without the keyboard.

Behaves like the K10 HE with the KeyBoardLight firmware: every setting can be changed and is kept until the app
closes; nothing is sent anywhere. What only makes sense on real hardware (calibration, backup, restore, flashing)
raises KeychronError, which the page shows in the status bar."""
from __future__ import annotations

import copy
import json
import math
import os
import time

from keyboardlight.devices import keychron_layout as L
from keyboardlight.devices.keychron import Keychron, KeychronError, KeychronInfo
from keyboardlight.i18n import _

_DATA = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'resources', 'keychron_k10he_demo.json')
OKMC, SOCD = 20, 20


def _cfg(mode=0, act=0, sens=0, rls=0, adv=0, adv_data=0) -> dict:
    return {'mode': mode, 'act': act, 'sens': sens, 'rls': rls, 'adv': adv, 'adv_data': adv_data}


def _profile(name: str, glob: dict) -> dict:
    return {'global': glob, 'keys': [[_cfg() for _c in range(L.COLS)] for _r in range(L.ROWS)],
            'okmc': [{'shallow_act': 0, 'shallow_deact': 0, 'deep_act': 0, 'deep_deact': 0, 'keycodes': [0] * 4,
                      'actions': [{s: 0 for s in Keychron.DKS_STAGES} for _i in range(4)]} for _i in range(OKMC)],
            'socd': [{'k1': (0, 0), 'k2': (0, 0), 'type': 0} for _i in range(SOCD)], 'name': name}


def _rc(label: str) -> tuple[int, int]:
    led = next(k.slot for k in L.KEYS if k.label == label)
    return L.MATRIX_OF_LED[led]


class DemoKeychron(Keychron):
    def __init__(self):            # no device file – Keychron.__init__ is not called on purpose
        data = json.load(open(_DATA))
        self.path, self.pid, self.how, self.tunnel, self.fd = _('demo'), 0x0EA0, 'usb', False, None
        self.name, self.layout, self.rows, self.cols = 'Keychron K10 HE', 'ansi', L.ROWS, L.COLS
        self._keymap = data['keymap']
        self._macros = bytes(data['macro_buffer_size'])
        self._tables = [[tuple(c) for c in data['colors_keychron']], [tuple(c) for c in data['colors_fingers']]]
        self._set = 1
        self._light = {'brightness': 200, 'effect': L.EFFECT_PER_KEY, 'speed': 128, 'hue': 0, 'sat': 255}
        self._settings = {'os_leds': False, 'lock_leds': True, 'caps_tint': True, 'num_tint': True, 'slot_key': True,
                          'os_leds_brief': True, 'caps_hsv': (21, 255, 160), 'num_hsv': (0, 255, 255),
                          'active_slot': 2}
        self._slots = [{'used': True, 'on': False, 'mode': 1, 'hsv': (0, 0, 128), 'speed': 128, 'set': 0, 'pk_type': 0},
                       {'used': True, 'on': True, 'mode': 1, 'hsv': (0, 255, 60), 'speed': 128, 'set': 0, 'pk_type': 0},
                       {'used': True, 'on': True, 'mode': L.EFFECT_PER_KEY, 'hsv': (0, 0, 200), 'speed': 128, 'set': 1,
                        'pk_type': 0}]
        typing = _profile(_('Psaní'), _cfg(1, 20, 4, 4))
        game = _profile(_('Hry'), _cfg(1, 12, 3, 3))
        for label in 'WASD':                                   # rapid trigger on WASD
            r, c = _rc(label)
            game['keys'][r][c] = _cfg(2, 5, 2, 2)
        game['socd'][0] = {'k1': _rc('A'), 'k2': _rc('D'), 'type': 3}     # A + D: the last pressed wins
        self._he = [typing, game, _profile('', _cfg(1, 20, 4, 4))]
        self._he_current = 0
        self._gc_mode = 0
        self._curve = [(0, 0), (10, 31), (30, 95), (40, 127)]
        self._lpm = (300, 1800)
        self._t0 = time.monotonic()

    def close(self):
        pass

    def xfer(self, payload, timeout: float = 1.0) -> bytes:
        raise KeychronError(_('Demo – klávesnice není připojená'))

    @staticmethod
    def _hardware_only(*_a, **_kw):
        raise KeychronError(_('Demo – tohle jde jen s připojenou klávesnicí'))

    # ---- info
    def info(self) -> KeychronInfo:
        return KeychronInfo(name=self.name, pid=self.pid, firmware=_('demo'), via_protocol=12, kc_protocol=2,
                            features=0x39F, misc_features=0xD3)

    def kbl_info(self) -> dict:
        return {'version': 2, 'slots': len(self._slots), 'caps': 0xFF, 'extra_sets': 1, 'current_set': self._set}

    def battery(self):
        return None

    def default_layer(self) -> int:
        return 2                                                # Windows (switch on the side)

    def layer_count(self) -> int:
        return len(self._keymap)

    def led_count(self) -> int:
        return len(L.KEYS)

    # ---- key map, macros
    def read_keymap(self):
        return copy.deepcopy(self._keymap)

    def set_keycode(self, layer: int, row: int, col: int, kc: int) -> None:
        self._keymap[layer][row][col] = kc

    def write_keymap(self, keymap) -> None:
        self._keymap = [[list(r) for r in layer] for layer in keymap]

    def read_macros_raw(self):
        return 16, self._macros

    def write_macros_raw(self, buf: bytes) -> None:
        self._macros = bytes(buf)[:len(self._macros)].ljust(len(self._macros), b'\0')

    # ---- lighting
    def read_via_lighting(self) -> dict:
        return dict(self._light)

    def set_via_lighting(self, brightness=None, effect=None, speed=None, hue=None, sat=None, save=True) -> None:
        for k, v in (('brightness', brightness), ('effect', effect), ('speed', speed), ('hue', hue), ('sat', sat)):
            if v is not None:
                self._light[k] = v

    def read_per_key_colors(self):
        return list(self._tables[self._set])

    def write_per_key_colors(self, colors, save=True) -> None:
        self._tables[self._set] = [tuple(int(x) & 0xFF for x in c) for c in colors]

    def read_color_set(self, table: int):
        return list(self._tables[table])

    def write_color_set(self, table: int, colors) -> None:
        self._tables[table] = [tuple(c) for c in colors]

    def save_rgb(self) -> None:
        pass

    # ---- KeyBoardLight settings and modes
    def kbl_settings(self) -> dict:
        return dict(self._settings)

    def set_kbl_settings(self, **changes) -> dict:
        self._settings.update({k: tuple(v) if isinstance(v, list) else v for k, v in changes.items()})
        return self.kbl_settings()

    def kbl_slot(self, i: int) -> dict:
        return dict(self._slots[i])

    def set_kbl_slot(self, i: int, slot: dict) -> None:
        self._slots[i] = {**slot, 'used': bool(slot['used']), 'on': bool(slot['on'])}

    def capture_slot(self, i: int) -> None:
        li = self._light
        self._slots[i].update(used=True, on=li['effect'] != L.EFFECT_OFF, mode=li['effect'] or self._slots[i]['mode'],
                              hsv=(li['hue'], li['sat'], li['brightness']), speed=li['speed'], set=self._set)

    def activate_slot(self, i: int) -> None:
        s = self._slots[i]
        self._set = s['set']
        h, sat, v = s['hsv']
        self._light.update(effect=s['mode'] if s['on'] else L.EFFECT_OFF, hue=h, sat=sat, brightness=v,
                           speed=s['speed'])
        self._settings['active_slot'] = i

    def active_slot(self) -> tuple[int, int]:
        return self._settings['active_slot'], self._set

    def reset_finger_colors(self, table: int = 1) -> None:
        self._tables[table] = [tuple(c) for c in json.load(open(_DATA))['colors_fingers']]

    def overlay(self, leds, hsv=(0, 255, 255), timeout_s: float = 5.0, blink=False, append=False) -> None:
        pass

    def overlay_clear(self) -> None:
        pass

    def yes_key(self) -> int:
        return 0

    def set_yes_key(self, led: int) -> None:
        pass

    # ---- Hall-effect switches
    def he_profiles_info(self) -> dict:
        return {'current': self._he_current, 'count': len(self._he), 'size': 980, 'okmc': OKMC, 'socd': SOCD}

    def he_profile(self, index: int) -> dict:
        return copy.deepcopy(self._he[index])

    def select_he_profile(self, index: int) -> None:
        self._he_current = index

    def set_he_travel(self, profile: int, mode: int, act: int, sens: int, rls: int, keys=None) -> None:
        vals = {'mode': mode, 'act': act, 'sens': sens, 'rls': rls}
        if keys is None:
            if mode == 0:
                raise KeychronError(_('nastavení spínačů odmítnuto'))
            self._he[profile]['global'].update(vals)
        for r, c in keys or ():
            self._he[profile]['keys'][r][c].update(vals)

    def set_he_advance(self, profile: int, mode: int, row: int, col: int, index: int = 0, extra=()) -> None:
        key = self._he[profile]['keys'][row][col]
        if mode == self.ADV_CLEAR:
            key.update(adv=0, adv_data=0)
        elif mode == self.ADV_OKMC and index < OKMC:
            d = list(extra)
            kcs = [d[4 + 2 * i] | d[5 + 2 * i] << 8 for i in range(4)]
            acts = [{'shallow_act': d[12 + 2 * i] & 0xF, 'shallow_deact': d[12 + 2 * i] >> 4,
                     'deep_act': d[13 + 2 * i] & 0xF, 'deep_deact': d[13 + 2 * i] >> 4} for i in range(4)]
            self._he[profile]['okmc'][index] = {'shallow_act': d[0], 'shallow_deact': d[1], 'deep_act': d[2],
                                                'deep_deact': d[3], 'keycodes': kcs, 'actions': acts}
            key.update(adv=3, adv_data=index)
        elif mode == self.ADV_GAMEPAD and index < 45 and index != 12:
            key.update(adv=4, adv_data=index)
        elif mode == self.ADV_TOGGLE:
            key.update(adv=5, adv_data=0)
        else:
            raise KeychronError(_('nastavení pokročilého režimu odmítnuto'))

    def set_he_socd(self, profile: int, index: int, k1=(0, 0), k2=(0, 0), kind: int = 0) -> None:
        self._he[profile]['socd'][index] = ({'k1': tuple(k1), 'k2': tuple(k2), 'type': kind} if kind else
                                            {'k1': (0, 0), 'k2': (0, 0), 'type': 0})

    def set_he_profile_name(self, index: int, name) -> None:
        if isinstance(name, bytes):
            name = name.decode('utf-8', 'ignore')
        self._he[index]['name'] = name.encode('utf-8')[:28].decode('utf-8', 'ignore')

    def save_he_profile(self, index: int) -> None:
        pass

    def reset_he_profile(self, index: int) -> None:
        self._he[index] = _profile(self._he[index]['name'], _cfg(1, 20, 4, 4))

    def gamepad_curve(self):
        return list(self._curve)

    def set_gamepad_curve(self, points) -> None:
        pts = [(int(x), int(y)) for x, y in points]
        if len(pts) != 4 or any(b[0] < a[0] for a, b in zip(pts, pts[1:])) or \
                any(not 0 <= x <= 40 or not 0 <= y <= 127 for x, y in pts):
            raise KeychronError(_('neplatná křivka'))
        self._curve = pts

    def game_controller_mode(self) -> int:
        return self._gc_mode

    def set_game_controller_mode(self, mode: int) -> None:
        self._gc_mode = mode

    def travel_row(self, row: int) -> list[float]:
        """Somebody playing: W, A, S, D go down and up one after another, Space now and then."""
        t = time.monotonic() - self._t0
        out = [0.0] * self.cols
        for i, label in enumerate('WASD'):
            r, c = _rc(label)
            if r == row:
                out[c] = round(max(0.0, 4.0 * math.sin(t * 2.2 - i * 1.3)), 2)
        r, c = _rc('')                                          # space bar
        if r == row:
            out[c] = round(max(0.0, 4.0 * math.sin(t * 0.9) - 2.0) * 2, 2)
        return out

    def realtime_travel(self, row: int, col: int) -> tuple[float, bool]:
        t = self.travel_row(row)[col]
        return t, t >= 2.0

    def wireless_lpm(self) -> tuple[int, int]:
        return self._lpm

    def set_wireless_lpm(self, backlight_s: int, sleep_s: int) -> None:
        if backlight_s < 5 or sleep_s < 60:
            raise KeychronError(_('příliš krátký čas (podsvícení nejméně 5 s, uspání nejméně 1 min)'))
        self._lpm = (backlight_s, sleep_s)

    # only real hardware
    set_calibration = calibration_state = jump_to_bootloader = _hardware_only
    read_calibration = read_he_profile_raw = read_led_index_map = read_mixed = read_misc = _hardware_only
