from __future__ import annotations
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QWidget
from PySide6.QtPrintSupport import QPrinterInfo

from ..config import VIRTUAL_PRINTER


class View(QWidget):
    """Base class for the ten main screens."""
    def __init__(self, ctx):
        super().__init__()
        self.setObjectName("page")
        self.ctx = ctx

    def refresh(self):
        pass

    def go(self, name, **kw):          # navigation hook, set by main window
        pass


class DocCombo(QComboBox):
    docChanged = Signal(int)

    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setMinimumWidth(260)
        self.currentIndexChanged.connect(lambda _: self.docChanged.emit(self.doc_id or 0))

    @property
    def doc_id(self):
        return self.currentData()

    def reload(self, keep=True):
        cur = self.doc_id
        self.blockSignals(True)
        self.clear()
        for d in self.ctx.docs.all():
            self.addItem(f"{d['filename']}  ({d['page_count']:,} pages)", d["id"])
        i = self.findData(cur) if keep else -1
        if i >= 0:
            self.setCurrentIndex(i)
        self.blockSignals(False)
        if self.doc_id != cur:
            self.docChanged.emit(self.doc_id or 0)

    def select(self, doc_id):
        i = self.findData(doc_id)
        if i >= 0:
            self.setCurrentIndex(i)


class PrinterCombo(QComboBox):
    """Printer list from the platform print backend (Windows spooler / CUPS); Qt's list is only a Windows fallback."""
    def __init__(self, ctx):
        super().__init__()
        self.ctx = ctx
        self.setMinimumWidth(240)
        self.reload()

    def reload(self):
        cur = self.currentText()
        names = []
        try:
            names = [p["name"] for p in self.ctx.backend.list_printers()]
        except Exception:
            pass
        if not names and self.ctx.backend.platform.startswith("win"):
            names = list(QPrinterInfo.availablePrinterNames())
        self.clear()
        for n in names:
            self.addItem(n)
        self.addItem(VIRTUAL_PRINTER)
        want = cur or self.ctx.settings.get("default_printer") or self.ctx.backend.default_printer()
        i = self.findText(want)
        self.setCurrentIndex(i if i >= 0 else 0)

    @property
    def printer(self):
        return self.currentText()
