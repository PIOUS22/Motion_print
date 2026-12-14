from __future__ import annotations
import os
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QFileDialog, QHBoxLayout, QLabel, QPushButton, QSpinBox, QSplitter, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget, QFrame, QApplication)

from ..config import STATUS_COLOR
from .common import View
from .widgets import make_table, fill_table, label, info, warn, ask


class LibraryView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.addWidget(label("PDF Library", "h1"))
        bar = QHBoxLayout()
        b = QPushButton("Import PDF(s)\u2026"); b.setObjectName("primary"); b.clicked.connect(self.import_files)
        self.btn_relink, self.btn_accept, self.btn_remove = QPushButton("Locate moved file\u2026"), QPushButton("Accept changed file"), QPushButton("Remove from library")
        self.btn_remove.setObjectName("danger")
        c = QPushButton("Re-check files"); c.clicked.connect(self.recheck)
        self.btn_relink.clicked.connect(self.relink); self.btn_accept.clicked.connect(self.accept); self.btn_remove.clicked.connect(self.remove)
        for w in (b, c, self.btn_relink, self.btn_accept, self.btn_remove):
            bar.addWidget(w)
        bar.addStretch()
        lay.addLayout(bar)
        sp = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        self.table = make_table(["Document", "Pages", "Size", "Printed", "Pending", "File"], [260, 70, 80, 70, 70])
        self.table.itemSelectionChanged.connect(self.show_doc)
        ll.addWidget(self.table, 2)
        self.info = QLabel(); self.info.setWordWrap(True); self.info.setTextFormat(Qt.TextFormat.RichText)
        ll.addWidget(self.info)
        ll.addWidget(label("Bookmarks / chapters", "muted"))
        self.tree = QTreeWidget(); self.tree.setHeaderLabels(["Title", "Pages"]); self.tree.setColumnWidth(0, 260)
        ll.addWidget(self.tree, 1)
        hb = QHBoxLayout()
        self.btn_chapter = QPushButton("Print selected chapter\u2026"); self.btn_chapter.clicked.connect(self.use_chapter)
        hb.addWidget(self.btn_chapter); hb.addStretch(); ll.addLayout(hb)
        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0)
        nav = QHBoxLayout()
        nav.addWidget(label("Preview page", "muted"))
        self.spin = QSpinBox(); self.spin.setMinimum(1); self.spin.valueChanged.connect(self.render)
        nav.addWidget(self.spin); nav.addStretch(); rl.addLayout(nav)
        self.preview = QLabel("Select a document"); self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumWidth(380); self.preview.setStyleSheet("background:#e9edf5; border-radius:6px;")
        rl.addWidget(self.preview, 1)
        sp.addWidget(left); sp.addWidget(right); sp.setSizes([620, 460])
        lay.addWidget(sp, 1)
        self._ids = []

    # ---------------- actions
    def current(self):
        r = self.table.currentRow()
        return self._ids[r] if 0 <= r < len(self._ids) else None

    def import_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Import PDF files", "", "PDF files (*.pdf)")
        if not files:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        errors, last = [], None
        try:
            for f in files:
                try:
                    last, created = self.ctx.docs.import_pdf(f)
                except Exception as e:
                    errors.append(f"{os.path.basename(f)}: {e}")
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh(); self.go("reload_docs")
        if errors:
            warn(self, "Import problems", "\n".join(errors))

    def recheck(self):
        self.ctx.docs.check_all(); self.refresh()

    def relink(self):
        d = self.current()
        if not d:
            return
        f, _ = QFileDialog.getOpenFileName(self, "Locate the PDF", "", "PDF files (*.pdf)")
        if f:
            try:
                msg = self.ctx.docs.relink(d, f)
                if msg:
                    warn(self, "Check this document", msg)
            except Exception as e:
                warn(self, "Cannot use this file", str(e))
            self.refresh()

    def accept(self):
        d = self.current()
        if d and ask(self, "Accept changed file", "The PDF changed since it was imported. Page statuses are kept by page number.\n"
                     "If pages were inserted or removed, earlier statuses may no longer match the right pages.\n\nAccept the new file?", "Accept"):
            m = self.ctx.docs.accept_modified(d)
            if m:
                warn(self, "Page count changed", m)
            self.refresh(); self.go("reload_docs")

    def remove(self):
        d = self.current()
        if d and ask(self, "Remove document",
                     "Remove this PDF from the library?\nIts page statuses and book plans are deleted. Print history is kept.", "Remove"):
            self.ctx.docs.remove(d); self.refresh(); self.go("reload_docs")

    def use_chapter(self):
        it = self.tree.currentItem()
        d = self.current()
        if it and d:
            a, b = it.data(0, Qt.ItemDataRole.UserRole)
            self.go("normal", doc_id=d, spec=f"{a}-{b}")

    # ---------------- display
    def refresh(self):
        keep = self.current()
        rows, self._ids = [], []
        for d in self.ctx.docs.all():
            c = self.ctx.tracker.counts(d["id"])
            state = {"ok": "OK", "missing": "MISSING", "modified": "MODIFIED"}.get(d["file_state"], d["file_state"])
            rows.append([d["filename"], f"{d['page_count']:,}", f"{(d['file_size'] or 0) / 1048576:.1f} MB", f"{c['printed']:,}", f"{c['pending']:,}", state])
            self._ids.append(d["id"])
        fill_table(self.table, rows)
        if keep in self._ids:
            self.table.selectRow(self._ids.index(keep))
        elif self._ids and self.table.currentRow() < 0:
            self.table.selectRow(0)

    def show_doc(self):
        d = self.current()
        self.btn_relink.setEnabled(bool(d)); self.btn_accept.setEnabled(bool(d)); self.btn_remove.setEnabled(bool(d))
        if not d:
            return
        doc = self.ctx.docs.get(d)
        state = doc["file_state"]
        warn_txt = {"missing": "<br><b style='color:#e04646'>The file was moved or deleted. Use \u201cLocate moved file\u201d.</b>",
                    "modified": "<br><b style='color:#f2994a'>The file was modified after import. Printing is blocked until you accept the change.</b>"}.get(state, "")
        self.info.setText(f"<b>{doc['filename']}</b><br>{doc['path']}<br>Pages: {doc['page_count']:,} &nbsp; Title: {doc['title'] or '-'} &nbsp; "
                          f"Author: {doc['author'] or '-'}<br>Imported: {doc['imported_at']}{warn_txt}")
        self.tree.clear()
        stack = {}
        for b in self.ctx.docs.bookmarks(d):
            it = QTreeWidgetItem([b["title"], f"{b['page_no']}\u2013{b['end_page']}"])
            it.setData(0, Qt.ItemDataRole.UserRole, (b["page_no"], b["end_page"]))
            parent = stack.get(b["level"] - 1)
            (parent or self.tree.invisibleRootItem()).addChild(it)
            stack[b["level"]] = it
        self.tree.expandAll()
        self.btn_chapter.setEnabled(self.tree.topLevelItemCount() > 0)
        self.spin.blockSignals(True); self.spin.setMaximum(doc["page_count"]); self.spin.setValue(1); self.spin.blockSignals(False)
        self.render()

    def render(self):
        d = self.current()
        if not d or self.ctx.docs.get(d)["file_state"] == "missing":
            self.preview.setText("Preview not available (file missing)")
            return
        try:
            raw, w, h, stride = self.ctx.docs.render_page(d, self.spin.value(), max(self.preview.width() - 20, 300))
            self.preview.setPixmap(QPixmap.fromImage(QImage(raw, w, h, stride, QImage.Format.Format_RGB888).copy()))
        except Exception as e:
            self.preview.setText(f"Cannot render preview: {e}")
