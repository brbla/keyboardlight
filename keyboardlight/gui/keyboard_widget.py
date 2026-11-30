"""Clickable keyboard picture: shows per-key colours / remaps, supports single and multi selection."""
from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from keyboardlight.devices.odyssey_layout import HEIGHT_U, KEYS, WIDTH_U

KEY_BG = QColor('#2b3b3f')
KEY_BG_RGB = (0x2b, 0x3b, 0x3f)
KEY_EDGE = QColor('#4b6166')
SELECT = QColor('#18d6d6')
MARK = QColor('#ffa000')


class KeyboardWidget(QWidget):
    selectionChanged = pyqtSignal()

    def __init__(self, parent=None, keys=None, width_u=None, height_u=None):
        super().__init__(parent)
        self.keys = keys if keys is not None else KEYS
        self.width_u = width_u or WIDTH_U
        self.height_u = height_u or HEIGHT_U
        self.setMinimumSize(640, 250)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.colors: dict[int, QColor] = {}
        self.edge_colors: list[QColor] | None = None   # edge strip preview around the case      # slot -> fill colour (lit key); missing = unlit
        self.labels: dict[int, str] = {}         # slot -> override label (remapped keys)
        self.marked: set[int] = set()            # slots drawn with an orange outline
        self.levels: dict[int, float] = {}       # slot -> 0..1 how deep the key is pressed (HE keyboards)
        self.level_marks: dict[int, float] = {}  # slot -> 0..1 actuation point drawn as a line
        self.selected: set[int] = set()
        self.multi = False                       # allow multi-selection / rectangle selection
        self._band: tuple[QPointF, QPointF] | None = None   # rubber-band rectangle while dragging
        self._band_base: set[int] = set()        # selection kept under the band (Ctrl / Shift = add)

    # ---- geometry ----------------------------------------------------------
    def _edge_point(self, r: QRectF, s: float) -> QPointF:
        """Point on the rectangle's outline; s 0..1 starting at the bottom middle, clockwise on screen."""
        w, h = r.width(), r.height()
        d = (s % 1.0) * 2 * (w + h)
        for length, start, step in ((w / 2, (r.center().x(), r.bottom()), (-1, 0)),
                                    (h, (r.left(), r.bottom()), (0, -1)),
                                    (w, (r.left(), r.top()), (1, 0)),
                                    (h, (r.right(), r.top()), (0, 1)),
                                    (w / 2, (r.right(), r.bottom()), (-1, 0))):
            if d <= length:
                return QPointF(start[0] + step[0] * d, start[1] + step[1] * d)
            d -= length
        return QPointF(r.center().x(), r.bottom())

    def _paint_edge(self, p: QPainter, board: QRectF):
        n = len(self.edge_colors)
        ring = board.adjusted(-3, -3, 3, 3)
        for width, alpha in ((22, 45), (12, 110), (5, 255)):
            for i, c in enumerate(self.edge_colors):
                col = QColor(c)
                col.setAlpha(alpha)
                pen = QPen(col, width)
                pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                p.setPen(pen)
                p.drawLine(self._edge_point(ring, i / n), self._edge_point(ring, (i + 1) / n))

    def _unit(self) -> float:
        return min((self.width() - 44) / self.width_u, (self.height() - 44) / (self.height_u + 0.1))

    def _rect(self, k) -> QRectF:
        u = self._unit()
        ox = (self.width() - self.width_u * u) / 2
        oy = (self.height() - self.height_u * u) / 2 + 0.1 * u
        pad = u * 0.06
        return QRectF(ox + k.x * u + pad, oy + k.y * u + pad, k.w * u - 2 * pad, k.h * u - 2 * pad)

    def key_at(self, pos: QPointF):
        for k in self.keys:
            if self._rect(k).contains(pos):
                return k
        return None

    # ---- selection ---------------------------------------------------------
    def set_selected(self, slots) -> None:
        self.selected = set(slots)
        self.update()
        self.selectionChanged.emit()

    def mousePressEvent(self, e):
        add = bool(e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        k = self.key_at(e.position())
        if self.multi:
            # like the Keychron Launcher: dragging draws a rectangle, every key it touches gets selected;
            # Ctrl/Shift keeps the current selection, Ctrl/Shift + click toggles one key
            self._band = (e.position(), e.position())
            self._band_base = set(self.selected) if add else set()
            if k and add:
                self._band_base ^= {k.slot}
                self.set_selected(self._band_base)
                self._band_base = set(self.selected)
                self._band = None
            else:
                self.set_selected(self._band_base | ({k.slot} if k else set()))
            return
        if not k:
            if not (e.modifiers() & Qt.KeyboardModifier.ControlModifier):
                self.set_selected(set())
            return
        self.set_selected({k.slot})

    def band_rect(self) -> QRectF | None:
        if not self._band:
            return None
        a, b = self._band
        return QRectF(a, b).normalized()

    def keys_in(self, rect: QRectF) -> set[int]:
        rect = rect.adjusted(-0.5, -0.5, 0.5, 0.5)     # a perfectly horizontal drag has zero height
        return {k.slot for k in self.keys if self._rect(k).intersects(rect)}

    def mouseMoveEvent(self, e):
        if not self.multi or self._band is None:
            return
        self._band = (self._band[0], e.position())
        hit = self.keys_in(self.band_rect())
        new = self._band_base | hit
        if new != self.selected:
            self.set_selected(new)
        else:
            self.update()

    def mouseReleaseEvent(self, e):
        if self._band is not None:
            self._band = None
            self.update()

    # ---- painting ----------------------------------------------------------
    def _paint_level(self, p: QPainter, r: QRectF, level: float, mark: float | None, u: float):
        """Key 'sinking' from the top: fill = travel, line = actuation point."""
        inner = r.adjusted(3, 3, -3, -3)
        level = max(0.0, min(1.0, level))
        if level > 0:
            past = mark is not None and level >= mark
            col = QColor('#ff8a1f' if past else '#2fd27a')
            col.setAlpha(200)
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(inner.left(), inner.top(), inner.width(), inner.height() * level), u * 0.08, u * 0.08)
            p.restore()
        if mark is not None:
            y = inner.top() + inner.height() * max(0.0, min(1.0, mark))
            p.save()
            p.setPen(QPen(QColor('#ffffff'), max(1.0, u * 0.03), Qt.PenStyle.DashLine))
            p.drawLine(QPointF(inner.left(), y), QPointF(inner.right(), y))
            p.restore()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        u = self._unit()
        ox = (self.width() - self.width_u * u) / 2
        oy = (self.height() - self.height_u * u) / 2
        board = QRectF(ox - 10, oy - 10, self.width_u * u + 20, self.height_u * u + 20)
        if self.edge_colors:
            self._paint_edge(p, board)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor('#11191b'))
        p.drawRoundedRect(board, 14, 14)
        font = QFont()
        for k in self.keys:
            r = self._rect(k)
            lit = self.colors.get(k.slot)
            fill = KEY_BG
            if lit is not None and lit.value() > 0:
                # show hue at full strength, blended with the key colour by intensity, so dim keys stay visible
                m = max(lit.red(), lit.green(), lit.blue())
                a = 0.35 + 0.65 * m / 255
                fill = QColor(*(round(KEY_BG_RGB[i] * (1 - a) + ch * 255 / m * a)
                                for i, ch in enumerate((lit.red(), lit.green(), lit.blue()))))
            p.setBrush(fill)
            if k.slot in self.selected:
                p.setPen(QPen(SELECT, max(2.0, u * 0.07)))
            elif k.slot in self.marked:
                p.setPen(QPen(MARK, max(2.0, u * 0.06)))
            else:
                p.setPen(QPen(KEY_EDGE, 1))
            if k.round:
                p.drawEllipse(r)
            else:
                p.drawRoundedRect(r, u * 0.12, u * 0.12)
            lvl = self.levels.get(k.slot)
            if lvl is not None or k.slot in self.level_marks:
                self._paint_level(p, r, lvl or 0.0, self.level_marks.get(k.slot), u)
            label = self.labels.get(k.slot, k.label)
            lum = 0.299 * fill.red() + 0.587 * fill.green() + 0.114 * fill.blue()
            p.setPen(QColor('#101010') if lum > 150 else QColor('#e8f0f0'))
            font.setPixelSize(max(8, int(u * (0.22 if len(label) > 4 else 0.3))))
            p.setFont(font)
            p.drawText(r.adjusted(2, 2, -2, -2), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, label)
        band = self.band_rect()
        if band is not None and band.width() + band.height() > 4:
            fill = QColor(SELECT)
            fill.setAlpha(40)
            p.setBrush(fill)
            p.setPen(QPen(SELECT, 1, Qt.PenStyle.DashLine))
            p.drawRect(band)
        p.end()
