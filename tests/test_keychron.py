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


class _FirmwareSim:
    """Python model of the K10 HE analog-matrix profile setters (keyboards/keychron/common/analog_matrix/profile.c,
    2025q3): the same bitfield layout, validity checks and side effects, on 3 raw 980-byte profiles."""
    ROWS, COLS, SIZE = 6, 21, 980

    def __init__(self, profiles, current=0):
        self.p = [bytearray(x) for x in profiles]
        self.current = current
        self.writes = []

    def _key(self, prof, r, c):
        o = 4 + 4 * (r * self.COLS + c)
        return o, int.from_bytes(self.p[prof][o:o + 4], 'little')

    def _put(self, prof, o, v):
        self.p[prof][o:o + 4] = (v & 0xFFFFFFFF).to_bytes(4, 'little')

    def _key_written(self, prof, o):
        """update_key_config (analog_matrix.c) runs for keys of the ACTIVE profile and clears an advanced mode it
        cannot use: DKS slot >= 20, gamepad id 12 (GC_MAX) or >= 45, anything else unknown."""
        if prof != self.current:
            return
        v = int.from_bytes(self.p[prof][o:o + 4], 'little')
        adv, data = v >> 20 & 0xF, v >> 24
        if adv and not ((adv == 3 and data < 20) or (adv == 4 and data < 45 and data != 12) or adv == 5):
            self._put(prof, o, v & ~(0xF << 20))
    def kc(self, group, sub, *a):
        rep = bytearray(32)
        rep[0], rep[1] = group, sub
        ok = True
        if (group, sub) == (0xA9, 0x10):
            rep[2:8] = bytes([self.current, 3, self.SIZE & 0xFF, self.SIZE >> 8, 20, 20])
            return bytes(rep)
        if (group, sub) == (0xA9, 0x12):
            idx, off, n = a[0], a[1] | a[2] << 8, a[3]
            rep[2:6] = bytes(a[:4])
            rep[6:6 + n] = self.p[idx][off:off + n]
            return bytes(rep)
        self.writes.append((sub, a))
        if sub == 0x14:                                   # profile_set_traval
            prof, mode, act, sens, rls, entire = a[:6]
            if prof >= 3 or mode > 2 or act > 39 or (entire and mode == 0):
                ok = False
            elif entire:
                v = int.from_bytes(self.p[prof][0:4], 'little')
                v = (v & ~0xFFFFF) | mode | (act & 0x3F) << 2 | (sens & 0x3F) << 8 | (rls & 0x3F) << 14
                self._put(prof, 0, v)
            else:
                for r in range(self.ROWS):
                    m = int.from_bytes(bytes(a[6 + 3 * r:9 + 3 * r]), 'little')
                    for c in range(self.COLS):
                        if m >> c & 1:
                            o, v = self._key(prof, r, c)
                            v = (v & ~0xFFFFF) | mode | (act & 0x3F) << 2 | (sens & 0x3F) << 8 | (rls & 0x3F) << 14
                            self._put(prof, o, v)
                            self._key_written(prof, o)
        elif sub == 0x15:                                 # profile_set_adv_mode
            prof, mode, r, c, index = a[:5]
            o, v = self._key(prof, r, c)
            if mode == 0:
                v &= 0xFFFFF
            elif mode == 1 and index < 20:
                d = a
                t = (d[5] & 0x3F) | (d[6] & 0x3F) << 6 | (d[7] & 0x3F) << 12 | (d[8] & 0x3F) << 18
                so = 4 + 4 * self.ROWS * self.COLS + 19 * index
                self.p[prof][so:so + 19] = t.to_bytes(3, 'little') + bytes(d[9:25])
                v = (v & 0xFFFFF) | 3 << 20 | index << 24
            elif mode == 2 and index < 45:
                v = (v & 0x0FFFFFF & ~(0xF << 20)) | 4 << 20 | index << 24
            elif mode == 3:
                v = (v & 0xFFFFF) | 5 << 20
            else:
                ok = False
            if ok:
                self._put(prof, o, v)
                self._key_written(prof, o)
        elif sub == 0x16:                                 # profile_set_socd
            prof, r1, c1, r2, c2, index, kind = a[:7]
            if index >= 20 or kind >= 7 or (kind and (r1, c1) == (r2, c2)):
                ok = False
            else:
                so = 4 + 4 * self.ROWS * self.COLS + 19 * 20 + 3 * index
                self.p[prof][so:so + 3] = bytes([r1 | c1 << 3, r2 | c2 << 3, kind]) if kind else bytes(3)
        elif sub == 0x13:                                 # profile_set_name
            prof, n = a[:2]
            no = 4 + 4 * self.ROWS * self.COLS + 19 * 20 + 3 * 20
            if n > 28:
                ok = False
            else:
                self.p[prof][no:no + 30] = bytes(a[2:2 + n]).ljust(30, b'\0')
        elif sub != 0x1F:
            raise AssertionError(f'unexpected command {sub:#x}')
        rep[2] = 0 if ok else 1
        return bytes(rep)

    def device(self):
        from keyboardlight.devices.keychron import Keychron
        dev = Keychron.__new__(Keychron)
        dev.rows, dev.cols = self.ROWS, self.COLS
        dev._kc = self.kc
        return dev


def _random_profile(seed):
    """A profile built only through the firmware setters (so it is one the firmware can really hold)."""
    import random
    rnd = random.Random(seed)
    sim = _FirmwareSim([bytes(980)] * 3)
    dev = sim.device()
    dev.set_he_travel(0, rnd.choice((1, 2)), rnd.randint(1, 39), rnd.randint(1, 20), rnd.randint(1, 20))
    for _ in range(12):
        keys = [(rnd.randrange(6), rnd.randrange(21)) for _ in range(rnd.randint(1, 8))]
        dev.set_he_travel(0, rnd.choice((0, 1, 2)), rnd.randint(1, 39), rnd.randint(1, 20), rnd.randint(1, 20), keys=keys)
    for i in range(4):
        dev.set_dks(0, rnd.randrange(6), rnd.randrange(21), rnd.randrange(20), rnd.randint(1, 15), rnd.randint(16, 39),
                    [rnd.randint(4, 0x65) for _ in range(4)], [{'shallow_act': 2, 'deep_deact': 1}] * 4)
    for _ in range(5):
        dev.set_gamepad_key(0, rnd.randrange(6), rnd.randrange(21), rnd.randrange(29))
        dev.set_he_advance(0, dev.ADV_TOGGLE, rnd.randrange(6), rnd.randrange(21))
    for i in range(3):
        dev.set_he_socd(0, rnd.randrange(20), (2, i + 1), (3, i + 1), rnd.randint(1, 6))
    dev.set_he_profile_name(0, f'Hra {seed} – žluťoučký kůň')
    return bytes(sim.p[0])


def test_restore_he_profile_recreates_backup_with_stock_setters():
    from keyboardlight.devices.keychron import he_profile_effective, restore_he_profile
    for seed in range(8):
        target = _random_profile(seed)
        start = _random_profile(seed + 100)
        sim = _FirmwareSim([bytes(980), start, bytes(980)], current=1)
        assert restore_he_profile(sim.device(), 1, target) is True
        assert he_profile_effective(bytes(sim.p[1]), 6, 21) == he_profile_effective(target, 6, 21)
        assert sim.writes[-1][0] == 0x1F                  # saved last
        assert sim.p[0] == bytes(980) and sim.p[2] == bytes(980)   # other profiles untouched


def test_restore_he_profile_skips_identical_profile():
    from keyboardlight.devices.keychron import restore_he_profile
    target = _random_profile(3)
    sim = _FirmwareSim([target] * 3)
    assert restore_he_profile(sim.device(), 2, target) is False
    assert sim.writes == []


def test_global_travel_on_active_profile_refreshes_following_keys():
    sim = _FirmwareSim([_random_profile(5)] * 3, current=0)
    dev = sim.device()
    dev.set_he_travel(0, 2, 15, 3, 3)
    assert sim.writes[0][0] == 0x14 and sim.writes[0][1][5] == 1     # the global write …
    assert any(w[0] == 0x14 and w[1][5] == 0 for w in sim.writes[1:])  # … then the keys that follow the profile
    sim.writes.clear()
    dev.set_he_travel(1, 2, 15, 3, 3)                                  # not the active profile: nothing extra
    assert len(sim.writes) == 1


def test_profile_name_is_cut_on_a_character_boundary():
    sim = _FirmwareSim([bytes(980)] * 3)
    sim.device().set_he_profile_name(0, 'ž' * 20)                     # 40 bytes in UTF-8
    sub, a = sim.writes[0]
    assert a[1] == 28 and bytes(a[2:2 + a[1]]).decode('utf-8') == 'ž' * 14


def test_restore_he_profile_active_profile_with_unusable_gamepad_id():
    """Gamepad id 12 (GC_MAX) is accepted by the setter but cleared at once on the active profile – a backup holding
    it must still restore and verify (it means "no advanced mode")."""
    from keyboardlight.devices.keychron import he_profile_effective, restore_he_profile
    src = _FirmwareSim([bytes(980)] * 3, current=1)          # profile 0 is not active: id 12 stays stored there
    d = src.device()
    d.set_he_travel(0, 1, 20, 5, 5)
    d.set_gamepad_key(0, 2, 3, 12)
    d.set_gamepad_key(0, 2, 4, 14)
    target = bytes(src.p[0])
    assert target[4 + 4 * (2 * 21 + 3) + 2] >> 4 == 4                 # stored as gamepad in the backup
    sim = _FirmwareSim([_random_profile(1)] * 3, current=0)
    restore_he_profile(sim.device(), 0, target)
    eff = he_profile_effective(bytes(sim.p[0]), 6, 21)
    assert eff == he_profile_effective(target, 6, 21)
    assert eff['keys'][2 * 21 + 3][4:] == (0, 0) and eff['keys'][2 * 21 + 4][4:] == (4, 14)


def test_global_travel_refreshes_keys_with_zero_values():
    sim = _FirmwareSim([bytes(980)] * 3, current=0)
    dev = sim.device()
    dev.set_he_travel(0, 2, 15, 3, 0, keys=[(1, 1)])                   # rapid trigger, release taken from the profile
    dev.set_he_travel(0, 2, 15, 3, 3, keys=[(1, 2)])                   # fully own values
    sim.writes.clear()
    dev.set_he_travel(0, 2, 20, 4, 4)
    refreshed = [w[1] for w in sim.writes[1:] if w[0] == 0x14]
    masks = [int.from_bytes(bytes(a[6 + 3:9 + 3]), 'little') for a in refreshed]   # row 1
    assert any(m >> 1 & 1 for m in masks) and not any(m >> 2 & 1 for m in masks)


def test_demo_keyboard_keeps_settings_in_memory():
    from keyboardlight.devices.keychron_demo import DemoKeychron
    from keyboardlight.devices.keychron import KeychronError
    import pytest
    d = DemoKeychron()
    assert d.info().features & 0x08 and d.kbl_info()['caps'] & 0x10      # HE switches + KeyBoardLight firmware
    assert len(d.read_keymap()) == d.layer_count() == 4 and len(d.read_per_key_colors()) == d.led_count()
    d.set_dks(1, 2, 2, 0, 10, 30, [4, 0, 0, 0], [{'shallow_act': d.DKS_PRESS}])
    k = d.he_profile(1)['keys'][2][2]
    assert (k['adv'], k['adv_data']) == (3, 0) and d.he_profile(1)['okmc'][0]['keycodes'] == [4, 0, 0, 0]
    d.activate_slot(0)
    assert d.read_via_lighting()['effect'] == 0                            # the "Den" mode switches the light off
    with pytest.raises(KeychronError):
        d.set_calibration(d.CALIB_ZERO)
    with pytest.raises(KeychronError):
        d.xfer([0x01])
