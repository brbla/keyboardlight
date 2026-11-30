"""VIA / QMK dynamic macros <-> the app's macro model (shared with the Odyssey macro editor).

QMK buffer (quantum/dynamic_keymap.c, send_string): macros separated by 0x00; inside a macro
  01 01 kc = tap, 01 02 kc = press, 01 03 kc = release (kc = basic keycode = HID usage),
  01 04 <ascii digits> '|' = delay in ms; any other byte is typed as an ASCII character.
The last byte of the buffer must be 0, otherwise QMK refuses to play macros.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict

from keyboardlight.devices.odyssey_layout import MODIFIERS
from keyboardlight.devices.odyssey_macros import TYPE_KEY, TYPE_MODS, Macro, MacroEvent

STORE = os.path.expanduser('~/.config/keyboardlight/keychron_macros.json')
COUNT = 16
MOD_HID = {bit: 0xE0 + i for i, (bit, _n) in enumerate(MODIFIERS)}     # L Ctrl .. R GUI
HID_MOD = {v: k for k, v in MOD_HID.items()}
DEFAULT_GAP = 0   # ms the firmware waits between actions by itself (DYNAMIC_KEYMAP_MACRO_DELAY)


def _event_bytes(e: MacroEvent) -> bytes:
    if e.type == TYPE_KEY:
        codes = [e.code]
    elif e.type == TYPE_MODS:
        codes = [MOD_HID[b] for b in MOD_HID if e.code & b]
    else:
        return b''                                    # mouse etc. – not supported by QMK macros
    out = b''.join(bytes([1, 2 if e.down else 3, c & 0xFF]) for c in codes)
    if e.delay > DEFAULT_GAP:
        out += b'\x01\x04' + str(int(e.delay)).encode() + b'|'
    return out


def encode(macros: list[Macro], size: int | None = None) -> bytes:
    buf = b''.join(b''.join(_event_bytes(e) for e in m.events) + b'\0' for m in macros[:COUNT])
    if size is not None:
        if len(buf) > size:
            raise ValueError(f'macros need {len(buf)} B, the keyboard has {size} B')
        buf = buf.ljust(size, b'\0')
    return buf


def decode(buf: bytes, names: list[str] | None = None) -> list[Macro]:
    """Macros found in the buffer (trailing empty ones dropped). Typed ASCII text becomes key events is not
    reconstructed – such bytes are kept as taps of the matching key where possible."""
    from keyboardlight.devices.odyssey_macros import layout_table
    table = layout_table('us')
    parts = bytes(buf).split(b'\0')[:COUNT]
    macros: list[Macro] = []
    for idx, part in enumerate(parts):
        evs: list[MacroEvent] = []
        i = 0
        while i < len(part):
            b = part[i]
            if b == 1 and i + 1 < len(part):
                op = part[i + 1]
                if op in (1, 2, 3) and i + 2 < len(part):
                    kc = part[i + 2]
                    downs = [True, False] if op == 1 else [op == 2]
                    for d in downs:
                        if kc in HID_MOD:
                            evs.append(MacroEvent(TYPE_MODS, HID_MOD[kc], d, 0))
                        else:
                            evs.append(MacroEvent(TYPE_KEY, kc, d, 0))
                    i += 3
                    continue
                if op == 4:
                    end = part.find(b'|', i + 2)
                    if end < 0:
                        break
                    ms = int(part[i + 2:end] or b'0')
                    if evs:
                        evs[-1].delay = ms
                    i = end + 1
                    continue
                i += 2
                continue
            ch = chr(b)
            if ch in table:
                code, mods = table[ch]
                if mods:
                    evs.append(MacroEvent(TYPE_MODS, mods, True, 0))
                evs += [MacroEvent(TYPE_KEY, code, True, 0), MacroEvent(TYPE_KEY, code, False, 0)]
                if mods:
                    evs.append(MacroEvent(TYPE_MODS, mods, False, 0))
            i += 1
        name = names[idx] if names and idx < len(names) else f'Makro {idx + 1}'
        macros.append(Macro(name, evs))
    while macros and not macros[-1].events:
        macros.pop()
    return macros


def load() -> list[Macro]:
    try:
        data = json.load(open(STORE, encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [Macro(m['name'], [MacroEvent(**e) for e in m['events']]) for m in data.get('macros', [])]


def save(macros: list[Macro]) -> None:
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with open(STORE + '.tmp', 'w', encoding='utf-8') as f:
        json.dump({'macros': [{'name': m.name, 'events': [asdict(e) for e in m.events]} for m in macros]},
                  f, ensure_ascii=False, indent=1)
    os.replace(STORE + '.tmp', STORE)
