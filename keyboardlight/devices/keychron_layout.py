"""Keychron K10 HE ANSI layout – generated from keyboards/keychron/k10_he/ansi/keyboard.json (Keychron QMK,
branch 2025q3) and the LED map read from the keyboard (0xA8 0x06). Slot = LED index (0..103).

Labels show the Windows base layer (default keymap); the real keymap is read from the keyboard at runtime.
"""
from __future__ import annotations

from keyboardlight.devices.odyssey_layout import Key
from keyboardlight.i18n import _

ROWS, COLS = 6, 21
KEYS: list[Key] = [
    Key(0, 'Esc', 0, 0, 1, h=1),  # matrix 0,0
    Key(1, 'F1', 2, 0, 1, h=1),  # matrix 0,2
    Key(2, 'F2', 3, 0, 1, h=1),  # matrix 0,3
    Key(3, 'F3', 4, 0, 1, h=1),  # matrix 0,4
    Key(4, 'F4', 5, 0, 1, h=1),  # matrix 0,5
    Key(5, 'F5', 6.5, 0, 1, h=1),  # matrix 0,6
    Key(6, 'F6', 7.5, 0, 1, h=1),  # matrix 0,7
    Key(7, 'F7', 8.5, 0, 1, h=1),  # matrix 0,8
    Key(8, 'F8', 9.5, 0, 1, h=1),  # matrix 0,9
    Key(9, 'F9', 11, 0, 1, h=1),  # matrix 0,10
    Key(10, 'F10', 12, 0, 1, h=1),  # matrix 0,11
    Key(11, 'F11', 13, 0, 1, h=1),  # matrix 0,12
    Key(12, 'F12', 14, 0, 1, h=1),  # matrix 0,13
    Key(13, 'PrtSc', 15.25, 0, 1, h=1),  # matrix 0,14
    Key(14, '◆', 16.25, 0, 1, h=1),  # matrix 0,15
    Key(15, '☀', 17.25, 0, 1, h=1),  # matrix 0,16
    Key(16, '`', 0, 1.25, 1, h=1),  # matrix 1,0
    Key(17, '1', 1, 1.25, 1, h=1),  # matrix 1,1
    Key(18, '2', 2, 1.25, 1, h=1),  # matrix 1,2
    Key(19, '3', 3, 1.25, 1, h=1),  # matrix 1,3
    Key(20, '4', 4, 1.25, 1, h=1),  # matrix 1,4
    Key(21, '5', 5, 1.25, 1, h=1),  # matrix 1,5
    Key(22, '6', 6, 1.25, 1, h=1),  # matrix 1,6
    Key(23, '7', 7, 1.25, 1, h=1),  # matrix 1,7
    Key(24, '8', 8, 1.25, 1, h=1),  # matrix 1,8
    Key(25, '9', 9, 1.25, 1, h=1),  # matrix 1,9
    Key(26, '0', 10, 1.25, 1, h=1),  # matrix 1,10
    Key(27, '-', 11, 1.25, 1, h=1),  # matrix 1,11
    Key(28, '=', 12, 1.25, 1, h=1),  # matrix 1,12
    Key(29, 'Bksp', 13, 1.25, 2, h=1),  # matrix 1,13
    Key(30, 'Ins', 15.25, 1.25, 1, h=1),  # matrix 1,14
    Key(31, 'Home', 16.25, 1.25, 1, h=1),  # matrix 1,15
    Key(32, 'PgUp', 17.25, 1.25, 1, h=1),  # matrix 1,16
    Key(33, 'Num', 18.5, 1.25, 1, h=1),  # matrix 1,17
    Key(34, '/', 19.5, 1.25, 1, h=1),  # matrix 1,18
    Key(35, '*', 20.5, 1.25, 1, h=1),  # matrix 1,19
    Key(36, '-', 21.5, 1.25, 1, h=1),  # matrix 1,20
    Key(37, 'Tab', 0, 2.25, 1.5, h=1),  # matrix 2,0
    Key(38, 'Q', 1.5, 2.25, 1, h=1),  # matrix 2,1
    Key(39, 'W', 2.5, 2.25, 1, h=1),  # matrix 2,2
    Key(40, 'E', 3.5, 2.25, 1, h=1),  # matrix 2,3
    Key(41, 'R', 4.5, 2.25, 1, h=1),  # matrix 2,4
    Key(42, 'T', 5.5, 2.25, 1, h=1),  # matrix 2,5
    Key(43, 'Y', 6.5, 2.25, 1, h=1),  # matrix 2,6
    Key(44, 'U', 7.5, 2.25, 1, h=1),  # matrix 2,7
    Key(45, 'I', 8.5, 2.25, 1, h=1),  # matrix 2,8
    Key(46, 'O', 9.5, 2.25, 1, h=1),  # matrix 2,9
    Key(47, 'P', 10.5, 2.25, 1, h=1),  # matrix 2,10
    Key(48, '[', 11.5, 2.25, 1, h=1),  # matrix 2,11
    Key(49, ']', 12.5, 2.25, 1, h=1),  # matrix 2,12
    Key(50, '\\', 13.5, 2.25, 1.5, h=1),  # matrix 2,13
    Key(51, 'Del', 15.25, 2.25, 1, h=1),  # matrix 2,14
    Key(52, 'End', 16.25, 2.25, 1, h=1),  # matrix 2,15
    Key(53, 'PgDn', 17.25, 2.25, 1, h=1),  # matrix 2,16
    Key(54, '7', 18.5, 2.25, 1, h=1),  # matrix 2,17
    Key(55, '8', 19.5, 2.25, 1, h=1),  # matrix 2,18
    Key(56, '9', 20.5, 2.25, 1, h=1),  # matrix 2,19
    Key(57, '+', 21.5, 2.25, 1, h=2),  # matrix 2,20
    Key(58, 'Caps', 0, 3.25, 1.75, h=1),  # matrix 3,0
    Key(59, 'A', 1.75, 3.25, 1, h=1),  # matrix 3,1
    Key(60, 'S', 2.75, 3.25, 1, h=1),  # matrix 3,2
    Key(61, 'D', 3.75, 3.25, 1, h=1),  # matrix 3,3
    Key(62, 'F', 4.75, 3.25, 1, h=1),  # matrix 3,4
    Key(63, 'G', 5.75, 3.25, 1, h=1),  # matrix 3,5
    Key(64, 'H', 6.75, 3.25, 1, h=1),  # matrix 3,6
    Key(65, 'J', 7.75, 3.25, 1, h=1),  # matrix 3,7
    Key(66, 'K', 8.75, 3.25, 1, h=1),  # matrix 3,8
    Key(67, 'L', 9.75, 3.25, 1, h=1),  # matrix 3,9
    Key(68, ';', 10.75, 3.25, 1, h=1),  # matrix 3,10
    Key(69, "'", 11.75, 3.25, 1, h=1),  # matrix 3,11
    Key(70, 'Enter', 12.75, 3.25, 2.25, h=1),  # matrix 3,12
    Key(71, '4', 18.5, 3.25, 1, h=1),  # matrix 3,17
    Key(72, '5', 19.5, 3.25, 1, h=1),  # matrix 3,18
    Key(73, '6', 20.5, 3.25, 1, h=1),  # matrix 3,19
    Key(74, 'Shift', 0, 4.25, 2.25, h=1),  # matrix 4,0
    Key(75, 'Z', 2.25, 4.25, 1, h=1),  # matrix 4,2
    Key(76, 'X', 3.25, 4.25, 1, h=1),  # matrix 4,3
    Key(77, 'C', 4.25, 4.25, 1, h=1),  # matrix 4,4
    Key(78, 'V', 5.25, 4.25, 1, h=1),  # matrix 4,5
    Key(79, 'B', 6.25, 4.25, 1, h=1),  # matrix 4,6
    Key(80, 'N', 7.25, 4.25, 1, h=1),  # matrix 4,7
    Key(81, 'M', 8.25, 4.25, 1, h=1),  # matrix 4,8
    Key(82, ',', 9.25, 4.25, 1, h=1),  # matrix 4,9
    Key(83, '.', 10.25, 4.25, 1, h=1),  # matrix 4,10
    Key(84, '/', 11.25, 4.25, 1, h=1),  # matrix 4,11
    Key(85, 'Shift', 12.25, 4.25, 2.75, h=1),  # matrix 4,12
    Key(86, '↑', 16.25, 4.25, 1, h=1),  # matrix 4,15
    Key(87, '1', 18.5, 4.25, 1, h=1),  # matrix 4,17
    Key(88, '2', 19.5, 4.25, 1, h=1),  # matrix 4,18
    Key(89, '3', 20.5, 4.25, 1, h=1),  # matrix 4,19
    Key(90, 'Enter', 21.5, 4.25, 1, h=2),  # matrix 4,20
    Key(91, 'Ctrl', 0, 5.25, 1.25, h=1),  # matrix 5,0
    Key(92, 'Win', 1.25, 5.25, 1.25, h=1),  # matrix 5,1
    Key(93, 'Alt', 2.5, 5.25, 1.25, h=1),  # matrix 5,2
    Key(94, '', 3.75, 5.25, 6.25, h=1),  # matrix 5,6
    Key(95, 'Alt', 10, 5.25, 1.25, h=1),  # matrix 5,10
    Key(96, 'Win', 11.25, 5.25, 1.25, h=1),  # matrix 5,11
    Key(97, 'Fn', 12.5, 5.25, 1.25, h=1),  # matrix 5,12
    Key(98, 'Ctrl', 13.75, 5.25, 1.25, h=1),  # matrix 5,13
    Key(99, '←', 15.25, 5.25, 1, h=1),  # matrix 5,14
    Key(100, '↓', 16.25, 5.25, 1, h=1),  # matrix 5,15
    Key(101, '→', 17.25, 5.25, 1, h=1),  # matrix 5,16
    Key(102, '0', 18.5, 5.25, 2, h=1),  # matrix 5,17
    Key(103, '.', 20.5, 5.25, 1, h=1),  # matrix 5,19
]
KEY_BY_SLOT = {k.slot: k for k in KEYS}
WIDTH_U, HEIGHT_U = 22.5, 6.25

# matrix [row][col] -> LED index (0xFF = no key)
LED_MAP: list[list[int]] = [[0, 255, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 255, 255, 255, 255], [16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36], [37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56, 57], [58, 59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 69, 70, 255, 255, 255, 255, 71, 72, 73, 255], [74, 255, 75, 76, 77, 78, 79, 80, 81, 82, 83, 84, 85, 255, 255, 86, 255, 87, 88, 89, 90], [91, 92, 93, 255, 255, 255, 94, 255, 255, 255, 95, 96, 97, 98, 99, 100, 101, 102, 255, 103, 255]]
MATRIX_OF_LED = {led: (r, c) for r, row in enumerate(LED_MAP) for c, led in enumerate(row) if led != 0xFF}

# lighting effects: VIA channel 3 effect value = rgb_matrix mode id of this build (0 = off)
EFFECT_OFF, EFFECT_SOLID, EFFECT_PER_KEY, EFFECT_MIXED = 0, 1, 23, 24
EFFECTS: list[tuple[int, str]] = [
    (0, _('Zhasnuto')), (1, _('Jedna barva')), (2, _('Dýchání')), (3, _('Spirála')), (4, _('Duhový cyklus')),
    (5, _('Duha zleva doprava')), (6, _('Duha shora dolů')), (7, _('Duhová šipka')), (8, _('Duha ze středu ven')),
    (9, _('Duha ze středu – dvojitá')), (10, _('Větrník')), (11, _('Duhová spirála')), (12, _('Dvojitý maják')),
    (13, _('Duhový maják')), (14, _('Barevné kapky')), (15, _('Pixelový déšť')), (16, _('Tepelná mapa psaní')),
    (17, _('Digitální déšť')), (18, _('Reakce na stisk')), (19, _('Reakce – široká')), (20, _('Reakce – kříž')),
    (21, _('Vlnky (duha)')), (22, _('Vlnky')), (EFFECT_PER_KEY, _('Vlastní barvy kláves')),
    (EFFECT_MIXED, _('Mix efektů po zónách')),
]
NO_SPEED = {0, 1, 23}
NO_COLOR = {0, 4, 5, 6, 7, 8, 9, 10, 11, 13, 16, 17, 21, 23, 24}

# short key-cap labels for QMK keycodes (basic keycodes = HID usages)
_SHORT = {0x28: 'Enter', 0x29: 'Esc', 0x2A: 'Bksp', 0x2B: 'Tab', 0x2C: '', 0x2D: '-', 0x2E: '=', 0x2F: '[', 0x30: ']',
          0x31: '\\', 0x32: '#', 0x33: ';', 0x34: "'", 0x35: '`', 0x36: ',', 0x37: '.', 0x38: '/', 0x39: 'Caps',
          0x46: 'PrtSc', 0x47: 'ScrLk', 0x48: 'Pause', 0x49: 'Ins', 0x4A: 'Home', 0x4B: 'PgUp', 0x4C: 'Del',
          0x4D: 'End', 0x4E: 'PgDn', 0x4F: '→', 0x50: '←', 0x51: '↓', 0x52: '↑', 0x53: 'Num', 0x54: '/', 0x55: '*',
          0x56: '-', 0x57: '+', 0x58: 'Enter', 0x62: '0', 0x63: '.', 0x64: '\\', 0x65: 'Menu',
          0xE0: 'Ctrl', 0xE1: 'Shift', 0xE2: 'Alt', 0xE3: 'Win', 0xE4: 'Ctrl', 0xE5: 'Shift', 0xE6: 'Alt', 0xE7: 'Win',
          0xA8: 'Mute', 0xA9: 'Vol+', 0xAA: 'Vol-', 0xAB: '⏭', 0xAC: '⏮', 0xAE: '⏯', 0xBD: '☼+', 0xBE: '☼-'}
_SHORT.update({0x04 + i: chr(65 + i) for i in range(26)})
_SHORT.update({0x1E + i: str((i + 1) % 10) for i in range(10)})
_SHORT.update({0x3A + i: f'F{i + 1}' for i in range(12)})
_SHORT.update({0x59 + i: str(i + 1) for i in range(9)})


def keycode_label(kc: int) -> str | None:
    """Label for a QMK keycode, None when we have no good short name (keep the static one)."""
    if kc in _SHORT:
        return _SHORT[kc]
    if 0x5220 <= kc <= 0x523F:          # MO(n)
        return 'Fn'
    if 0x7800 <= kc <= 0x78FF:          # lighting keycodes
        return '☀'
    return None
