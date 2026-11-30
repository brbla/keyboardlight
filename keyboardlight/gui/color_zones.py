"""Colour zones ("banks", idea taken from the Keychron Launcher) – shared by every keyboard page.

A zone is a named group of keys with one colour. Each key belongs to at most one zone. Clicking a zone selects
its keys on the keyboard picture; changing the zone colour repaints all of them through the page's own
painting function, so the zones work the same way on every keyboard and only the storage file differs.

Stored per keyboard kind in ~/.config/keyboardlight/zones_<kind>.json.
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from typing import Callable

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QIcon, QPixmap
from PyQt6.QtWidgets import (QColorDialog, QGridLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem,
                             QPushButton, QWidget)

from keyboardlight.i18n import _

CONFIG_DIR = os.path.expanduser('~/.config/keyboardlight')


@dataclass
class Zone:
    name: str
    color: str                              # '#rrggbb' at full strength
    slots: list[int] = field(default_factory=list)


def store_path(kind: str) -> str:
    return os.path.join(CONFIG_DIR, f'zones_{kind}.json')


def load(kind: str) -> list[Zone]:
    try:
        data = json.load(open(store_path(kind), encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [Zone(z['name'], z['color'], [int(s) for s in z.get('slots', [])]) for z in data.get('zones', [])]


def save(kind: str, zones: list[Zone]) -> None:
    os.makedirs(CONFIG_DIR, exist_ok=True)
    path = store_path(kind)
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump({'zones': [asdict(z) for z in zones]}, f, ensure_ascii=False, indent=1)
    os.replace(path + '.tmp', path)


def assign(zones: list[Zone], slots, name: str, color: str) -> Zone:
    """New zone from slots; the keys are taken out of any other zone, emptied zones disappear."""
    slots = set(slots)
    for z in zones:
        z.slots = [s for s in z.slots if s not in slots]
    zones[:] = [z for z in zones if z.slots]
    zone = Zone(name, color, sorted(slots))
    zones.append(zone)
    return zone


def next_name(zones: list[Zone]) -> str:
    used = {z.name for z in zones}
    n = 1
    while _('Zóna {n}').format(n=n) in used:
        n += 1
    return _('Zóna {n}').format(n=n)


def _icon(color: str) -> QIcon:
    pm = QPixmap(14, 14)
    pm.fill(QColor(color))
    return QIcon(pm)


class ColorZonesPanel(QWidget):
    """List of zones + buttons. ``paint(color)`` must colour the keys currently selected on ``kbd``
    (each page passes its existing function); ``key_color(slot)`` returns the key's colour or None."""

    def __init__(self, kind: str, kbd, paint: Callable[[QColor], None],
                 key_color: Callable[[int], QColor | None], parent=None):
        super().__init__(parent)
        self.kind, self.kbd, self._paint, self._key_color = kind, kbd, paint, key_color
        self.zones = load(kind)
        g = QGridLayout(self)
        g.setContentsMargins(0, 0, 0, 0)
        g.addWidget(QLabel(_('Barevné zóny'), objectName='hint'), 0, 0, 1, 2)
        self.list = QListWidget()
        self.list.setMaximumHeight(130)
        self.list.setToolTip(_('Klik = vybrat klávesy zóny, dvojklik = přejmenovat'))
        self.list.itemClicked.connect(self._select_zone)
        self.list.itemDoubleClicked.connect(self._rename)
        g.addWidget(self.list, 1, 0, 1, 2)
        self.new_btn = QPushButton(_('Výběr → nová zóna'))
        self.new_btn.setToolTip(_('vybrané klávesy uloží jako zónu (z jiných zón se odeberou)'))
        self.new_btn.clicked.connect(self._new_zone)
        self.color_btn = QPushButton(_('Barva zóny…'))
        self.color_btn.clicked.connect(self._recolor)
        self.del_btn = QPushButton(_('Smazat zónu'))
        self.del_btn.setToolTip(_('smaže jen zónu, barvy kláves zůstanou'))
        self.del_btn.clicked.connect(self._delete)
        for btn in (self.new_btn, self.color_btn, self.del_btn):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        g.addWidget(self.new_btn, 2, 0, 1, 2)
        g.addWidget(self.color_btn, 3, 0)
        g.addWidget(self.del_btn, 3, 1)
        self.kbd.selectionChanged.connect(self._sync_buttons)
        self._refresh()

    # ---- helpers ----------------------------------------------------------------------------------
    def set_kind(self, kind: str) -> None:
        if kind != self.kind:
            self.kind, self.zones = kind, load(kind)
            self._refresh()

    def _refresh(self, current: int | None = None) -> None:
        self.list.clear()
        for z in self.zones:
            it = QListWidgetItem(_icon(z.color), f'{z.name}  ({len(z.slots)})')
            self.list.addItem(it)
        if current is not None and 0 <= current < len(self.zones):
            self.list.setCurrentRow(current)
        self._sync_buttons()

    def _current(self) -> Zone | None:
        i = self.list.currentRow()
        return self.zones[i] if 0 <= i < len(self.zones) else None

    def _sync_buttons(self) -> None:
        z = self._current()
        if z and set(z.slots) != set(self.kbd.selected):
            self.list.blockSignals(True)
            self.list.setCurrentRow(-1)
            self.list.clearSelection()
            self.list.blockSignals(False)
            z = None
        self.new_btn.setEnabled(bool(self.kbd.selected))
        self.color_btn.setEnabled(z is not None)
        self.del_btn.setEnabled(z is not None)

    def _save(self, current: int | None = None) -> None:
        save(self.kind, self.zones)
        self._refresh(current)

    # ---- actions ----------------------------------------------------------------------------------
    def _select_zone(self, _item=None) -> None:
        z = self._current()
        if z:
            row = self.list.currentRow()
            self.kbd.set_selected(set(z.slots))
            self.list.setCurrentRow(row)
            self._sync_buttons()

    def _new_zone(self) -> None:
        sel = sorted(self.kbd.selected)
        if not sel:
            return
        first = next((c for c in (self._key_color(s) for s in sel) if c is not None and c.value() > 0), None)
        color = QColor(first) if first else QColor('#ffffff')
        if first:
            m = max(color.red(), color.green(), color.blue())          # store the colour at full strength
            color = QColor(*(round(ch * 255 / m) for ch in (color.red(), color.green(), color.blue())))
        assign(self.zones, sel, next_name(self.zones), color.name())
        self._save(len(self.zones) - 1)

    def _recolor(self) -> None:
        z = self._current()
        if not z:
            return
        c = QColorDialog.getColor(QColor(z.color), self, _('Barva zóny {name}').format(name=z.name))
        if c.isValid():
            self.apply_color(z, c)

    def apply_color(self, zone: Zone, c: QColor) -> None:
        row = self.zones.index(zone)
        self.kbd.set_selected(set(zone.slots))
        self._paint(c)
        zone.color = c.name()
        self._save(row)

    def note_paint(self, c: QColor) -> None:
        """Called by a page after it painted the selection: keep the zone colour in sync."""
        z = self._current()
        if z and set(z.slots) == set(self.kbd.selected) and c.isValid() and c.value() > 0:
            z.color = c.name()
            self._save(self.zones.index(z))

    def _rename(self, _item=None) -> None:
        z = self._current()
        if not z:
            return
        name, ok = QInputDialog.getText(self, _('Přejmenovat zónu'), _('Název:'), text=z.name)
        if ok and name.strip():
            z.name = name.strip()
            self._save(self.zones.index(z))

    def _delete(self) -> None:
        z = self._current()
        if z:
            self.zones.remove(z)
            self._save()
