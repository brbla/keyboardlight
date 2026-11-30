import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from keyboardlight.devices import keychron_layout as L
from keyboardlight.devices import keychron_macros as km
from keyboardlight.devices.keychron import parse_he_profile
from keyboardlight.devices.odyssey_macros import TYPE_KEY, TYPE_MODS, Macro, MacroEvent


def _cfg(mode, act, sens, rls, adv=0, data=0) -> bytes:
    v = mode | act << 2 | sens << 8 | rls << 14 | adv << 20 | data << 24
    return v.to_bytes(4, 'little')


def test_parse_he_profile():
    rows, cols = 6, 21
    raw = bytearray(980)
    raw[0:4] = _cfg(2, 20, 4, 4)
    off = 4 + (2 * cols + 1) * 4                       # row 2, col 1 (Q)
    raw[off:off + 4] = _cfg(1, 15, 0, 0, adv=5)
    socd = 4 + rows * cols * 4 + 20 * 19
    raw[socd:socd + 3] = bytes([3 | 1 << 3, 3 | 3 << 3, 3])   # (3,1) + (3,3), last keystroke
    name = socd + 20 * 3
    raw[name:name + 4] = b'Hra\0'
    p = parse_he_profile(bytes(raw), rows, cols)
    assert p['global'] == {'mode': 2, 'act': 20, 'sens': 4, 'rls': 4, 'adv': 0, 'adv_data': 0}
    assert p['keys'][2][1]['act'] == 15 and p['keys'][2][1]['adv'] == 5
    assert p['socd'][0] == {'k1': (3, 1), 'k2': (3, 3), 'type': 3}
    assert p['name'] == 'Hra'


def test_via_macro_roundtrip():
    macros = [Macro('a', [MacroEvent(TYPE_MODS, 0x02, True, 0), MacroEvent(TYPE_KEY, 0x04, True, 0),
                          MacroEvent(TYPE_KEY, 0x04, False, 0), MacroEvent(TYPE_MODS, 0x02, False, 250)]),
              Macro('b', [MacroEvent(TYPE_KEY, 0x28, True, 0), MacroEvent(TYPE_KEY, 0x28, False, 0)])]
    buf = km.encode(macros, 64)
    assert len(buf) == 64 and buf[-1] == 0
    assert buf.startswith(b'\x01\x02\xe1\x01\x02\x04\x01\x03\x04\x01\x03\xe1\x01\x04250|\x00')
    back = km.decode(buf, ['a', 'b'])
    assert km.encode(back, 64) == buf


def test_macro_buffer_too_small():
    import pytest
    with pytest.raises(ValueError):
        km.encode([Macro('x', [MacroEvent(TYPE_KEY, 4, True, 0)] * 30)], 20)


def test_layout_and_labels():
    assert len(L.KEYS) == 104 and len(L.MATRIX_OF_LED) == 104
    assert L.keycode_label(0x04) == 'A' and L.keycode_label(0x5223) == 'Fn'
    from keyboardlight.gui.keychron_page import keycode_name, keycode_short
    assert keycode_short(0x7701) == 'M2' and keycode_short(0x0001) == '▽'
    assert keycode_name(0x7700, ['Pozdrav']) == 'Makro 1: Pozdrav'


def test_terminal_question_detection():
    from keyboardlight.term_watch import detect
    assert detect(':: Pokračovat v instalaci? [A/n] ') == ('letters', [('A', 'yes'), ('n', 'no')])
    assert detect('Remove? [y/N]: ') == ('letters', [('y', 'yes'), ('N', 'no')])
    assert detect('continue connecting (yes/no/[fingerprint])? ')[0] == 'yesno'
    assert detect('[sudo] heslo pro x: ') is None          # password prompts: lighting stays untouched
    assert detect('Opravdu smazat (ano/ne)? ') == ('anone', [('a', 'yes'), ('n', 'no')])
    assert detect('Pokračovat [Ano/Ne]: ')[0] == 'anone'
    assert detect('\x1b[1m:: Replace foo? [Y/n] \x1b[0m')[1][0] == ('Y', 'yes')
    assert detect('downloading 50% [####]') is None


def test_dks_packet_matches_profile_layout():
    """set_dks sends what profile_set_adv_mode() copies into okmc_config_t; parse_he_profile reads it back."""
    from keyboardlight.devices.keychron import Keychron
    sent = []
    dev = Keychron.__new__(Keychron)
    dev.xfer = lambda data, **kw: (sent.append(bytes(data)), bytes(32))[1]
    acts = [{'shallow_act': Keychron.DKS_PRESS, 'deep_deact': Keychron.DKS_RELEASE},
            {'deep_act': Keychron.DKS_TAP, 'shallow_deact': Keychron.DKS_REPRESS}]
    dev.set_dks(1, 3, 2, 5, 15, 35, [0x04, 0xE1], acts)
    pkt = sent[0]
    assert pkt[:7] == bytes([0xA9, 0x15, 1, Keychron.ADV_OKMC, 3, 2, 5])
    data = pkt[2:]                                     # firmware's data[] starts after group/sub
    assert list(data[5:9]) == [15, 15, 35, 35]
    okmc = bytearray(19)
    t = data[5] | data[6] << 6 | data[7] << 12 | data[8] << 18
    okmc[0:3] = t.to_bytes(3, 'little')
    okmc[3:19] = data[9:25]
    rows, cols = 6, 21
    raw = bytearray(980)
    p = 4 + rows * cols * 4
    raw[p:p + 19] = okmc
    o = parse_he_profile(bytes(raw), rows, cols)['okmc'][0]
    assert o['keycodes'] == [0x04, 0xE1, 0, 0]
    assert (o['shallow_act'], o['deep_act']) == (15, 35)
    assert o['actions'][0]['shallow_act'] == Keychron.DKS_PRESS and o['actions'][0]['deep_deact'] == Keychron.DKS_RELEASE
    assert o['actions'][1]['deep_act'] == Keychron.DKS_TAP and o['actions'][1]['shallow_deact'] == Keychron.DKS_REPRESS
