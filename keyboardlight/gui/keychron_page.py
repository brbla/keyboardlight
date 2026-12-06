"""Keychron K10 HE page: lighting + per-key colours, lighting modes (Day/Night/Learning), indicator LEDs,
HE calibration, backup and firmware update.

Uses the shared keyboard picture (rectangle selection), colour zones and colour swatches like the other keyboards.
Firmware-only features (modes, LEDs, tint, per-key brightness) need the KeyBoardLight firmware
(https://github.com/brbla/keychron-qmk-keyboardlight); with the stock firmware those tabs explain that.
"""
from __future__ import annotations

import glob
import json
import os
import threading
import time

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog,
                             QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
                             QMessageBox, QPlainTextEdit, QPushButton, QRadioButton, QSlider, QSpinBox, QStackedWidget,
                             QTabWidget, QVBoxLayout, QWidget)

from keyboardlight.devices import keychron_dfu, keychron_macros
from keyboardlight.devices import keychron_layout as L
from keyboardlight.devices.keychron import BACKUP_DIR, Keychron, KeychronError, full_backup, restore
from keyboardlight.devices.keychron_demo import DemoKeychron
from keyboardlight.devices.odyssey_layout import PRESET_COLORS
from keyboardlight.gui import fixes
from keyboardlight.gui.color_zones import ColorZonesPanel
from keyboardlight.gui.keyboard_widget import KeyboardWidget
from keyboardlight.gui.macro_page import MacroPage
from keyboardlight.gui.widgets import nav_only
from keyboardlight.i18n import _

CONFIG = os.path.expanduser('~/.config/keyboardlight/keychron.json')
FIRMWARE_URL = 'https://github.com/brbla/keychron-qmk-keyboardlight'
DEFAULT_SLOT_NAMES = [_('Den'), _('Noc'), _('Učení')]


def hsv_q(h: int, s: int, v: int) -> QColor:
    return QColor.fromHsv(round(h * 359 / 255), s, v)


def q_hsv(c: QColor) -> tuple[int, int]:
    hue = c.hsvHue()
    return (0 if hue < 0 else round(hue * 255 / 359)), c.hsvSaturation()


def _load_config() -> dict:
    try:
        return json.load(open(CONFIG, encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _save_config(cfg: dict) -> None:
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    os.replace(CONFIG + '.tmp', CONFIG)


class _Worker(QObject):
    line = pyqtSignal(str)
    finished = pyqtSignal(str)     # '' = ok, else error text


class KeychronPage(QWidget):
    def __init__(self, status, parent=None):
        super().__init__(parent)
        self.status = status
        self.dev: Keychron | None = None
        self.demo = False
        self.kbl: dict | None = None
        self.light = {'brightness': 0, 'effect': 0, 'speed': 0, 'hue': 0, 'sat': 0}
        self.colors: list[tuple[int, int, int]] = [(0, 0, 0)] * len(L.KEYS)
        self.settings: dict = {}
        self.slots: list[dict] = []
        self.cfg = _load_config()
        self._loading = False
        self._light_timer = QTimer(self, singleShot=True, interval=400, timeout=self._write_light)
        self._colors_timer = QTimer(self, singleShot=True, interval=700, timeout=self._write_colors)
        self._calib_timer = QTimer(self, interval=300, timeout=self._calib_poll)
        self._test_timer = QTimer(self, interval=60, timeout=self._test_poll)
        self.he: list[dict] = []          # parsed HE profiles
        self.he_current = 0
        self.keymap: list = []
        self._travel: dict[int, float] = {}
        self._gauge_led: int | None = None      # key shown in the gauge; stays after release so it drops to 0
        self._lit: dict[int, bool] = {}          # keys lit on the keyboard during the test: led -> actuated
        self._lit_at = 0.0

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.demo_label = QLabel(_('Demo – klávesnice není připojená: vše si můžete vyzkoušet, nic se nezapisuje.'),
                                 wordWrap=True)
        self.demo_label.setStyleSheet('color: #ffd27a;')
        self.demo_label.setVisible(False)
        v.addWidget(self.demo_label)
        self.kbd = KeyboardWidget(keys=L.KEYS, width_u=L.WIDTH_U, height_u=L.HEIGHT_U)
        v.addWidget(self.kbd, 3)
        # sections = the buttons in the main window's sidebar; each may have sub-tabs
        self.stack = QStackedWidget()
        style = ('QTabBar::tab { background: #163236; padding: 6px 14px; } '
                 'QTabBar::tab:selected { background: #23474b; color: #18d6d6; }')
        self.light_tabs = QTabWidget()
        self.light_tabs.setStyleSheet(style)
        self.light_tabs.addTab(self._build_light(), _('Podsvícení'))
        self.light_tabs.addTab(self._build_modes(), _('Režimy'))
        self.light_tabs.addTab(self._build_leds(), _('Kontrolky'))
        self.he_tabs = QTabWidget()
        self.he_tabs.setStyleSheet(style)
        self.he_tabs.addTab(self._build_he(), _('Spínače'))
        self.he_tabs.addTab(self._build_dks(), _('DKS (více akcí)'))
        self.he_tabs.addTab(self._build_gamepad(), _('Herní ovladač'))
        self.he_tabs.addTab(self._build_socd(), 'SOCD (Snap Tap)')
        self.he_tabs.addTab(self._build_test(), _('Test stisku'))
        self.he_tabs.addTab(self._build_calib(), _('Kalibrace'))
        self.macro_page = MacroPage(keychron_macros.load(), keychron_macros.save,
                                    encoder=lambda ms: keychron_macros.encode(ms, self._macro_size()),
                                    mouse=False, max_macros=keychron_macros.COUNT, delay_per_char=True)
        self.macro_page.saveRequested.connect(self._save_macros)
        self.macro_page.loadRequested.connect(self._load_macros)
        self.macro_page.macrosChanged.connect(self._fill_keycode_list)
        self._views = {'light': self.light_tabs, 'he': self.he_tabs, 'keys': self._build_keys(),
                       'macros': self.macro_page, 'backup': self._build_backup()}
        for wdg in self._views.values():
            self.stack.addWidget(wdg)
        for tabs in (self.light_tabs, self.he_tabs):
            tabs.currentChanged.connect(lambda _i: self._view_changed())
        v.addWidget(self.stack, 2)
        self.kbd.selectionChanged.connect(self._selection_changed)

    SECTIONS = [('light', _('💡  Osvětlení')), ('he', _('🧲  Magnetické spínače')), ('keys', _('⌨  Klávesy')),
                ('macros', _('⏺  Makra')), ('backup', _('💾  Záloha a firmware'))]

    def show_section(self, key: str):
        self.stack.setCurrentWidget(self._views[key])
        self._view_changed()

    def _view(self) -> str:
        w = self.stack.currentWidget()
        if w is self.light_tabs:
            return ('light', 'modes', 'leds')[self.light_tabs.currentIndex()]
        if w is self.he_tabs:
            return self.HE_VIEWS[self.he_tabs.currentIndex()]
        return next(k for k, v in self._views.items() if v is w)

    HE_VIEWS = ('he', 'dks', 'gamepad', 'socd', 'test', 'calib')

    def _view_changed(self):
        view = self._view()
        self.kbd.setVisible(view not in ('macros', 'backup'))
        if view == 'test':
            self._test_timer.start()
            QApplication.instance().installEventFilter(self)
        else:
            self._test_stop()
        self.kbd.set_selected(set())
        self._refresh_kbd()

    # ================================================================== device
    def connect_device(self, demo: bool = False) -> bool:
        """demo=True: no keyboard – a simulated K10 HE in memory (nothing is written anywhere)."""
        self.close_device()
        self.demo = demo
        self.demo_label.setVisible(demo)
        try:
            self.dev = DemoKeychron() if demo else Keychron()
            self.info = self.dev.info()
            self.kbl = self.dev.kbl_info()
            if not demo:
                self._ensure_first_backup()
            self._read_all()
            self._read_labels()
        except (KeychronError, OSError) as e:
            if not demo:
                self.status(str(e))
            self.close_device()
            self._update_firmware_ui()
            if getattr(e, 'no_access', False) and fixes.offer_access_fix(self, self.connect_device):
                return True
            return False
        self._update_firmware_ui()
        self._apply_capabilities()
        self._load_ui()
        return True

    def _apply_capabilities(self):
        """Show only what this keyboard + firmware can do."""
        caps = self.kbl['caps'] if self.kbl else 0
        he = bool(self.info.features & 0x08)                     # analog matrix (Hall-effect switches)
        self.light_tabs.setTabVisible(1, bool(self.kbl))          # modes: KeyBoardLight firmware
        self.light_tabs.setTabVisible(2, bool(caps & 0x03) or bool(self.kbl and caps & 0x04))   # LEDs / tint
        self.has_he = he                                          # main window hides the section without HE
        self.os_leds_box.setVisible(bool(caps & 0x01))
        brief = bool(caps & Keychron.KBL_C_OS_LEDS_BRIEF)        # "light up briefly" needs a newer firmware
        if brief != (self.os_leds_cb.count() == 3):
            self.os_leds_cb.blockSignals(True)
            if brief:
                self.os_leds_cb.insertItem(1, _('bliknou na 3 s po přepnutí'), 'brief')
            else:
                self.os_leds_cb.removeItem(self.os_leds_cb.findData('brief'))
            self.os_leds_cb.blockSignals(False)
        self.lock_leds_cb.setVisible(bool(caps & 0x02))
        for wdg in (self.caps_tint_cb, self.caps_color_btn, self.num_tint_cb, self.num_color_btn):
            wdg.setVisible(bool(caps & 0x04))
        for wdg in (self.save_slot_cb, self.save_slot_btn, self.save_slot_lbl):
            wdg.setVisible(bool(self.kbl))
        self.lpm_box.setVisible(bool(self.info.misc_features & Keychron.MISC_WIRELESS_LPM))
        self.key_bright_lbl.setVisible(bool(self.kbl))           # per-key brightness needs our firmware
        self.key_bright.setVisible(bool(self.kbl))

    def battery_text(self) -> str | None:
        """Battery line for the sidebar (KeyBoardLight firmware only), None when unknown."""
        if not self.dev or not self.kbl or not self.kbl['caps'] & 0x20:
            return None
        try:
            b = self.dev.battery()
        except (KeychronError, OSError):
            return None
        if not b:
            return None
        if b['transport'] == 'usb':
            return (_('Baterie: nabíjí se (naposledy {pct} %)') if b['charging'] else
                    _('Baterie: {pct} % (změřeno naposledy bez kabelu)')).format(pct=b['percent'])
        return _('Baterie: {pct} %').format(pct=b['percent'])

    def close_device(self):
        self._test_stop()
        if self.dev:
            self.dev.close()
        self.dev = None
        self.demo = False
        self.demo_label.setVisible(False)

    def _read_all(self):
        self.light = self.dev.read_via_lighting()
        self.colors = self.dev.read_per_key_colors()
        if self.info.features & 0x08:
            hp = self.dev.he_profiles_info()
            self.he_current = hp['current']
            self.he = [self.dev.he_profile(i) for i in range(hp['count'])]
            self.gc_mode = self.dev.game_controller_mode()
            self.gc_curve = self.dev.gamepad_curve()
        self._macro_buf_size = len(self.dev.read_macros_raw()[1])
        self.lpm = self.dev.wireless_lpm() if self.info.misc_features & Keychron.MISC_WIRELESS_LPM else None
        if self.kbl:
            self.settings = self.dev.kbl_settings()
            self.slots = [self.dev.kbl_slot(i) for i in range(self.kbl['slots'])]

    def _read_labels(self):
        layer = self.dev.default_layer()
        km = self.keymap = self.dev.read_keymap()
        self.base_layer = layer
        self.kbd.labels = {}
        self._labels = {}
        if layer < len(km):
            for led, (r, c) in L.MATRIX_OF_LED.items():
                lab = L.keycode_label(km[layer][r][c])
                if lab is not None and lab != L.KEY_BY_SLOT[led].label:
                    self._labels[led] = lab

    def _ensure_first_backup(self):
        if glob.glob(os.path.join(BACKUP_DIR, 'original_*.json')) or glob.glob(os.path.join(BACKUP_DIR, 'k10he_*.json')):
            return
        path = os.path.join(BACKUP_DIR, time.strftime('original_%Y%m%d_%H%M%S.json'))
        full_backup(self.dev, path)
        self.status(_('Původní nastavení klávesnice zálohováno: {path}').format(path=path))

    def _guard(self, fn, *a, **kw):
        if not self.dev:
            self.status(_('Klávesnice Keychron není připojená'))
            return None
        try:
            return fn(*a, **kw) if fn else True
        except (KeychronError, OSError) as e:
            QMessageBox.warning(self, 'Keychron', str(e))
            return None

    # ================================================================== lighting
    def _build_light(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        g.addWidget(QLabel(_('Efekt')), 0, 0)
        self.effect_cb = nav_only(QComboBox())
        for val, name in L.EFFECTS:
            self.effect_cb.addItem(name, val)
        self.effect_cb.currentIndexChanged.connect(self._light_changed)
        g.addWidget(self.effect_cb, 0, 1)
        g.addWidget(QLabel(_('Jas')), 1, 0)
        self.bright = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=255, pageStep=16)
        self.bright.setToolTip(_('jas celé klávesnice'))
        self.bright.valueChanged.connect(self._light_changed)
        g.addWidget(self.bright, 1, 1)
        self.speed_lbl = QLabel(_('Rychlost'))
        g.addWidget(self.speed_lbl, 2, 0)
        self.speed = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=255, pageStep=16)
        self.speed.valueChanged.connect(self._light_changed)
        g.addWidget(self.speed, 2, 1)

        # colours: effect colour, or the colour for the selected keys in "own colours"
        self.color_box = QFrame()
        cb = QGridLayout(self.color_box)
        cb.setContentsMargins(0, 0, 0, 0)
        for i, col in enumerate(PRESET_COLORS):
            b = QPushButton(objectName='swatch')
            b.setStyleSheet(f'background: {col};')
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _c=False, c=col: self._pick(QColor(c)))
            cb.addWidget(b, i // 7, i % 7)
        more = QPushButton(_('Jiná barva…'))
        more.clicked.connect(lambda: self._pick(QColorDialog.getColor(QColor('#ffffff'), self)))
        cb.addWidget(more, 2, 0, 1, 4)
        g.addWidget(self.color_box, 0, 2, 3, 1)

        self.custom_box = QFrame()
        cg = QGridLayout(self.custom_box)
        cg.setContentsMargins(0, 0, 0, 0)
        self.sel_label = QLabel(_('Klikni na klávesu nebo táhni obdélník (Ctrl/Shift = přidat k výběru), pak vyber barvu:'),
                                objectName='hint', wordWrap=True)
        cg.addWidget(self.sel_label, 0, 0, 1, 4)
        for i, (text, fn) in enumerate(((_('Vybrat vše'), lambda: self.kbd.set_selected({k.slot for k in L.KEYS})),
                                        (_('Zhasnout vybrané'), lambda: self._paint(QColor(0, 0, 0))),
                                        (_('Vrátit'), self._reload_colors))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            cg.addWidget(b, 1, i)
        self.key_bright_lbl = QLabel(_('Jas vybraných'))
        cg.addWidget(self.key_bright_lbl, 2, 0)
        self.key_bright = QSlider(Qt.Orientation.Horizontal, minimum=0, maximum=100, value=100)
        self.key_bright.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.key_bright.valueChanged.connect(self._key_brightness)
        cg.addWidget(self.key_bright, 2, 1, 1, 3)
        self.zones = ColorZonesPanel('keychron', self.kbd, self._paint,
                                     lambda led: hsv_q(*self.colors[led]) if self.colors[led][2] else None)
        cg.addWidget(self.zones, 0, 4, 3, 1)
        g.addWidget(self.custom_box, 3, 0, 1, 3)
        self.pk_hint = QLabel('', objectName='hint', wordWrap=True)
        g.addWidget(self.pk_hint, 4, 0, 1, 3)
        save_row = QHBoxLayout()
        self.save_slot_lbl = QLabel(_('Uložit toto podsvícení jako režim:'))
        save_row.addWidget(self.save_slot_lbl)
        self.save_slot_cb = nav_only(QComboBox())
        save_row.addWidget(self.save_slot_cb)
        self.save_slot_btn = QPushButton(_('Uložit do režimu'))
        self.save_slot_btn.setToolTip(_('efekt, jas, rychlost, barva a u vlastních barev i barvy kláves; režim se pak '
                                        'zapíná Ctrl + ☀ nebo na záložce Režimy'))
        self.save_slot_btn.clicked.connect(lambda: self._capture_slot(self.save_slot_cb.currentIndex()))
        save_row.addWidget(self.save_slot_btn)
        save_row.addStretch()
        g.addLayout(save_row, 5, 0, 1, 3)
        self.lpm_box = QFrame()
        lr = QHBoxLayout(self.lpm_box)
        lr.setContentsMargins(0, 0, 0, 0)
        lr.addWidget(QLabel(_('Bez kabelu (2,4 GHz / Bluetooth): zhasnout podsvícení po')))
        self.lpm_light = QSpinBox(minimum=1, maximum=1000, suffix=' min')
        lr.addWidget(self.lpm_light)
        lr.addWidget(QLabel(_('nečinnosti, uspat klávesnici po')))
        self.lpm_sleep = QSpinBox(minimum=1, maximum=1000, suffix=' min')
        lr.addWidget(self.lpm_sleep)
        b = QPushButton(_('Uložit'))
        b.clicked.connect(self._lpm_save)
        lr.addWidget(b)
        lr.addStretch()
        for sp in (self.lpm_light, self.lpm_sleep):
            sp.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        g.addWidget(self.lpm_box, 6, 0, 1, 3)
        for wdg in (self.bright, self.speed):
            wdg.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(2, 1)
        g.setRowStretch(7, 1)
        return w

    def _lpm_save(self):
        light, sleep = self.lpm_light.value() * 60, self.lpm_sleep.value() * 60
        if self._guard(self.dev.set_wireless_lpm if self.dev else None, light, sleep) is not None:
            self.lpm = (light, sleep)
            self.status(_('Časy pro provoz bez kabelu uloženy do klávesnice'))

    def _load_ui(self):
        self._loading = True
        i = self.effect_cb.findData(self.light['effect'])
        if i < 0:
            self.effect_cb.addItem(_('Efekt {n}').format(n=self.light['effect']), self.light['effect'])
            i = self.effect_cb.count() - 1
        self.effect_cb.setCurrentIndex(i)
        self.bright.setValue(self.light['brightness'])
        self.speed.setValue(self.light['speed'])
        self._loading = False
        if getattr(self, 'lpm', None):
            self.lpm_light.setValue(max(1, round(self.lpm[0] / 60)))
            self.lpm_sleep.setValue(max(1, round(self.lpm[1] / 60)))
        self._load_leds_ui()
        self._load_modes_ui()
        self._load_he_ui()
        self._load_keys_ui()
        self._update_light_widgets()
        self._refresh_kbd()

    def _update_light_widgets(self):
        eff = self.light['effect']
        per_key = eff == L.EFFECT_PER_KEY
        for wdg in (self.speed_lbl, self.speed):
            wdg.setVisible(eff not in L.NO_SPEED)
        self.color_box.setVisible(eff != L.EFFECT_OFF and (per_key or eff not in L.NO_COLOR))
        self.custom_box.setVisible(per_key)
        self.kbd.multi = per_key and self._view() == 'light'
        self.key_bright.setEnabled(bool(self.kbl))
        self.pk_hint.setText('' if not per_key or self.kbl else
                             _('Jas jednotlivých kláves, režimy Den / Noc / Učení a vypínání kontrolek umí firmware '
                               'KeyBoardLight – záložka „Záloha a firmware“.'))

    def _light_changed(self, *_a):
        if self._loading:
            return
        self.light['effect'] = self.effect_cb.currentData()
        self.light['brightness'] = self.bright.value()
        self.light['speed'] = self.speed.value()
        self._update_light_widgets()
        self._refresh_kbd()
        self._light_timer.start()

    def _write_light(self):
        if self._guard(self.dev.set_via_lighting if self.dev else None, **self.light) is not None:
            self.status(_('Podsvícení uloženo do klávesnice'))

    def _pick(self, c: QColor):
        if not c.isValid():
            return
        if self.light['effect'] == L.EFFECT_PER_KEY:
            self._paint(c)
            self.zones.note_paint(c)
            return
        self.light['hue'], self.light['sat'] = q_hsv(c)
        self._refresh_kbd()
        self._light_timer.start()

    def _paint(self, c: QColor):
        if not c.isValid() or not self.kbd.selected:
            self.status(_('Nejdřív vyber klávesy na obrázku'))
            return
        h, s = q_hsv(c)
        v = 0 if c.value() == 0 else (round(self.key_bright.value() * 255 / 100) if self.kbl else 255)
        for led in self.kbd.selected:
            self.colors[led] = (h, s, v)
        self._refresh_kbd()
        self._colors_timer.start()

    def _key_brightness(self, pct: int):
        if not self.kbd.selected or self._loading:
            return
        v = round(pct * 255 / 100)
        for led in self.kbd.selected:
            h, s, _v = self.colors[led]
            self.colors[led] = (h, s, v)
        self._refresh_kbd()
        self._colors_timer.start()

    def _selection_changed(self):
        view = self._view()
        if view == 'he':
            return self._he_selection()
        if view == 'keys':
            return self._key_selection()
        if view == 'socd':
            return self._socd_selection()
        if view == 'dks':
            return self._dks_selection()
        if view == 'gamepad':
            return self._gp_selection()
        if view != 'light':
            return
        n = len(self.kbd.selected)
        self.sel_label.setText(_('Vybráno kláves: {n}').format(n=n) if n else
                               _('Klikni na klávesu nebo táhni obdélník (Ctrl/Shift = přidat k výběru), pak vyber barvu:'))
        lit = [self.colors[led][2] for led in self.kbd.selected if self.colors[led][2]]
        if lit:
            self._loading = True
            self.key_bright.setValue(round(max(lit) * 100 / 255))
            self._loading = False

    def _write_colors(self):
        if self._guard(self.dev.write_per_key_colors if self.dev else None, self.colors) is not None:
            self.status(_('Barvy kláves uloženy do klávesnice'))

    def _reload_colors(self):
        cols = self._guard(self.dev.read_per_key_colors if self.dev else None)
        if cols:
            self.colors = cols
            self._refresh_kbd()

    # ================================================================== picture
    def _refresh_kbd(self):
        view = self._view()
        self.kbd.colors, self.kbd.marked = {}, set()
        self.kbd.levels, self.kbd.level_marks = {}, {}
        self.kbd.labels = dict(getattr(self, '_labels', {}))
        self.kbd.multi = (view == 'light' and self.light['effect'] == L.EFFECT_PER_KEY) or view in ('he', 'socd', 'gamepad')
        if view == 'calib':
            self._paint_calib()
        elif view in ('he', 'dks', 'gamepad', 'socd', 'test'):
            self._paint_he(view)
        elif view == 'keys':
            self._paint_keys()
        elif view in ('light', 'modes'):
            eff, bri = self.light['effect'], self.light['brightness']
            if eff == L.EFFECT_PER_KEY:
                for led, (h, s, v) in enumerate(self.colors):
                    vv = v * bri // 255 if self.kbl else bri
                    if vv:
                        self.kbd.colors[led] = hsv_q(h, s, vv)
            elif eff != L.EFFECT_OFF and bri:
                for k in L.KEYS:
                    if eff in L.NO_COLOR:      # rainbow-type effects: show a hue sweep
                        self.kbd.colors[k.slot] = hsv_q(int(k.x / L.WIDTH_U * 255), 255, bri)
                    else:
                        self.kbd.colors[k.slot] = hsv_q(self.light['hue'], self.light['sat'], bri)
        self.kbd.update()

    # ================================================================== modes
    def _slot_names(self) -> list[str]:
        names = list(self.cfg.get('slot_names', []))
        n = len(self.slots) or 3
        return (names + DEFAULT_SLOT_NAMES[len(names):] + [_('Režim {n}').format(n=i + 1) for i in range(n)])[:n]

    def _build_modes(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        self.modes_hint = QLabel(_('Režimy jsou uložené v klávesnici: přepínají se Ctrl + klávesou ☀ (vpravo nahoře) '
                                   'i bez aplikace. Klávesa ☀ sama dál přepíná efekty jako dosud.'),
                                 objectName='hint', wordWrap=True)
        g.addWidget(self.modes_hint, 0, 0, 1, 3)
        self.slot_list = QListWidget()
        self.slot_list.itemDoubleClicked.connect(lambda _i: self._rename_slot())
        g.addWidget(self.slot_list, 1, 0, 5, 1)
        for row, (text, fn, tip) in enumerate((
                (_('Přepnout na tento režim'), self._activate_slot, ''),
                (_('Uložit současné podsvícení sem'), self._capture_slot,
                 _('efekt, jas, rychlost, barva a u vlastních barev i barvy kláves – nastavte je na záložce '
                   'Podsvícení')),
                (_('Barvy podle prstů znovu'), self._finger_colors,
                 _('obnoví vlastní barvy tohoto režimu na barvy podle prstů (psaní všemi deseti)')),
                (_('Přejmenovat…'), self._rename_slot, ''))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            g.addWidget(b, 1 + row, 1)
        self.slot_key_cb = QCheckBox(_('Přepínat režimy klávesou Ctrl + ☀'))
        self.slot_key_cb.toggled.connect(lambda on: self._set_setting(slot_key=on))
        g.addWidget(self.slot_key_cb, 5, 1)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(2, 1)
        self.modes_widgets = [self.slot_list, self.slot_key_cb] + [g.itemAtPosition(r, 1).widget() for r in range(1, 5)]
        return w

    def _slot_text(self, i: int, s: dict) -> str:
        names = dict(L.EFFECTS)
        if not s['used']:
            what = _('nepoužitý')
        elif not s['on']:
            what = _('podsvícení vypnuté')
        else:
            what = names.get(s['mode'], str(s['mode']))
            if s['mode'] not in L.NO_COLOR:
                what += ', ' + hsv_q(*s['hsv'][:2], 255).name()
            what += ', ' + _('jas {p} %').format(p=round(s['hsv'][2] * 100 / 255))
        active = ' ◀' if self.settings.get('active_slot') == i else ''
        return f'{self._slot_names()[i]} – {what}{active}'

    def _load_modes_ui(self):
        self.slot_list.clear()
        ok = bool(self.kbl)
        for wdg in self.modes_widgets:
            wdg.setEnabled(ok)
        self.save_slot_cb.clear()
        self.save_slot_cb.addItems(self._slot_names()[:len(self.slots)] if ok else [])
        act = self.settings.get('active_slot', 255) if ok else 255
        if ok and act < len(self.slots):
            self.save_slot_cb.setCurrentIndex(act)
        for wdg in (self.save_slot_cb, self.save_slot_btn):
            wdg.setEnabled(ok)
        if not ok:
            self.modes_hint.setText(_('Režimy Den / Noc / Učení umí firmware KeyBoardLight – viz záložka '
                                      '„Záloha a firmware“.'))
            return
        for i, s in enumerate(self.slots):
            it = QListWidgetItem(self._slot_text(i, s))
            if s['used'] and s['on'] and s['mode'] not in L.NO_COLOR:
                it.setForeground(hsv_q(s['hsv'][0], s['hsv'][1], 255))
            self.slot_list.addItem(it)
        act = self.settings.get('active_slot', 255)
        self.slot_list.setCurrentRow(act if act < len(self.slots) else 0)
        self.slot_key_cb.blockSignals(True)
        self.slot_key_cb.setChecked(self.settings.get('slot_key', True))
        self.slot_key_cb.blockSignals(False)

    def _after_slot_change(self):
        self._read_all()
        self._load_ui()

    def _activate_slot(self):
        i = self.slot_list.currentRow()
        if i >= 0 and self._guard(self.dev.activate_slot if self.dev else None, i) is not None:
            self._after_slot_change()
            self.status(_('Režim „{name}“ zapnut').format(name=self._slot_names()[i]))

    def _capture_slot(self, i: int | None = None):
        if i is None or i is False:
            i = self.slot_list.currentRow()
        if i < 0:
            return
        self._light_timer.stop()
        self._colors_timer.stop()
        if self.dev:
            self._write_light()
            if self.light['effect'] == L.EFFECT_PER_KEY:
                self._write_colors()
        if self._guard(self.dev.capture_slot if self.dev else None, i) is not None:
            self._after_slot_change()
            self.status(_('Současné podsvícení uloženo do režimu „{name}“').format(name=self._slot_names()[i]))

    def _finger_colors(self):
        i = self.slot_list.currentRow()
        if i < 0 or not self.slots:
            return
        table = self.slots[i]['set']
        if table < 1:
            QMessageBox.information(self, 'Keychron', _('Tento režim nemá vlastní tabulku barev kláves (má ji režim '
                                                         'Učení).'))
            return
        if self._guard(self.dev.reset_finger_colors if self.dev else None, table) is not None:
            self._after_slot_change()
            self.status(_('Barvy podle prstů obnoveny'))

    def _rename_slot(self):
        i = self.slot_list.currentRow()
        if i < 0:
            return
        names = self._slot_names()
        name, ok = QInputDialog.getText(self, _('Přejmenovat režim'), _('Název:'), text=names[i])
        if ok and name.strip():
            names[i] = name.strip()
            self.cfg['slot_names'] = names
            _save_config(self.cfg)
            self._load_modes_ui()

    # ================================================================== indicator LEDs
    def _build_leds(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        self.leds_hint = QLabel('', objectName='hint', wordWrap=True)
        g.addWidget(self.leds_hint, 0, 0, 1, 3)
        self.os_leds_box = QWidget()
        row = QHBoxLayout(self.os_leds_box)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(_('Kontrolky Win / Mac (podle přepínače na boku):')))
        self.os_leds_cb = nav_only(QComboBox())
        self.os_leds_cb.addItem(_('svítí'), 'on')
        self.os_leds_cb.addItem(_('nesvítí'), 'off')
        self.os_leds_cb.currentIndexChanged.connect(
            lambda _i: self._set_setting(os_leds=self.os_leds_cb.currentData() == 'on',
                                         os_leds_brief=self.os_leds_cb.currentData() == 'brief'))
        row.addWidget(self.os_leds_cb)
        row.addStretch(1)
        g.addWidget(self.os_leds_box, 1, 0, 1, 3)
        self.lock_leds_cb = QCheckBox(_('Kontrolky Caps Lock / Num Lock svítí'))
        self.lock_leds_cb.toggled.connect(lambda on: self._set_setting(lock_leds=on))
        g.addWidget(self.lock_leds_cb, 2, 0, 1, 3)
        self.caps_tint_cb = QCheckBox(_('Caps Lock podbarví písmena a klávesu Caps Lock'))
        self.caps_tint_cb.toggled.connect(lambda on: self._set_setting(caps_tint=on))
        g.addWidget(self.caps_tint_cb, 3, 0, 1, 2)
        self.caps_color_btn = QPushButton(_('Barva…'))
        self.caps_color_btn.clicked.connect(lambda: self._pick_tint('caps_hsv'))
        g.addWidget(self.caps_color_btn, 3, 2)
        self.num_tint_cb = QCheckBox(_('Num Lock podbarví numerickou část a klávesu Num Lock'))
        self.num_tint_cb.toggled.connect(lambda on: self._set_setting(num_tint=on))
        g.addWidget(self.num_tint_cb, 4, 0, 1, 2)
        self.num_color_btn = QPushButton(_('Barva…'))
        self.num_color_btn.clicked.connect(lambda: self._pick_tint('num_hsv'))
        g.addWidget(self.num_color_btn, 4, 2)
        g.addWidget(QLabel(_('Podbarvení funguje i při vypnutém podsvícení. Kontrolky Win/Mac mají jednu pevnou '
                             'barvu (dioda) – můžou svítit, jen krátce bliknout po zapnutí a po přepnutí, nebo '
                             'nesvítit vůbec.'), objectName='hint', wordWrap=True), 5, 0, 1, 3)
        self.term_cb = QCheckBox(_('Zvýrazňovat otázky v terminálu (pacman, paru, yay, sudo, apt…)'))
        self.term_cb.setToolTip(_('při [Y/n], [A/n], (yes/no), (ano/ne) svítí souhlas zeleně a nesouhlas červeně, '
                                  'výchozí odpověď bliká s Enterem, zbytek klávesnice se ztlumí na 20 %; po stisku se '
                                  'vše vrátí. Při zadávání hesla se podsvícení nemění. Platí v nově otevřených '
                                  'terminálech.'))
        self.term_cb.toggled.connect(self._term_toggled)
        g.addWidget(self.term_cb, 6, 0, 1, 3)
        g.setColumnStretch(1, 1)
        g.setRowStretch(7, 1)
        self.leds_widgets = [self.term_cb, self.os_leds_cb, self.lock_leds_cb, self.caps_tint_cb, self.caps_color_btn,
                             self.num_tint_cb, self.num_color_btn]
        return w

    def _load_leds_ui(self):
        ok = bool(self.kbl)
        for wdg in self.leds_widgets:
            wdg.setEnabled(ok)
        self.leds_hint.setText('' if ok else _('Vypínání kontrolek a podbarvení umí firmware KeyBoardLight – viz '
                                               'záložka „Záloha a firmware“.'))
        if not ok:
            return
        from keyboardlight import term_watch
        self.term_cb.blockSignals(True)
        self.term_cb.setChecked(term_watch.is_installed())
        self.term_cb.blockSignals(False)
        s = self.settings
        mode = 'on' if s.get('os_leds') else 'brief' if s.get('os_leds_brief') else 'off'
        self.os_leds_cb.blockSignals(True)
        self.os_leds_cb.setCurrentIndex(self.os_leds_cb.findData(mode if self.os_leds_cb.findData(mode) >= 0 else 'off'))
        self.os_leds_cb.blockSignals(False)
        for cb, key in ((self.lock_leds_cb, 'lock_leds'),
                        (self.caps_tint_cb, 'caps_tint'), (self.num_tint_cb, 'num_tint')):
            cb.blockSignals(True)
            cb.setChecked(bool(s.get(key)))
            cb.blockSignals(False)
        for btn, key in ((self.caps_color_btn, 'caps_hsv'), (self.num_color_btn, 'num_hsv')):
            c = hsv_q(*s[key])
            btn.setStyleSheet(f'background: {c.name()}; color: {"#101010" if c.lightness() > 140 else "#ffffff"};')

    def _term_toggled(self, on: bool):
        from keyboardlight import term_watch
        try:
            paths = term_watch.install_shell() if on else term_watch.uninstall_shell()
        except OSError as e:
            QMessageBox.warning(self, 'Keychron', str(e))
            return
        self.status((_('Zvýrazňování otázek zapnuto – platí v nově otevřených terminálech') if on else
                     _('Zvýrazňování otázek vypnuto')) + (f' ({", ".join(paths)})' if paths else ''))

    def _set_setting(self, **kw):
        new = self._guard(self.dev.set_kbl_settings if self.dev else None, **kw)
        if new:
            self.settings = new
            self._load_leds_ui()
            self.status(_('Nastavení uloženo do klávesnice'))

    def _pick_tint(self, key: str):
        c = QColorDialog.getColor(hsv_q(*self.settings[key]), self, _('Barva podbarvení'))
        if c.isValid():
            h, s = q_hsv(c)
            self._set_setting(**{key: (h, s, max(40, c.value()))})

    # ================================================================== calibration
    def _build_calib(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        g.addWidget(QLabel(_('Kalibrace magnetických spínačů: 1) nesahejte na klávesy a klikněte na Začít – změří se '
                             'klidová poloha. 2) Pomalu domáčkněte každou klávesu až na doraz; hotové klávesy se '
                             'na obrázku zbarví zeleně. Po poslední klávese se kalibrace sama uloží, nebo klikněte na '
                             'Uložit. Stisky během kalibrace aplikace pohltí.'), objectName='hint', wordWrap=True),
                    0, 0, 1, 3)
        self.calib_start = QPushButton(_('Začít kalibraci'))
        self.calib_start.clicked.connect(self._calib_begin)
        g.addWidget(self.calib_start, 1, 0)
        self.calib_save = QPushButton(_('Uložit a ukončit'))
        self.calib_save.clicked.connect(self._calib_finish)
        self.calib_save.setEnabled(False)
        g.addWidget(self.calib_save, 1, 1)
        self.calib_lbl = QLabel('', objectName='hint')
        g.addWidget(self.calib_lbl, 2, 0, 1, 3)
        g.setColumnStretch(2, 1)
        g.setRowStretch(3, 1)
        self._calib_done: set[int] = set()
        self._calib_running = False
        return w

    def _calib_begin(self):
        if self.demo:
            self.status(_('Demo – tohle jde jen s připojenou klávesnicí'))
            return
        if self._guard(self.dev.set_calibration if self.dev else None, Keychron.CALIB_ZERO) is None:
            return
        self._calib_running = True
        self._calib_done = set()
        self.calib_save.setEnabled(True)
        self.calib_start.setEnabled(False)
        self.calib_lbl.setText(_('Měřím klidovou polohu – nesahejte na klávesy…'))
        self.grabKeyboard()
        self._calib_timer.start()

    def _calib_poll(self):
        st = self._guard(self.dev.calibration_state if self.dev else None)
        if not st:
            self._calib_stop()
            return
        done = {led for led, (r, c) in L.MATRIX_OF_LED.items() if st['done_rows'][r] >> c & 1}
        self._calib_done = done
        if st['state'] == Keychron.CALIB_FULL:
            self.calib_lbl.setText(_('Domáčkněte každou klávesu: hotovo {n} z {total}').format(n=len(done),
                                                                                             total=len(L.KEYS)))
        elif st['state'] == 0:
            self.calib_lbl.setText(_('Kalibrace uložena ({n} kláves domáčknuto).').format(n=len(done)))
            self._calib_stop()
        self._refresh_kbd()

    def _calib_finish(self):
        self._guard(self.dev.set_calibration if self.dev else None, Keychron.CALIB_SAVE)

    def _calib_stop(self):
        self._calib_timer.stop()
        self._calib_running = False
        self.calib_save.setEnabled(False)
        self.calib_start.setEnabled(True)
        self.releaseKeyboard()

    def _paint_calib(self):
        for led in L.MATRIX_OF_LED:
            self.kbd.colors[led] = QColor('#1fbf4f') if led in self._calib_done else QColor('#3a2020')

    def keyPressEvent(self, e):
        if self._calib_running:
            e.accept()
            return
        super().keyPressEvent(e)

    # ================================================================== magnetic switches (HE)
    MAX_MM = 4.0

    def _mm_spin(self, lo=0.1, hi=3.9, val=2.0):
        sp = QDoubleSpinBox(minimum=lo, maximum=hi, singleStep=0.1, decimals=1, value=val, suffix=' mm')
        sp.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        return sp

    def _travel_box(self, title: str):
        """mode radio + actuation + RT press/release; returns (frame, widgets dict)."""
        box = QFrame(objectName='panel')
        g = QGridLayout(box)
        g.addWidget(QLabel(title, objectName='title'), 0, 0, 1, 4)
        fixed = QRadioButton(_('Pevný bod sepnutí'), checked=True)
        rapid = QRadioButton(_('Rapid trigger (sepne/uvolní při pohybu)'))
        g.addWidget(fixed, 1, 0, 1, 2)
        g.addWidget(rapid, 1, 2, 1, 2)
        g.addWidget(QLabel(_('Sepnutí v hloubce')), 2, 0)
        act = self._mm_spin()
        g.addWidget(act, 2, 1)
        sens_l = QLabel(_('Citlivost stisku / uvolnění'))
        g.addWidget(sens_l, 3, 0)
        sens, rls = self._mm_spin(0.1, 2.0, 0.4), self._mm_spin(0.1, 2.0, 0.4)
        g.addWidget(sens, 3, 1)
        g.addWidget(rls, 3, 2)
        for wdg in (sens_l, sens, rls):
            wdg.setEnabled(False)
        rapid.toggled.connect(lambda on: [w.setEnabled(on) for w in (sens_l, sens, rls)])
        return box, g, {'fixed': fixed, 'rapid': rapid, 'act': act, 'sens': sens, 'rls': rls}

    def _build_he(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        prow = QHBoxLayout()
        prow.addWidget(QLabel(_('Profil:')))
        self.he_prof_cb = nav_only(QComboBox())
        self.he_prof_cb.currentIndexChanged.connect(lambda _i: self._load_he_ui(keep_profile=True))
        prow.addWidget(self.he_prof_cb)
        for text, fn, tip in ((_('Zapnout tento profil'), self._he_select, _('na klávesnici také Fn + 1/2/3 podle modelu')),
                              (_('Přejmenovat…'), self._he_rename, ''),
                              (_('Tovární nastavení profilu'), self._he_reset, '')):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            prow.addWidget(b)
        prow.addStretch()
        g.addLayout(prow, 0, 0, 1, 2)
        gbox, gg, self.he_global = self._travel_box(_('Celý profil (všechny klávesy bez vlastního nastavení)'))
        b = QPushButton(_('Použít na celý profil'))
        b.clicked.connect(self._he_apply_global)
        gg.addWidget(b, 4, 0, 1, 3)
        g.addWidget(gbox, 1, 0)
        kbox, kg, self.he_keys = self._travel_box(_('Vybrané klávesy'))
        self.he_sel_lbl = QLabel(_('Vyberte klávesy na obrázku (obdélníkem, Ctrl/Shift přidává).'), objectName='hint',
                                 wordWrap=True)
        kg.addWidget(self.he_sel_lbl, 4, 0, 1, 3)
        for col, (text, fn) in enumerate(((_('Použít na vybrané'), self._he_apply_keys),
                                          (_('Jako celý profil'), self._he_keys_global),
                                          (_('Přepínač (Toggle)'), self._he_toggle))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            kg.addWidget(b, 5, col)
        b = QPushButton(_('Zrušit pokročilý režim'))
        b.setToolTip(_('vypne Toggle / DKS / herní ovladač na vybraných klávesách'))
        b.clicked.connect(self._he_clear_adv)
        kg.addWidget(b, 6, 0, 1, 2)
        g.addWidget(kbox, 1, 1)
        g.addWidget(QLabel(_('Na obrázku: hloubka sepnutí v mm, RT = rapid trigger, T = přepínač, DKS = více akcí '
                             'podle hloubky (záložka DKS), 🎮 = herní ovladač (záložka Herní ovladač). Oranžový '
                             'rámeček = klávesa má vlastní nastavení.'), objectName='hint', wordWrap=True), 2, 0, 1, 2)
        g.setRowStretch(3, 1)
        return w

    def _he_prof(self) -> int:
        return max(0, self.he_prof_cb.currentIndex())

    def _he_names(self) -> list[str]:
        return [p['name'] or _('Profil {n}').format(n=i + 1) for i, p in enumerate(self.he)]

    def _load_he_ui(self, keep_profile=False):
        if not self.he:
            return
        if not keep_profile:
            self.he_prof_cb.blockSignals(True)
            self.he_prof_cb.clear()
            for i, n in enumerate(self._he_names()):
                self.he_prof_cb.addItem(n + ('  ◀ ' + _('aktivní') if i == self.he_current else ''))
            self.he_prof_cb.setCurrentIndex(self.he_current)
            self.he_prof_cb.blockSignals(False)
            self._load_gp_ui()
        gl = self.he[self._he_prof()]['global']
        self._set_travel_widgets(self.he_global, gl)
        self._load_socd_ui()
        self._dks_selection()
        self._refresh_kbd()

    def _set_travel_widgets(self, wd, cfg):
        (wd['rapid'] if cfg['mode'] == 2 else wd['fixed']).setChecked(True)
        wd['act'].setValue(max(1, cfg['act']) / 10)
        wd['sens'].setValue(max(1, cfg['sens']) / 10)
        wd['rls'].setValue(max(1, cfg['rls'] or cfg['sens']) / 10)

    def _travel_values(self, wd):
        return (2 if wd['rapid'].isChecked() else 1, round(wd['act'].value() * 10),
                round(wd['sens'].value() * 10), round(wd['rls'].value() * 10))

    def _selected_rc(self):
        return [L.MATRIX_OF_LED[led] for led in sorted(self.kbd.selected) if led in L.MATRIX_OF_LED]

    def _he_commit(self, fn, *a, **kw) -> bool:
        """Run a change on the current profile, save it in the keyboard and re-read it."""
        prof = self._he_prof()
        if self._guard(fn, *a, **kw) is None or self._guard(self.dev.save_he_profile, prof) is None:
            return False
        self.he[prof] = self.dev.he_profile(prof)
        self._load_he_ui(keep_profile=True)
        self.status(_('Profil „{name}“ uložen do klávesnice').format(name=self._he_names()[prof]))
        return True

    def _he_apply_global(self):
        if self.dev:
            self._he_commit(self.dev.set_he_travel, self._he_prof(), *self._travel_values(self.he_global))

    def _he_apply_keys(self):
        keys = self._selected_rc()
        if keys and self.dev:
            self._he_commit(self.dev.set_he_travel, self._he_prof(), *self._travel_values(self.he_keys), keys=keys)

    def _he_keys_global(self):
        keys = self._selected_rc()
        if keys and self.dev:
            self._he_commit(self.dev.set_he_travel, self._he_prof(), 0, 0, 0, 0, keys=keys)   # 0 = follow profile

    def _he_each(self, mode):
        def run():
            for r, c in self._selected_rc():
                self.dev.set_he_advance(self._he_prof(), mode, r, c)
        if self._selected_rc() and self.dev:
            self._he_commit(run)

    def _he_toggle(self):
        self._he_each(Keychron.ADV_TOGGLE)

    def _he_clear_adv(self):
        self._he_each(Keychron.ADV_CLEAR)

    def _he_selection(self):
        keys = self._selected_rc()
        self.he_sel_lbl.setText(_('Vybráno kláves: {n}').format(n=len(keys)) if keys else
                                _('Vyberte klávesy na obrázku (obdélníkem, Ctrl/Shift přidává).'))
        if keys and self.he:
            r, c = keys[0]
            k = self.he[self._he_prof()]['keys'][r][c]
            self._set_travel_widgets(self.he_keys, k if k['mode'] else self.he[self._he_prof()]['global'])

    def _he_select(self):
        prof = self._he_prof()
        if self._guard(self.dev.select_he_profile if self.dev else None, prof) is not None:
            self.he_current = prof
            self._load_he_ui()
            self.status(_('Zapnut profil „{name}“').format(name=self._he_names()[prof]))

    def _he_rename(self):
        prof = self._he_prof()
        name, ok = QInputDialog.getText(self, _('Přejmenovat profil'), _('Název:'), text=self._he_names()[prof])
        if ok and name.strip() and self.dev:
            if self._he_commit(self.dev.set_he_profile_name, prof, name.strip()):
                self._load_he_ui()
                self.he_prof_cb.setCurrentIndex(prof)

    def _he_reset(self):
        prof = self._he_prof()
        if QMessageBox.question(self, _('Tovární nastavení profilu'),
                                _('Vrátit profil „{name}“ do továrního nastavení?').format(
                                    name=self._he_names()[prof])) == QMessageBox.StandardButton.Yes and self.dev:
            self._he_commit(self.dev.reset_he_profile, prof)


    def _paint_he(self, view: str):
        if not self.he:
            return
        prof = self.he[self._he_prof()]
        gl = prof['global']
        for led, (r, c) in L.MATRIX_OF_LED.items():
            k = prof['keys'][r][c]
            base = self.kbd.labels.get(led, L.KEY_BY_SLOT[led].label)
            if view == 'test':
                t = self._travel.get(led, 0.0)
                cfg = k if k['mode'] else gl
                self.kbd.levels[led] = t / self.MAX_MM
                self.kbd.level_marks[led] = cfg['act'] / 10 / self.MAX_MM
                if t > 0.05:
                    self.kbd.labels[led] = f'{base}\n{t:.1f}'
                continue
            if view == 'socd':
                continue
            if view == 'dks':
                if k['adv'] == 3:
                    kcs = [kc for kc in prof['okmc'][k['adv_data']]['keycodes'] if kc] if k['adv_data'] < len(prof['okmc']) else []
                    self.kbd.labels[led] = f'{base}\nDKS ' + ' '.join(keycode_short(kc) for kc in kcs[:2])
                    self.kbd.marked.add(led)
                continue
            if view == 'gamepad':
                if k['adv'] == 4:
                    self.kbd.labels[led] = f'{base}\n🎮 {self.gp_short(k["adv_data"])}'
                    self.kbd.marked.add(led)
                continue
            cfg = k if k['mode'] else gl
            tag = {3: 'DKS', 4: '🎮', 5: 'T'}.get(k['adv'], '')
            self.kbd.labels[led] = f'{base}\n{cfg["act"] / 10:.1f}' + (' RT' if cfg['mode'] == 2 else '') + \
                (f' {tag}' if tag else '')
            if k['mode'] or k['adv']:
                self.kbd.marked.add(led)
        if view == 'socd':
            for i, sd in enumerate(p for p in prof['socd'] if p['type']):
                col = hsv_q((i * 47) % 256, 200, 230)
                for rc in (sd['k1'], sd['k2']):
                    led = L.LED_MAP[rc[0]][rc[1]] if rc[0] < L.ROWS and rc[1] < L.COLS else 0xFF
                    if led != 0xFF:
                        self.kbd.colors[led] = col

    # ---- DKS (dynamic keystroke: several keycodes by press depth)
    DKS_STAGE_NAMES = (_('↓ 1. bod'), _('↓ 2. bod (dno)'), _('↑ zpět ze dna'), _('↑ puštění'))
    DKS_ACTIONS = ((Keychron.DKS_NONE, '–'), (Keychron.DKS_PRESS, _('stisk (drží)')),
                   (Keychron.DKS_RELEASE, _('pustit')), (Keychron.DKS_TAP, _('ťuknout')),
                   (Keychron.DKS_REPRESS, _('pustit a znovu stisk')))

    def _build_dks(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        g.addWidget(QLabel(_('Jedna klávesa může podle hloubky stisku posílat až 4 různé klávesy, např. lehký stisk = '
                             'chůze, stisk až na dno = běh. Vyberte jednu klávesu na obrázku, nastavte dva body a '
                             'co se má stát s každou klávesou v každém okamžiku stisku. Při úplném puštění se všechny '
                             'klávesy uvolní. Platí pro profil zvolený na záložce Spínače.'),
                          objectName='hint', wordWrap=True), 0, 0, 1, 6)
        g.addWidget(QLabel(_('1. bod')), 1, 0)
        self.dks_shallow = self._mm_spin(0.1, 3.9, 1.5)
        g.addWidget(self.dks_shallow, 1, 1)
        g.addWidget(QLabel(_('2. bod (dno)')), 1, 2)
        self.dks_deep = self._mm_spin(0.2, 4.0, 3.5)
        g.addWidget(self.dks_deep, 1, 3)
        g.addWidget(QLabel(_('Klávesa'), objectName='title'), 2, 0, 1, 2)
        for j, name in enumerate(self.DKS_STAGE_NAMES):
            g.addWidget(QLabel(name, objectName='title'), 2, 2 + j)
        self.dks_kc, self.dks_act = [], []
        kc_items = [(0, '–')] + [(k, v) for k, v in sorted(_HID.items()) if 0x04 <= k <= 0x73] + list(_MODS.items())
        for i in range(4):
            cb = nav_only(QComboBox())
            for kc, name in kc_items:
                cb.addItem(name, kc)
            g.addWidget(cb, 3 + i, 0, 1, 2)
            self.dks_kc.append(cb)
            row = []
            for j in range(4):
                a = nav_only(QComboBox())
                for code, name in self.DKS_ACTIONS:
                    a.addItem(name, code)
                g.addWidget(a, 3 + i, 2 + j)
                row.append(a)
            self.dks_act.append(row)
        self.dks_info = QLabel('', objectName='hint', wordWrap=True)
        g.addWidget(self.dks_info, 7, 0, 1, 6)
        bl = QHBoxLayout()
        for text, fn in ((_('Uložit DKS na vybranou klávesu'), self._dks_apply),
                         (_('Příklad: lehce = klávesa, na dno = Shift + klávesa'), self._dks_example),
                         (_('Zrušit DKS na klávese'), self._he_clear_adv)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bl.addWidget(b)
        bl.addStretch()
        g.addLayout(bl, 8, 0, 1, 6)
        g.setRowStretch(9, 1)
        return w

    def _dks_key(self):
        keys = self._selected_rc()
        return keys[0] if len(keys) == 1 else None

    def _dks_fill(self, okmc):
        self.dks_shallow.setValue(max(1, okmc['shallow_act']) / 10 if okmc else 1.5)
        self.dks_deep.setValue(max(2, okmc['deep_act']) / 10 if okmc else 3.5)
        for i in range(4):
            kc = okmc['keycodes'][i] if okmc else 0
            idx = self.dks_kc[i].findData(kc)
            self.dks_kc[i].setCurrentIndex(max(0, idx))
            for j, stage in enumerate(Keychron.DKS_STAGES):
                code = okmc['actions'][i][stage] if okmc else 0
                k = self.dks_act[i][j].findData(code)
                self.dks_act[i][j].setCurrentIndex(max(0, k))

    def _dks_selection(self):
        if not hasattr(self, 'dks_info'):
            return
        rc = self._dks_key()
        if rc is None or not self.he:
            self.dks_info.setText(_('Vyberte na obrázku jednu klávesu.'))
            return
        prof = self.he[self._he_prof()]
        k = prof['keys'][rc[0]][rc[1]]
        name = self._rc_label(rc) or _('mezerník')
        if k['adv'] == 3 and k['adv_data'] < len(prof['okmc']):
            self._dks_fill(prof['okmc'][k['adv_data']])
            self.dks_info.setText(_('Klávesa {key}: má nastavené DKS.').format(key=name))
        else:
            self._dks_fill(None)
            self.dks_info.setText(_('Klávesa {key}: zatím bez DKS.').format(key=name))

    def _dks_example(self):
        rc = self._dks_key()
        if rc is None or not self.keymap:
            self.dks_info.setText(_('Vyberte na obrázku jednu klávesu.'))
            return
        own = self.keymap[getattr(self, 'base_layer', 0)][rc[0]][rc[1]]
        okmc = {'shallow_act': 15, 'deep_act': 35, 'keycodes': [own if own < 0x100 else 0, 0xE1, 0, 0],
                'actions': [{'shallow_act': Keychron.DKS_PRESS, 'deep_act': 0, 'deep_deact': 0, 'shallow_deact': 0},
                            {'shallow_act': 0, 'deep_act': Keychron.DKS_PRESS, 'deep_deact': Keychron.DKS_RELEASE,
                             'shallow_deact': 0}, {}, {}]}
        okmc['actions'][2] = okmc['actions'][3] = dict.fromkeys(Keychron.DKS_STAGES, 0)
        self._dks_fill(okmc)

    def _dks_apply(self):
        rc = self._dks_key()
        if rc is None or not self.dev or not self.he:
            self.dks_info.setText(_('Vyberte na obrázku jednu klávesu.'))
            return
        shallow, deep = round(self.dks_shallow.value() * 10), round(self.dks_deep.value() * 10)
        if deep <= shallow:
            QMessageBox.warning(self, 'DKS', _('2. bod musí být hlouběji než 1. bod.'))
            return
        kcs = [cb.currentData() for cb in self.dks_kc]
        acts = [{stage: self.dks_act[i][j].currentData() for j, stage in enumerate(Keychron.DKS_STAGES)}
                for i in range(4)]
        if not any(kc and any(a.values()) for kc, a in zip(kcs, acts)):
            QMessageBox.warning(self, 'DKS', _('Zvolte aspoň jednu klávesu a akci.'))
            return
        prof = self.he[self._he_prof()]
        k = prof['keys'][rc[0]][rc[1]]
        used = {kk['adv_data'] for row in prof['keys'] for kk in row if kk['adv'] == 3}
        if k['adv'] == 3:
            index = k['adv_data']
        else:
            index = next((i for i in range(len(prof['okmc'])) if i not in used), None)
        if index is None:
            QMessageBox.information(self, 'DKS', _('Profil už má DKS na všech {n} klávesách.').format(n=len(prof['okmc'])))
            return
        self._he_commit(self.dev.set_dks, self._he_prof(), rc[0], rc[1], index, shallow, deep, kcs, acts)

    # ---- game controller
    GP_NAMES = (_('Levá páčka ←'), _('Levá páčka →'), _('Levá páčka ↓'), _('Levá páčka ↑'),
                _('Levá spoušť (osa Z −)'), _('Pravá spoušť (osa Z +)'), _('Pravá páčka ←'), _('Pravá páčka →'),
                _('Pravá páčka ↓'), _('Pravá páčka ↑'), _('Osa RZ −'), _('Osa RZ +'))
    GP_SHORT = ('L←', 'L→', 'L↓', 'L↑', 'LT', 'RT', 'R←', 'R→', 'R↓', 'R↑', 'RZ−', 'RZ+')

    @classmethod
    def gp_short(cls, index: int) -> str:
        if index < len(cls.GP_SHORT):
            return cls.GP_SHORT[index]
        return f'B{index - Keychron.GC_BUTTON_0 + 1}'

    def _build_gamepad(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        g.addWidget(QLabel(_('Klávesy přiřazené hernímu ovladači posílají počítači plynulou hodnotu podle hloubky '
                             'stisku – jako páčka nebo spoušť na gamepadu. Vyberte klávesy na obrázku a zvolte funkci. '
                             'Platí pro profil zvolený na záložce Spínače.'), objectName='hint', wordWrap=True),
                    0, 0, 1, 4)
        self.gp_xinput = QCheckBox(_('Ovladač typu Xbox (XInput) – jinak obecný HID gamepad'))
        self.gp_typing = QCheckBox(_('Klávesy ovladače zároveň píšou jako obyčejné klávesy'))
        for cb in (self.gp_xinput, self.gp_typing):
            cb.toggled.connect(self._gp_mode)
        g.addWidget(self.gp_xinput, 1, 0, 1, 2)
        g.addWidget(self.gp_typing, 2, 0, 1, 2)
        g.addWidget(QLabel(_('Funkce:')), 3, 0)
        self.gp_func = nav_only(QComboBox())
        for i, name in enumerate(self.GP_NAMES):
            self.gp_func.addItem(name, i)
        for n in range(Keychron.GC_BUTTONS):
            self.gp_func.addItem(_('Tlačítko {n}').format(n=n + 1), Keychron.GC_BUTTON_0 + n)
        g.addWidget(self.gp_func, 3, 1)
        bl = QHBoxLayout()
        for text, fn in ((_('Přiřadit vybraným klávesám'), self._gp_assign),
                         (_('WASD = levá páčka'), self._gp_wasd),
                         (_('Zrušit na vybraných'), self._he_clear_adv)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            bl.addWidget(b)
        bl.addStretch()
        g.addLayout(bl, 4, 0, 1, 2)
        self.gp_info = QLabel('', objectName='hint', wordWrap=True)
        g.addWidget(self.gp_info, 5, 0, 1, 2)
        # response curve
        cbox = QFrame(objectName='panel')
        cg = QGridLayout(cbox)
        cg.addWidget(QLabel(_('Křivka odezvy (společná pro všechny osy)'), objectName='title'), 0, 0, 1, 3)
        cg.addWidget(QLabel(_('Hloubka')), 1, 1)
        cg.addWidget(QLabel(_('Výchylka')), 1, 2)
        self.gp_pts = []
        for i in range(4):
            cg.addWidget(QLabel(_('Bod {n}').format(n=i + 1)), 2 + i, 0)
            x = self._mm_spin(0.0, 4.0, 0.0)
            y = QSpinBox(minimum=0, maximum=100, suffix=' %')
            y.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            x.valueChanged.connect(self._gp_curve_preview)
            y.valueChanged.connect(self._gp_curve_preview)
            cg.addWidget(x, 2 + i, 1)
            cg.addWidget(y, 2 + i, 2)
            self.gp_pts.append((x, y))
        self.gp_curve_w = CurveView()
        cg.addWidget(self.gp_curve_w, 1, 3, 6, 1)
        b = QPushButton(_('Uložit křivku'))
        b.clicked.connect(self._gp_curve_save)
        cg.addWidget(b, 6, 0, 1, 2)
        b = QPushButton(_('Výchozí'))
        b.clicked.connect(lambda: self._gp_curve_fill(self.GP_DEFAULT_CURVE))
        cg.addWidget(b, 6, 2)
        g.addWidget(cbox, 1, 2, 6, 2)
        g.setRowStretch(6, 1)
        g.setColumnStretch(1, 1)
        return w

    GP_DEFAULT_CURVE = [(0, 0), (10, 31), (30, 95), (40, 127)]

    def _load_gp_ui(self):
        mode = getattr(self, 'gc_mode', 0)
        for cb, bit in ((self.gp_xinput, Keychron.GC_XINPUT), (self.gp_typing, Keychron.GC_TYPING)):
            cb.blockSignals(True)
            cb.setChecked(bool(mode & bit))
            cb.blockSignals(False)
        self._gp_curve_fill(getattr(self, 'gc_curve', None) or self.GP_DEFAULT_CURVE)

    def _gp_mode(self):
        mode = (Keychron.GC_XINPUT if self.gp_xinput.isChecked() else 0) | \
               (Keychron.GC_TYPING if self.gp_typing.isChecked() else 0)
        if self._guard(self.dev.set_game_controller_mode if self.dev else None, mode) is not None:
            self.gc_mode = mode
            self.status(_('Nastavení herního ovladače uloženo (typ ovladače se může změnit až po novém připojení '
                          'klávesnice)'))
        else:
            self._load_gp_ui()

    def _gp_curve_fill(self, pts):
        for (x, y), (px, py) in zip(self.gp_pts, pts):
            x.blockSignals(True)
            y.blockSignals(True)
            x.setValue(px / 10)
            y.setValue(round(py * 100 / 127))
            x.blockSignals(False)
            y.blockSignals(False)
        self._gp_curve_preview()

    def _gp_curve_values(self):
        return [(round(x.value() * 10), round(y.value() * 127 / 100)) for x, y in self.gp_pts]

    def _gp_curve_preview(self, *_a):
        self.gp_curve_w.set_points(self._gp_curve_values())

    def _gp_curve_save(self):
        pts = self._gp_curve_values()
        if any(b[0] < a[0] for a, b in zip(pts, pts[1:])):
            QMessageBox.warning(self, _('Křivka'), _('Hloubky bodů musí jít po sobě (bod 1 ≤ bod 2 ≤ …).'))
            return
        if self._guard(self.dev.set_gamepad_curve if self.dev else None, pts) is not None:
            self.gc_curve = pts
            self.status(_('Křivka uložena do klávesnice'))

    def _gp_assign(self):
        keys = self._selected_rc()
        if not keys or not self.dev:
            self.gp_info.setText(_('Vyberte klávesy na obrázku.'))
            return
        index = self.gp_func.currentData()

        def run():
            for r, c in keys:
                self.dev.set_gamepad_key(self._he_prof(), r, c, index)
        self._he_commit(run)

    def _gp_wasd(self):
        if not self.dev:
            return
        want = {'W': 3, 'A': 0, 'S': 2, 'D': 1}
        rcs = {L.KEY_BY_SLOT[led].label: rc for led, rc in L.MATRIX_OF_LED.items() if L.KEY_BY_SLOT[led].label in want}

        def run():
            for lab, index in want.items():
                if lab in rcs:
                    self.dev.set_gamepad_key(self._he_prof(), *rcs[lab], index)
        self._he_commit(run)

    def _gp_selection(self):
        keys = self._selected_rc()
        if not keys or not self.he:
            self.gp_info.setText(_('Vyberte klávesy na obrázku (obdélníkem, Ctrl/Shift přidává).'))
            return
        prof = self.he[self._he_prof()]
        parts = []
        for r, c in keys[:6]:
            k = prof['keys'][r][c]
            what = self.gp_func.itemText(max(0, self.gp_func.findData(k['adv_data']))) if k['adv'] == 4 else '–'
            parts.append(f'{self._rc_label((r, c))}: {what}')
        self.gp_info.setText(', '.join(parts) + (' …' if len(keys) > 6 else ''))

    # ---- SOCD
    SOCD_NAMES = {1: _('Vyhrává hlouběji stisknutá'), 2: _('Jen hlouběji stisknutá (druhá se pustí)'),
                  3: _('Vyhrává poslední stisk (Snap Tap)'), 4: _('Klávesa 1 má přednost'),
                  5: _('Klávesa 2 má přednost'), 6: _('Obě najednou = žádná (neutrál)')}

    def _build_socd(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        g.addWidget(QLabel(_('SOCD řeší současný stisk dvou protichůdných kláves (např. A + D ve hrách). Vyberte na '
                             'obrázku dvě klávesy, zvolte pravidlo a přidejte pár. Platí pro zvolený profil na '
                             'záložce Spínače.'), objectName='hint', wordWrap=True), 0, 0, 1, 3)
        self.socd_list = QListWidget()
        g.addWidget(self.socd_list, 1, 0, 3, 1)
        self.socd_type = nav_only(QComboBox())
        for k, n in self.SOCD_NAMES.items():
            self.socd_type.addItem(n, k)
        self.socd_type.setCurrentIndex(2)
        g.addWidget(self.socd_type, 1, 1)
        self.socd_add = QPushButton(_('Přidat pár z vybraných 2 kláves'))
        self.socd_add.clicked.connect(self._socd_add_pair)
        g.addWidget(self.socd_add, 2, 1)
        b = QPushButton(_('Odebrat vybraný pár'))
        b.clicked.connect(self._socd_remove)
        g.addWidget(b, 3, 1)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(2, 1)
        return w

    def _rc_label(self, rc) -> str:
        led = L.LED_MAP[rc[0]][rc[1]] if rc[0] < L.ROWS and rc[1] < L.COLS else 0xFF
        return self.kbd.labels.get(led) or (L.KEY_BY_SLOT[led].label if led in L.KEY_BY_SLOT else f'{rc}')

    def _load_socd_ui(self):
        self.socd_list.clear()
        if not self.he:
            return
        for i, sd in enumerate(self.he[self._he_prof()]['socd']):
            if sd['type']:
                it = QListWidgetItem(f'{self._rc_label(sd["k1"])} + {self._rc_label(sd["k2"])} – '
                                     f'{self.SOCD_NAMES.get(sd["type"], sd["type"])}')
                it.setData(Qt.ItemDataRole.UserRole, i)
                self.socd_list.addItem(it)

    def _socd_selection(self):
        self.socd_add.setEnabled(len(self.kbd.selected) == 2)

    def _socd_add_pair(self):
        keys = self._selected_rc()
        if len(keys) != 2 or not self.dev:
            return
        socd = self.he[self._he_prof()]['socd']
        free = next((i for i, sd in enumerate(socd) if not sd['type']), None)
        if free is None:
            QMessageBox.information(self, 'SOCD', _('Profil už má všech {n} párů.').format(n=len(socd)))
            return
        self._he_commit(self.dev.set_he_socd, self._he_prof(), free, keys[0], keys[1], self.socd_type.currentData())
        self.kbd.set_selected(set())

    def _socd_remove(self):
        it = self.socd_list.currentItem()
        if it and self.dev:
            self._he_commit(self.dev.set_he_socd, self._he_prof(), it.data(Qt.ItemDataRole.UserRole))

    # ---- live travel test
    def _build_test(self):
        w = QFrame(objectName='panel')
        h = QHBoxLayout(w)
        left = QVBoxLayout()
        left.addWidget(QLabel(_('Mačkejte klávesy: na obrázku se klávesa „zaplňuje“ podle toho, jak hluboko je '
                                'stisknutá; přerušovaná čára je bod sepnutí. Zelená = ještě nesepnuto, oranžová = '
                                'sepnuto – stejnou barvou se stisknutá klávesa rozsvítí i na klávesnici. Kliknutím na klávesu '
                                'ji zobrazíte vpravo podrobně. Během testu okno na klávesy nereaguje.'),
                          objectName='hint', wordWrap=True))
        self.test_info = QLabel('', objectName='hint', wordWrap=True)
        left.addWidget(self.test_info)
        left.addStretch()
        h.addLayout(left, 1)
        self.gauge = TravelGauge()
        h.addWidget(self.gauge)
        return w

    def _key_cfg(self, r: int, c: int) -> dict:
        prof = self.he[self.he_current] if self.he else None
        if not prof:
            return {'mode': 1, 'act': 20, 'sens': 4, 'rls': 4}
        k = prof['keys'][r][c]
        return k if k['mode'] else prof['global']

    TEST_LIT = {False: (85, 255, 255), True: (21, 255, 255)}     # green = not actuated yet, orange = actuated

    def _test_stop(self):
        self._test_timer.stop()
        QApplication.instance().removeEventFilter(self)
        if self._lit and self.dev:
            try:
                self.dev.overlay_clear()
            except (KeychronError, OSError):
                pass
        self._lit = {}

    def eventFilter(self, obj, ev):
        # during the travel test the keys are only being tested: Space/Enter must not press buttons in the window
        if ev.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease, QEvent.Type.ShortcutOverride) \
                and self._test_timer.isActive() and self.isActiveWindow():
            return True
        return False

    def _test_light(self, travel: dict[int, float]):
        """Light the pressed keys on the keyboard itself (KeyBoardLight firmware, RAM only, expires by itself)."""
        lit = {}
        for led, t in travel.items():
            if led in L.MATRIX_OF_LED:
                lit[led] = t >= self._key_cfg(*L.MATRIX_OF_LED[led])['act'] / 10
        now = time.monotonic()
        if lit == self._lit and (not lit or now - self._lit_at < 1.0):
            return
        if lit:
            first = True
            for state in (False, True):
                leds = [led for led, a in lit.items() if a == state]
                if leds:
                    self.dev.overlay(leds, self.TEST_LIT[state], timeout_s=2.0, append=not first)
                    first = False
        else:
            self.dev.overlay_clear()
        self._lit, self._lit_at = lit, now

    def _test_poll(self):
        if not self.dev:
            return
        travel: dict[int, float] = {}
        try:
            if self.kbl and self.kbl['caps'] & 0x10:              # one report per row (KeyBoardLight firmware)
                for row in range(L.ROWS):
                    for col, t in enumerate(self.dev.travel_row(row)):
                        led = L.LED_MAP[row][col]
                        if led != 0xFF and t > 0.02:
                            travel[led] = t
                self._test_light(travel)
            else:                                                  # stock firmware: actuated keys + the selected one
                r = self.dev.xfer([0x02, 0x03, 0])
                keys = {(row, col) for row in range(L.ROWS) for col in range(L.COLS)
                        if int.from_bytes(r[3 + 3 * row:6 + 3 * row], 'big') >> col & 1}
                keys |= {L.MATRIX_OF_LED[led] for led in self.kbd.selected if led in L.MATRIX_OF_LED}
                for rc in keys:
                    t, _act = self.dev.realtime_travel(*rc)
                    if t > 0.02:
                        travel[L.LED_MAP[rc[0]][rc[1]]] = t
        except (KeychronError, OSError):
            return
        self._travel = travel
        self._refresh_kbd()
        led = next(iter(self.kbd.selected), None)
        if led is None:
            led = max(travel, key=travel.get) if travel else self._gauge_led
        self._gauge_led = led
        if led is not None and led in L.MATRIX_OF_LED:
            cfg = self._key_cfg(*L.MATRIX_OF_LED[led])
            self.gauge.set_state(L.KEY_BY_SLOT[led].label or _('mezerník'), travel.get(led, 0.0), cfg)
        self.test_info.setText(_('Profil: {name}').format(name=self._he_names()[self.he_current]) if self.he else '')

    # ================================================================== key map
    LAYER_NAMES = [_('Mac'), _('Mac + Fn'), _('Windows'), _('Windows + Fn')]

    def _build_keys(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        g.addWidget(QLabel(_('Vrstva:')), 0, 0)
        self.layer_cb = nav_only(QComboBox())
        self.layer_cb.currentIndexChanged.connect(lambda _i: self._refresh_kbd())
        g.addWidget(self.layer_cb, 0, 1)
        self.key_info = QLabel(_('Klikněte na klávesu na obrázku.'), objectName='hint', wordWrap=True)
        g.addWidget(self.key_info, 0, 2, 1, 2)
        g.addWidget(QLabel(_('Funkce:')), 1, 0)
        self.kc_cat = nav_only(QComboBox())
        self.kc_cat.currentIndexChanged.connect(self._fill_keycode_list)
        g.addWidget(self.kc_cat, 1, 1)
        self.kc_list = QListWidget()
        self.kc_list.itemDoubleClicked.connect(lambda _i: self._apply_keycode())
        g.addWidget(self.kc_list, 2, 0, 3, 2)
        b = QPushButton(_('Použít na klávesu'))
        b.clicked.connect(self._apply_keycode)
        g.addWidget(b, 2, 2)
        g.addWidget(QLabel(_('Fn vrstvy nechte u kláves, které nemají vlastní funkci, „průhledné“ – pak platí to, co '
                             'je ve vrstvě pod nimi. Přepínač na boku volí vrstvu Mac nebo Windows.'),
                           objectName='hint', wordWrap=True), 3, 2, 1, 2)
        g.setColumnStretch(3, 1)
        g.setRowStretch(4, 1)
        for name in KEYCODE_CATEGORIES:
            self.kc_cat.addItem(name)
        return w

    def _load_keys_ui(self):
        self.layer_cb.blockSignals(True)
        self.layer_cb.clear()
        for i in range(len(self.keymap)):
            name = self.LAYER_NAMES[i] if i < len(self.LAYER_NAMES) else str(i)
            self.layer_cb.addItem(name + ('  ◀ ' + _('přepínač') if i == getattr(self, 'base_layer', -1) else ''))
        self.layer_cb.setCurrentIndex(getattr(self, 'base_layer', 0))
        self.layer_cb.blockSignals(False)
        self._fill_keycode_list()

    def _fill_keycode_list(self, *_a):
        self.kc_list.clear()
        cat = self.kc_cat.currentText()
        items = keycode_items(cat, [m.name for m in self.macro_page.macros])
        for kc, name in items:
            it = QListWidgetItem(name)
            it.setData(Qt.ItemDataRole.UserRole, kc)
            self.kc_list.addItem(it)

    def _paint_keys(self):
        layer = self.layer_cb.currentIndex()
        if layer < 0 or layer >= len(self.keymap):
            return
        for led, (r, c) in L.MATRIX_OF_LED.items():
            kc = self.keymap[layer][r][c]
            self.kbd.labels[led] = keycode_short(kc)
            if layer % 2 == 1 and kc == 1:
                self.kbd.colors[led] = QColor('#1b2a2c')        # transparent in Fn layer
        self.kbd.update()

    def _key_selection(self):
        if not self.kbd.selected or not self.keymap:
            return
        led = next(iter(self.kbd.selected))
        r, c = L.MATRIX_OF_LED.get(led, (0, 0))
        kc = self.keymap[self.layer_cb.currentIndex()][r][c]
        self.key_info.setText(_('Klávesa {key}: {what}').format(key=L.KEY_BY_SLOT[led].label or _('mezerník'),
                                                              what=keycode_name(kc, [m.name for m in self.macro_page.macros])))

    def _apply_keycode(self):
        it = self.kc_list.currentItem()
        if not it or not self.kbd.selected or not self.dev:
            self.status(_('Vyberte klávesu na obrázku a funkci v seznamu'))
            return
        kc, layer = it.data(Qt.ItemDataRole.UserRole), self.layer_cb.currentIndex()
        for led in self.kbd.selected:
            r, c = L.MATRIX_OF_LED[led]
            if self._guard(self.dev.set_keycode, layer, r, c, kc) is None:
                return
            self.keymap[layer][r][c] = kc
        self._key_selection()
        self._refresh_kbd()
        self.status(_('Klávesa uložena do klávesnice'))

    # ================================================================== macros
    def _macro_size(self) -> int:
        return getattr(self, '_macro_buf_size', 0) or 0

    def _save_macros(self, block: bytes):
        if self._guard(self.dev.write_macros_raw if self.dev else None, block) is not None:
            self.macro_page.mark_saved()
            self.status(_('Makra uložena do klávesnice'))
            used = any(0x7700 <= kc <= 0x770F for layer in self.keymap for row in layer for kc in row)
            if not used:
                QMessageBox.information(self, _('Makra uložena'),
                                        _('Makra jsou v klávesnici, ale zatím je nespouští žádná klávesa. Přiřaďte je '
                                          'v oddílu Klávesy: vyberte klávesu → Funkce „Makra“ → makro → Použít.'))

    def _load_macros(self):
        if not self.dev:
            return
        raw = self._guard(self.dev.read_macros_raw)
        if raw is None:
            return
        found = keychron_macros.decode(raw[1], [m.name for m in self.macro_page.macros])
        if not found:
            QMessageBox.information(self, _('Makra'), _('V klávesnici nejsou uložená žádná makra.'))
            return
        if QMessageBox.question(self, _('Makra'), _('Nahradit makra v aplikaci makry z klávesnice (počet: {n})?')
                                .format(n=len(found))) == QMessageBox.StandardButton.Yes:
            self.macro_page.replace_macros(found)

    # ================================================================== backup + firmware
    def _build_backup(self):
        w = QFrame(objectName='panel')
        g = QGridLayout(w)
        self.fw_lbl = QLabel('', objectName='hint', wordWrap=True)
        self.fw_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.fw_lbl.setOpenExternalLinks(True)
        g.addWidget(self.fw_lbl, 0, 0, 1, 4)
        for col, (text, fn) in enumerate(((_('Zálohovat teď'), self._backup_now),
                                          (_('Vrátit nastavení ze zálohy…'), self._restore),
                                          (_('Nahrát firmware…'), self._flash))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            g.addWidget(b, 1, col)
        g.addWidget(QLabel(_('Záloha obsahuje mapu kláves, makra, podsvícení, barvy kláves, profily spínačů a kalibraci; '
                             'obnovit jde všechno kromě kalibrace (ta patří konkrétním spínačům – když je potřeba, '
                             'spusťte ji znovu na záložce Kalibrace). Nahrání firmwaru nejdřív zazálohuje celou paměť '
                             'klávesnice a nastavení nesmaže (s firmwarem KeyBoardLight se klávesnice přepne sama; '
                             's továrním firmwarem je třeba při připojení kabelu držet Esc, což smaže část nastavení – '
                             'kalibrace a profily spínačů zůstanou a aplikace pak nabídne vrátit vše ze zálohy).') + '\n' + _('Zálohy: {dir}').format(dir=BACKUP_DIR),
                           objectName='hint', wordWrap=True), 2, 0, 1, 4)
        self.flash_log = QPlainTextEdit(readOnly=True)
        self.flash_log.setMaximumHeight(120)
        self.flash_log.setVisible(False)
        g.addWidget(self.flash_log, 3, 0, 1, 4)
        g.setColumnStretch(3, 1)
        g.setRowStretch(4, 1)
        return w

    def _update_firmware_ui(self):
        if not self.dev or self.demo:
            self.fw_lbl.setText(_('Klávesnice Keychron K10 HE není připojená.'))
            return
        kind = (_('KeyBoardLight (verze rozšíření {v})').format(v=self.kbl['version']) if self.kbl else
                _('tovární Keychron'))
        self.fw_lbl.setText(_('Firmware {fw} – {kind}.').format(fw=self.info.firmware, kind=kind) +
                            f' <a href="{FIRMWARE_URL}">{FIRMWARE_URL}</a>')

    def _backup_now(self):
        if not self.dev:
            return
        if self.demo:
            self.status(_('Demo – tohle jde jen s připojenou klávesnicí'))
            return
        path = self._guard(full_backup, self.dev,
                           os.path.join(BACKUP_DIR, time.strftime('k10he_%Y%m%d_%H%M%S.json')))
        if path:
            self.status(_('Záloha uložena: {path}').format(path=path))

    def _restore(self):
        if not self.dev:
            return
        if self.demo:
            self.status(_('Demo – tohle jde jen s připojenou klávesnicí'))
            return
        path, _f = QFileDialog.getOpenFileName(self, _('Vyberte zálohu'), BACKUP_DIR, 'JSON (*.json)')
        if not path:
            return
        # everything restore() may overwrite is saved first, so a failure (or a wrong file) can be undone
        before = self._guard(full_backup, self.dev,
                             os.path.join(BACKUP_DIR, time.strftime('k10he_%Y%m%d_%H%M%S_before_restore.json')))
        if not before:
            return
        try:
            done = restore(self.dev, path)
        except (KeychronError, OSError) as e:
            undo = ''
            try:
                restore(self.dev, before)
                undo = _('Původní nastavení bylo vráceno.')
            except (KeychronError, OSError) as e2:
                undo = _('Vrátit původní nastavení se nepodařilo ({e}).').format(e=e2)
            QMessageBox.warning(self, 'Keychron', _('Obnova ze zálohy selhala: {e}').format(e=e) + '\n\n' + undo
                                + '\n' + _('Záloha stavu před obnovou: {p}').format(p=before))
            done = None
        finally:
            self._read_all()                       # show what is really in the keyboard now, also after a failure
            self._read_labels()
            self._load_ui()
        if done is not None:
            self.status(_('Obnoveno: {what}').format(what=', '.join(done)) if done else _('Nic se nelišilo'))

    def _flash(self):
        if not self.dev:
            return
        if self.demo:
            self.status(_('Demo – tohle jde jen s připojenou klávesnicí'))
            return
        missing = keychron_dfu.missing_tools()
        if missing and not fixes.offer_programs(self, missing, ['dfu-util'],
                                                _('Nahrání firmwaru potřebuje program dfu-util.')):
            return
        if self.dev.how != 'usb':
            QMessageBox.information(self, _('Nahrát firmware'), _('Firmware jde nahrát jen kabelem: připojte '
                                                                  'klávesnici USB kabelem a přepínač dejte na kabel.'))
            return
        path, _f = QFileDialog.getOpenFileName(self, _('Vyberte firmware'),
                                               os.path.expanduser('~/.local/share/keyboardlight/firmware'),
                                               _('Firmware (*.bin)'))
        if not path:
            return
        image = open(path, 'rb').read()
        try:
            keychron_dfu.check_image(image)
        except keychron_dfu.FlashError as e:
            QMessageBox.warning(self, 'Keychron', str(e))
            return
        if not self.kbl:
            msg = _('Klávesnice má tovární firmware: po potvrzení ji odpojte, držte Esc a znovu připojte kabel '
                    '(přepínač na kabel). POZOR: tím se smaže část nastavení (mapa kláves, režimy, barvy…); kalibrace a '
                    'profily spínačů zůstanou. Všechno se předem zazálohuje a po nahrání jde vrátit.')
        else:
            msg = _('Klávesnice se přepne do režimu nahrávání sama, nastavení zůstane. Nejdřív se zazálohuje.')
        if QMessageBox.question(self, _('Nahrát firmware'), msg + '\n\n' + os.path.basename(path)) != \
                QMessageBox.StandardButton.Yes:
            return
        backup = self._guard(full_backup, self.dev,
                             os.path.join(BACKUP_DIR, time.strftime('k10he_%Y%m%d_%H%M%S_before_flash.json')))
        if not backup:
            return
        if self.kbl:
            self.dev.jump_to_bootloader()
        self.close_device()
        self.flash_log.clear()
        self.flash_log.setVisible(True)
        worker = _Worker(self)
        worker.line.connect(self.flash_log.appendPlainText)
        worker.finished.connect(self._flash_done)

        def run():
            try:
                keychron_dfu.wait_for_dfu(600, worker.line.emit)
                worker.line.emit(_('Původní paměť: {p}').format(p=keychron_dfu.flash(image, 'k10he', worker.line.emit)))
                worker.finished.emit('')
            except Exception as e:      # report anything to the UI thread
                worker.finished.emit(str(e))

        self._flash_worker = worker
        self._flash_backup = backup
        self._flash_from_stock = not self.kbl      # stock firmware: entering the bootloader (Esc) erases settings
        threading.Thread(target=run, daemon=True).start()

    def _flash_done(self, err: str):
        if err:
            QMessageBox.warning(self, 'Keychron', err)
            return
        for _i in range(20):
            if self.connect_device():
                break
            time.sleep(0.5)
        # a build from another day resets the key map and macros (QMK's VIA magic is the build date)
        full = bool(self.dev and getattr(self, '_flash_from_stock', False)) and QMessageBox.question(
            self, _('Nahrát firmware'), _('Klávesnice měla tovární firmware a při vstupu do režimu nahrávání (Esc) '
                                          'se její nastavení smazalo. Vrátit všechno ze zálohy pořízené před '
                                          'nahráním?')) == QMessageBox.StandardButton.Yes
        done = self._guard(restore, self.dev, self._flash_backup, only_via=not full) if self.dev else None
        if done:
            self._read_all()
            self._read_labels()
            self._load_ui()
        self.status(_('Firmware nahrán') + (' – ' + _('obnoveno: {what}').format(what=', '.join(done)) if done else ''))


# ---------------------------------------------------------------------- QMK keycodes for the key map editor
from keyboardlight.devices.odyssey_layout import HID_NAMES as _HID  # noqa: E402

_MEDIA = {0xA5: _('Vypnout počítač'), 0xA6: _('Uspat'), 0xA8: _('Ztlumit'), 0xA9: _('Hlasitost +'),
          0xAA: _('Hlasitost -'), 0xAB: _('Další skladba'), 0xAC: _('Předchozí skladba'), 0xAD: _('Stop'),
          0xAE: _('Přehrát/Pauza'), 0xB1: 'E-mail', 0xB2: _('Kalkulačka'), 0xB3: _('Tento počítač'),
          0xB4: _('Hledat'), 0xB5: _('Prohlížeč – domů'), 0xB6: _('Prohlížeč – zpět'), 0xB7: _('Prohlížeč – vpřed'),
          0xB9: _('Obnovit stránku'), 0xBD: _('Jas obrazovky +'), 0xBE: _('Jas obrazovky -'),
          0xC1: 'Mission Control', 0xC2: 'Launchpad'}
_MODS = {0xE0: 'L Ctrl', 0xE1: 'L Shift', 0xE2: 'L Alt', 0xE3: 'L Win / Cmd', 0xE4: 'R Ctrl', 0xE5: 'R Shift',
         0xE6: 'R Alt / AltGr', 0xE7: 'R Win / Cmd'}
_LIGHT = {0x7820: _('Podsvícení zap/vyp'), 0x7821: _('Další efekt (Ctrl = další režim)'), 0x7822: _('Předchozí efekt'),
          0x7823: _('Odstín +'), 0x7824: _('Odstín -'), 0x7825: _('Sytost +'), 0x7826: _('Sytost -'),
          0x7827: _('Jas podsvícení +'), 0x7828: _('Jas podsvícení -'), 0x7829: _('Rychlost efektu +'),
          0x782A: _('Rychlost efektu -')}
_KEYCHRON = {0x7E00: 'L Option', 0x7E01: 'R Option', 0x7E02: 'L Command', 0x7E03: 'R Command',
             0x7E04: 'Mission Control (Mac)', 0x7E05: 'Launchpad (Mac)', 0x7E06: _('Přehled úloh (Win)'),
             0x7E07: _('Průzkumník souborů (Win)'), 0x7E08: _('Snímek obrazovky (Mac)'), 0x7E09: 'Cortana / Copilot',
             0x7E0A: 'Siri', 0x7E0B: 'Bluetooth 1', 0x7E0C: 'Bluetooth 2', 0x7E0D: 'Bluetooth 3', 0x7E0E: '2,4 GHz',
             0x7E0F: _('Stav baterie'), 0x7013: _('NKRO zap/vyp')}
_SPECIAL = {0x0001: _('Průhledná (platí vrstva pod ní)'), 0x0000: _('Nic (vypnutá klávesa)')}
KEYCODE_CATEGORIES = [_('Základní klávesy'), _('Modifikátory'), _('Média a systém'), _('Vrstvy (Fn)'), _('Makra'),
                      _('Podsvícení'), 'Keychron', _('Speciální')]


def keycode_items(cat: str, macro_names: list[str]) -> list[tuple[int, str]]:
    if cat == KEYCODE_CATEGORIES[0]:
        return [(k, v) for k, v in sorted(_HID.items()) if 0x04 <= k <= 0x73]
    if cat == KEYCODE_CATEGORIES[1]:
        return list(_MODS.items())
    if cat == KEYCODE_CATEGORIES[2]:
        return list(_MEDIA.items())
    if cat == KEYCODE_CATEGORIES[3]:
        out = []
        for n in range(4):
            out.append((0x5220 + n, _('Držet = vrstva {n} ({name})').format(n=n, name=KeychronPage.LAYER_NAMES[n])))
        for n in range(4):
            out.append((0x5260 + n, _('Přepnout vrstvu {n} ({name})').format(n=n, name=KeychronPage.LAYER_NAMES[n])))
        return out
    if cat == KEYCODE_CATEGORIES[4]:
        return [(0x7700 + i, _('Makro {n}: {name}').format(n=i + 1, name=name))
                for i, name in enumerate(macro_names[:keychron_macros.COUNT])]
    if cat == KEYCODE_CATEGORIES[5]:
        return list(_LIGHT.items())
    if cat == KEYCODE_CATEGORIES[6]:
        return list(_KEYCHRON.items())
    return list(_SPECIAL.items())


def keycode_name(kc: int, macro_names: list[str]) -> str:
    for table in (_SPECIAL, _MODS, _MEDIA, _LIGHT, _KEYCHRON):
        if kc in table:
            return table[kc]
    if kc in _HID:
        return _HID[kc]
    if 0x5220 <= kc <= 0x523F:
        return _('Držet = vrstva {n}').format(n=kc - 0x5220)
    if 0x5260 <= kc <= 0x527F:
        return _('Přepnout vrstvu {n}').format(n=kc - 0x5260)
    if 0x7700 <= kc <= 0x777F:
        i = kc - 0x7700
        return _('Makro {n}').format(n=i + 1) + (f': {macro_names[i]}' if i < len(macro_names) else '')
    return _('kód {code}').format(code=f'0x{kc:04X}')


def keycode_short(kc: int) -> str:
    lab = L.keycode_label(kc)
    if lab is not None:
        return lab
    if kc == 1:
        return '▽'
    if kc == 0:
        return '∅'
    if 0x7700 <= kc <= 0x777F:
        return f'M{kc - 0x7700 + 1}'
    if 0x5260 <= kc <= 0x527F:
        return f'TG{kc - 0x5260}'
    short = {0x7E0B: 'BT1', 0x7E0C: 'BT2', 0x7E0D: 'BT3', 0x7E0E: '2.4G', 0x7E0F: '🔋', 0x7013: 'NKRO',
             0x7E00: '⌥', 0x7E01: '⌥', 0x7E02: '⌘', 0x7E03: '⌘', 0x7E04: 'MC', 0x7E05: 'LP', 0x7E06: 'Task',
             0x7E07: 'Files', 0x7E08: '📷', 0x7E09: '◆', 0x7E0A: 'Siri', 0xC1: 'MC', 0xC2: 'LP'}
    return short.get(kc, f'{kc:04X}')


class CurveView(QWidget):
    """Small plot of the game-controller response curve: travel 0–4 mm → axis 0–100 %."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(200, 150)
        self.points: list[tuple[int, int]] = []

    def set_points(self, pts):
        self.points = list(pts)
        self.update()

    def paintEvent(self, _e):
        from PyQt6.QtCore import QPointF, QRectF
        from PyQt6.QtGui import QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(36, 8, self.width() - 60, self.height() - 30)
        p.setPen(QPen(QColor('#4b6166'), 1))
        p.setBrush(QColor('#11191b'))
        p.drawRect(r)
        p.setPen(QColor('#9fb4b6'))
        for mm in range(5):
            x = r.left() + r.width() * mm / 4
            p.drawText(QRectF(x - 20, r.bottom() + 2, 40, 18), Qt.AlignmentFlag.AlignHCenter, f'{mm} mm')
        for pc in (0, 50, 100):
            y = r.bottom() - r.height() * pc / 100
            p.drawText(QRectF(0, y - 9, 32, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f'{pc}%')
        if not self.points:
            return
        pts = [QPointF(r.left() + r.width() * x / 40, r.bottom() - r.height() * y / 127) for x, y in self.points]
        pts.append(QPointF(r.right(), pts[-1].y()))           # stays at the last value down to the bottom
        p.setPen(QPen(QColor('#18d6d6'), 2))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(a, b)
        p.setBrush(QColor('#18d6d6'))
        for pt in pts[:-1]:
            p.drawEllipse(pt, 4, 4)


class TravelGauge(QWidget):
    """Big vertical gauge for one key: travel 0–4 mm, actuation point, rapid-trigger sensitivity."""
    MAX = 4.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(230, 240)
        self.name, self.travel, self.cfg = '', 0.0, {'mode': 1, 'act': 20, 'sens': 4, 'rls': 4}

    def set_state(self, name: str, travel: float, cfg: dict):
        self.name, self.travel, self.cfg = name, travel, cfg
        self.update()

    def paintEvent(self, _e):
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QPainter, QPen
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self.height() - 50
        bar = QRectF(60, 30, 56, h)
        p.setPen(QPen(QColor('#4b6166'), 1))
        p.setBrush(QColor('#11191b'))
        p.drawRoundedRect(bar, 8, 8)
        act = self.cfg['act'] / 10
        past = self.travel >= act
        fill = QRectF(bar.left() + 3, bar.top() + 3, bar.width() - 6, (bar.height() - 6) * min(self.travel, self.MAX) / self.MAX)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#ff8a1f' if past else '#2fd27a'))
        p.drawRoundedRect(fill, 6, 6)
        p.setPen(QColor('#9fb4b6'))
        for i in range(9):                                   # 0.5 mm ticks
            y = bar.top() + bar.height() * i / 8
            p.drawLine(int(bar.left() - 8), int(y), int(bar.left() - 2), int(y))
            if i % 2 == 0:
                p.drawText(QRectF(0, y - 9, 48, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                           f'{i / 2:.0f} mm')
        y = bar.top() + bar.height() * act / self.MAX
        p.setPen(QPen(QColor('#ffffff'), 2, Qt.PenStyle.DashLine))
        p.drawLine(int(bar.left() - 4), int(y), int(bar.right() + 4), int(y))
        p.setPen(QColor('#e8f0f0'))
        p.drawText(QRectF(bar.right() + 10, y - 10, 120, 20), Qt.AlignmentFlag.AlignVCenter,
                   _('sepnutí {mm:.1f} mm').format(mm=act))
        p.drawText(QRectF(0, 4, self.width(), 20), Qt.AlignmentFlag.AlignHCenter,
                   f'{self.name}: {self.travel:.2f} mm' + ('  ✔' if past else ''))
        if self.cfg['mode'] == 2:
            p.setPen(QColor('#9fd0ff'))
            p.drawText(QRectF(bar.right() + 10, bar.bottom() - 40, 130, 40), Qt.TextFlag.TextWordWrap,
                       _('rapid trigger: {a:.1f} / {b:.1f} mm').format(a=self.cfg['sens'] / 10,
                                                                     b=(self.cfg['rls'] or self.cfg['sens']) / 10))
        p.end()
