from __future__ import annotations
import math

from PySide6.QtCore import Qt, Signal, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QFont, QImage, QPixmap, QBrush
from PySide6.QtWidgets import (QAbstractScrollArea, QFrame, QHBoxLayout, QLabel, QMessageBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget, QAbstractItemView, QHeaderView, QSizePolicy)

from ..config import STATUS_COLOR, STATUS_LABEL, STATUSES


def make_table(headers, widths=None):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setAlternatingRowColors(True)
    h = t.horizontalHeader()
    h.setStretchLastSection(True)
    h.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    for i, w in enumerate(widths or []):
        t.setColumnWidth(i, w)
    return t


def fill_table(t: QTableWidget, rows, status_col=None):
    sel = {i.row() for i in t.selectedIndexes()}
    t.setUpdatesEnabled(False)
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, v in enumerate(row):
            it = QTableWidgetItem("" if v is None else str(v))
            if c == status_col and str(v).lower() in STATUS_COLOR:
                it.setForeground(QColor(STATUS_COLOR[str(v).lower()]))
                it.setText(STATUS_LABEL.get(str(v).lower(), str(v)))
                it.setData(Qt.ItemDataRole.UserRole, str(v).lower())
                f = it.font(); f.setBold(True); it.setFont(f)
            t.setItem(r, c, it)
    for r in sel:
        if r < len(rows):
            t.selectRow(r)
    t.setUpdatesEnabled(True)


def label(text, obj=None, wrap=False):
    l = QLabel(text)
    if obj:
        l.setObjectName(obj)
    l.setWordWrap(wrap)
    return l


def info(parent, title, text):
    QMessageBox.information(parent, title, text)


def warn(parent, title, text):
    QMessageBox.warning(parent, title, text)


def ask(parent, title, text, yes="Yes", no="Cancel") -> bool:
    m = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    y = m.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    m.addButton(no, QMessageBox.ButtonRole.RejectRole)
    m.exec()
    return m.clickedButton() is y


class StatCard(QFrame):
    def __init__(self, title, color="#0a5bd6"):
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        self.value = QLabel("0")
        self.value.setStyleSheet(f"font-size: 22pt; font-weight: 700; color: {color};")
        self.title = QLabel(title)
        self.title.setObjectName("muted")
        lay.addWidget(self.value)
        lay.addWidget(self.title)

    def set(self, v):
        self.value.setText(f"{v:,}" if isinstance(v, int) else str(v))


class Legend(QWidget):
    def __init__(self):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.labels = {}
        for s in STATUSES:
            l = QLabel()
            l.setTextFormat(Qt.TextFormat.RichText)
            self.labels[s] = l
            lay.addWidget(l)
        lay.addStretch()

    def update_counts(self, counts):
        for s, l in self.labels.items():
            l.setText(f"<span style='color:{STATUS_COLOR[s]}'>\u25a0</span> {STATUS_LABEL[s]} <b>{counts.get(s, 0):,}</b>&nbsp;&nbsp;")


class PageGridWidget(QAbstractScrollArea):
    """Virtualised page grid: pages are grouped in 100s, only visible groups are painted (20,000+ pages are fine)."""
    pageClicked = Signal(int)
    selectionChanged = Signal()
    GROUP = 100

    def __init__(self, cell=15, parent=None):
        super().__init__(parent)
        self.cell, self.gap, self.hdr = cell, 3, 20
        self.statuses = bytearray()
        self.selected: set[int] = set()
        self.filter_codes: set[int] | None = None
        self.anchor = None
        self.current = None
        self.verticalScrollBar().setSingleStep(24)
        self.viewport().setMouseTracking(True)

    # ---- data ----
    def set_data(self, statuses: bytearray):
        self.statuses = statuses
        self._layout()
        self.viewport().update()

    def set_filter(self, statuses):
        from ..config import STATUS_CODE
        self.filter_codes = {STATUS_CODE[s] for s in statuses} if statuses else None
        self.viewport().update()

    def selected_pages(self):
        return sorted(self.selected)

    def select_range(self, a, b):
        self.selected = set(range(max(1, min(a, b)), min(len(self.statuses), max(a, b)) + 1))
        self.selectionChanged.emit()
        self.viewport().update()

    def set_selection(self, pages):
        self.selected = set(pages)
        self.selectionChanged.emit()
        self.viewport().update()

    def scroll_to_page(self, p):
        self.current = p
        g = (p - 1) // self.GROUP
        self.verticalScrollBar().setValue(int(g * self._gh))
        self.viewport().update()

    # ---- geometry ----
    def _layout(self):
        step = self.cell + self.gap
        self._cols = max(1, (self.viewport().width() - 12) // step)
        rows = math.ceil(self.GROUP / self._cols)
        self._gh = self.hdr + rows * step + 12
        groups = math.ceil(len(self.statuses) / self.GROUP)
        self.verticalScrollBar().setRange(0, max(0, int(groups * self._gh - self.viewport().height())))
        self.verticalScrollBar().setPageStep(self.viewport().height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout()

    def _page_at(self, pos):
        y = pos.y() + self.verticalScrollBar().value()
        g = int(y // self._gh)
        ry = y - g * self._gh - self.hdr
        if ry < 0:
            return ("hdr", g)
        step = self.cell + self.gap
        row, col = int(ry // step), int((pos.x() - 6) // step)
        if col < 0 or col >= self._cols:
            return None
        idx = row * self._cols + col
        p = g * self.GROUP + idx + 1
        if idx >= self.GROUP or p > len(self.statuses):
            return None
        return ("page", p)

    # ---- painting ----
    def paintEvent(self, e):
        p = QPainter(self.viewport())
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        n = len(self.statuses)
        if not n:
            p.setPen(QColor("#888"))
            p.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, "Select a document")
            return
        sv, vh, step = self.verticalScrollBar().value(), self.viewport().height(), self.cell + self.gap
        g0, g1 = int(sv // self._gh), min(math.ceil(n / self.GROUP) - 1, int((sv + vh) // self._gh))
        colors = [QColor(STATUS_COLOR[s]) for s in STATUSES]
        f = QFont(self.font()); f.setPointSize(8); p.setFont(f)
        pal_text = self.palette().color(self.foregroundRole())
        for g in range(g0, g1 + 1):
            y0 = g * self._gh - sv
            first, last = g * self.GROUP + 1, min(n, (g + 1) * self.GROUP)
            p.setPen(pal_text)
            p.drawText(QRectF(6, y0, 400, self.hdr), Qt.AlignmentFlag.AlignVCenter, f"Group {g + 1}: pages {first}\u2013{last}")
            for pg in range(first, last + 1):
                i = pg - first
                x, y = 6 + (i % self._cols) * step, y0 + self.hdr + (i // self._cols) * step
                col = QColor(colors[self.statuses[pg - 1]])
                if self.filter_codes is not None and self.statuses[pg - 1] not in self.filter_codes:
                    col.setAlpha(45)
                p.fillRect(QRectF(x, y, self.cell, self.cell), col)
                if pg in self.selected:
                    p.setPen(QPen(QColor("#000000" if pal_text.lightness() < 128 else "#ffffff"), 2))
                    p.drawRect(QRectF(x + 1, y + 1, self.cell - 2, self.cell - 2))
                elif pg == self.current:
                    p.setPen(QPen(pal_text, 1))
                    p.drawRect(QRectF(x, y, self.cell - 1, self.cell - 1))

    # ---- mouse ----
    def mousePressEvent(self, e):
        hit = self._page_at(e.position().toPoint())
        if not hit:
            return
        kind, v = hit
        ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
        shift = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if kind == "hdr":
            a, b = v * self.GROUP + 1, min(len(self.statuses), (v + 1) * self.GROUP)
            self.selected = (self.selected if ctrl else set()) | set(range(a, b + 1))
        else:
            self.current = v
            if shift and self.anchor:
                a, b = sorted((self.anchor, v))
                self.selected = (self.selected if ctrl else set()) | set(range(a, b + 1))
            elif ctrl:
                self.selected ^= {v}
                self.anchor = v
            else:
                self.selected = {v}
                self.anchor = v
            self.pageClicked.emit(v)
        self.selectionChanged.emit()
        self.viewport().update()

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton and self.anchor:
            hit = self._page_at(e.position().toPoint())
            if hit and hit[0] == "page":
                a, b = sorted((self.anchor, hit[1]))
                self.selected = set(range(a, b + 1))
                self.current = hit[1]
                self.selectionChanged.emit()
                self.viewport().update()


class SheetPreview(QWidget):
    """Shows one imposed sheet side with original page numbers, blanks and binding direction."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 300)
        self.img: QImage | None = None
        self.rects: list = []          # slot rects in sheet fractions
        self.labels: list = []         # per slot text
        self.caption = ""
        self.binding = "left"
        self.kind = "book"

    def set_data(self, img, rects, labels, caption, binding, kind="book"):
        self.img, self.rects, self.labels, self.caption, self.binding, self.kind = img, rects, labels, caption, binding, kind
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = self.rect().adjusted(8, 28, -8, -26)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(8, 18, self.caption)
        if self.img is None:
            return
        s = min(r.width() / self.img.width(), r.height() / self.img.height())
        w, h = self.img.width() * s, self.img.height() * s
        x0, y0 = r.x() + (r.width() - w) / 2, r.y() + (r.height() - h) / 2
        p.fillRect(QRectF(x0 + 4, y0 + 4, w, h), QColor(0, 0, 0, 40))
        p.drawImage(QRectF(x0, y0, w, h), self.img)
        p.setPen(QPen(QColor("#999"), 1))
        p.drawRect(QRectF(x0, y0, w, h))
        if self.kind == "book":
            p.setPen(QPen(QColor("#0a5bd6"), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(x0 + w / 2, y0), QPointF(x0 + w / 2, y0 + h))
        f = QFont(self.font()); f.setBold(True); f.setPointSize(10); p.setFont(f)
        for (fx0, fy0, fx1, fy1), text in zip(self.rects, self.labels):
            rr = QRectF(x0 + fx0 * w, y0 + fy0 * h, (fx1 - fx0) * w, (fy1 - fy0) * h)
            blank = text == "BLANK"
            if blank:
                p.fillRect(rr, QColor(200, 200, 200, 120))
            tag = QRectF(rr.x() + 4, rr.y() + 4, 74, 20)
            p.fillRect(tag, QColor("#0b1f4d" if not blank else "#777"))
            p.setPen(QColor("white"))
            p.drawText(tag, Qt.AlignmentFlag.AlignCenter, text if not blank else "BLANK")
        p.setPen(self.palette().color(self.foregroundRole()))
        if self.kind == "book":
            p.drawText(QRectF(x0, y0 + h + 2, w, 16), Qt.AlignmentFlag.AlignCenter,
                       "spine \u2192 centre fold  |  binding: " + ("LEFT" if self.binding == "left" else "RIGHT (right-to-left book)"))
