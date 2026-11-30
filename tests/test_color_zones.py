import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PyQt6.QtCore import QPointF, QRectF
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

from keyboardlight.gui import color_zones as cz


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def tmp_config(tmp_path, monkeypatch):
    monkeypatch.setattr(cz, 'CONFIG_DIR', str(tmp_path))
    return tmp_path


def test_assign_moves_keys_between_zones():
    zones = []
    cz.assign(zones, {1, 2, 3}, 'A', '#ff0000')
    cz.assign(zones, {3, 4}, 'B', '#00ff00')
    assert [(z.name, z.slots) for z in zones] == [('A', [1, 2]), ('B', [3, 4])]
    cz.assign(zones, {1, 2}, 'C', '#0000ff')          # A is emptied -> removed
    assert [z.name for z in zones] == ['B', 'C']


def test_save_load_roundtrip(tmp_config):
    zones = [cz.Zone('Prsty', '#123456', [5, 6])]
    cz.save('test', zones)
    assert cz.load('test') == zones
    assert cz.load('missing') == []


def test_rubber_band_selects_touched_keys(app):
    from keyboardlight.gui.keyboard_widget import KeyboardWidget
    w = KeyboardWidget()
    w.resize(1000, 400)
    w.multi = True
    first, second = w.keys[0], w.keys[1]
    r1, r2 = w._rect(first), w._rect(second)
    band = QRectF(r1.center(), r2.center()).normalized()
    hit = w.keys_in(band)
    assert {first.slot, second.slot} <= hit
    w._band = (QPointF(r1.center()), QPointF(r2.center()))
    assert w.band_rect() == band


def test_zone_recolor_paints_through_page_callback(app, tmp_config):
    from keyboardlight.gui.keyboard_widget import KeyboardWidget
    kbd = KeyboardWidget()
    painted = {}

    def paint(c):
        for s in kbd.selected:
            painted[s] = c.name()

    panel = cz.ColorZonesPanel('t', kbd, paint, lambda s: QColor('#800000') if s in painted else None)
    slots = {kbd.keys[0].slot, kbd.keys[3].slot}
    kbd.set_selected(slots)
    panel._new_zone()
    assert len(panel.zones) == 1 and panel.zones[0].color == '#ffffff'
    panel.apply_color(panel.zones[0], QColor('#00ff00'))
    assert painted == {s: '#00ff00' for s in slots}
    assert cz.load('t')[0].color == '#00ff00'
