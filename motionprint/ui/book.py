from __future__ import annotations
import pymupdf as fitz
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox, QSplitter, QVBoxLayout, QWidget, QApplication)

from ..controller import PrintError
from ..layout import render_side, slot_rects, sheet_size_pt, export_imposed_pdf
from ..models import BookSettings, PAPERS_MM, BOOK_TO_SHEET, BOOK_SIZES
from ..ranges import parse_spec, format_ranges
from .common import View, DocCombo, PrinterCombo
from .dialogs import ManualDuplexDialog, SpineDialog
from .normal import spin
from .widgets import SheetPreview, make_table, fill_table, label, info, warn, ask

SIGS = [("Whole book as one stack", 0), ("4 pages", 4), ("8 pages", 8), ("16 pages", 16), ("24 pages", 24), ("32 pages", 32), ("Custom\u2026", -1)]


class BookPrintView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        self.book_id = None
        self.bs: BookSettings | None = None
        outer = QVBoxLayout(self)
        outer.addWidget(label("Book Printing", "h1"))
        sp = QSplitter(Qt.Orientation.Horizontal)
        outer.addWidget(sp, 1)

        # ---------------- left: settings
        sc = QScrollArea(); sc.setWidgetResizable(True); body = QWidget(); sc.setWidget(body); lay = QVBoxLayout(body)
        g = QGroupBox("Document"); f = QFormLayout(g)
        self.doc = DocCombo(ctx); f.addRow("PDF", self.doc)
        self.spec = QLineEdit(); self.spec.setPlaceholderText("pages to include (empty = all)"); f.addRow("Pages", self.spec)
        self.plan = QComboBox(); f.addRow("Saved plan", self.plan)
        lay.addWidget(g)
        g = QGroupBox("Book and paper"); f = QFormLayout(g)
        self.bsize = QComboBox(); self.bsize.addItems(BOOK_SIZES); f.addRow("Book size (trim)", self.bsize)
        self.paper = QComboBox(); self.paper.addItems(list(PAPERS_MM) + ["Custom"]); f.addRow("Sheet paper (landscape)", self.paper)
        cw = QHBoxLayout(); self.cw, self.ch = spin(50, 1000, 210), spin(50, 1000, 297); cw.addWidget(self.cw); cw.addWidget(QLabel("\u00d7")); cw.addWidget(self.ch)
        f.addRow("Custom sheet (W\u00d7H)", cw)
        self.binding = QComboBox(); self.binding.addItem("Left binding (normal books)", "left"); self.binding.addItem("Right binding (right-to-left books)", "right"); f.addRow("Binding", self.binding)
        self.sig = QComboBox(); [self.sig.addItem(t, v) for t, v in SIGS]; f.addRow("Signature size", self.sig)
        self.sigc = QSpinBox(); self.sigc.setRange(4, 400); self.sigc.setSingleStep(4); self.sigc.setValue(12); f.addRow("Custom signature", self.sigc)
        self.pad = QCheckBox("Pad last signature to full size"); f.addRow("", self.pad)
        self.blank = QLineEdit(); self.blank.setPlaceholderText("e.g. 0, 12   (insert a blank after these pages; 0 = before page 1)"); f.addRow("Extra blank pages", self.blank)
        self.cf, self.cb = QSpinBox(), QSpinBox(); f.addRow("Front cover pages (printed separately)", self.cf); f.addRow("Back cover pages (printed separately)", self.cb)
        lay.addWidget(g)
        g = QGroupBox("Margins and scaling"); f = QFormLayout(g)
        self.inner, self.outer, self.top, self.bottom = spin(0, 60, 0), spin(0, 60, 5), spin(0, 60, 5), spin(0, 60, 5)
        f.addRow("Inner margin (gutter)", self.inner); f.addRow("Outer margin", self.outer); f.addRow("Top margin", self.top); f.addRow("Bottom margin", self.bottom)
        self.scale = QComboBox(); self.scale.addItem("Fit to page slot", "fit"); self.scale.addItem("Actual size (never enlarged)", "actual"); self.scale.addItem("Custom scale", "custom")
        self.pct = spin(10, 400, 100, 0, " %"); f.addRow("Scaling", self.scale); f.addRow("Custom scale", self.pct)
        lay.addWidget(g)
        g = QGroupBox("Printing"); f = QFormLayout(g)
        self.printer = PrinterCombo(ctx); f.addRow("Printer", self.printer)
        self.dmode = QComboBox(); self.dmode.addItem("Automatic duplex (printer flips)", "auto"); self.dmode.addItem("Manual duplex (assistant)", "manual"); f.addRow("Duplex", self.dmode)
        self.flip = QComboBox(); self.flip.addItem("Short edge (booklets, landscape sheets)", "short"); self.flip.addItem("Long edge", "long"); f.addRow("Flip edge", self.flip)
        self.copies = QSpinBox(); self.copies.setRange(1, 999); f.addRow("Copies", self.copies)
        lay.addWidget(g)
        b = QPushButton("Generate / verify plan"); b.setObjectName("primary"); b.clicked.connect(self.generate); lay.addWidget(b)
        self.plan_info = QLabel(); self.plan_info.setWordWrap(True); self.plan_info.setTextFormat(Qt.TextFormat.RichText); lay.addWidget(self.plan_info)
        lay.addStretch()
        sp.addWidget(sc)

        # ---------------- right: preview + signatures
        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0)
        nav = QHBoxLayout(); nav.addWidget(label("Sheet preview", "muted"))
        self.pv_sheet = QSpinBox(); self.pv_sheet.setMinimum(1); self.pv_side = QComboBox(); self.pv_side.addItems(["Front", "Back"])
        nav.addWidget(QLabel("Sheet")); nav.addWidget(self.pv_sheet); nav.addWidget(self.pv_side); nav.addStretch(); rl.addLayout(nav)
        self.preview = SheetPreview(); rl.addWidget(self.preview, 3)
        self.cap = QLabel(); self.cap.setObjectName("muted"); self.cap.setWordWrap(True); rl.addWidget(self.cap)
        rl.addWidget(label("Signatures (select rows, then print)", "muted"))
        self.sigs = make_table(["Sig", "PDF pages", "Pages", "Sides", "Sheets", "Status", "Attempts"], [45, 110, 60, 55, 60, 90])
        self.sigs.setSelectionMode(self.sigs.SelectionMode.ExtendedSelection)
        rl.addWidget(self.sigs, 2)
        r1 = QHBoxLayout(); self.sigsel = QLineEdit(); self.sigsel.setPlaceholderText("signatures e.g. 1-3, 5"); bs_ = QPushButton("Select"); bs_.clicked.connect(self.select_sigs)
        r1.addWidget(self.sigsel); r1.addWidget(bs_); rl.addLayout(r1)
        r2 = QHBoxLayout()
        self.b_print = QPushButton("Print selected signatures"); self.b_print.setObjectName("primary"); self.b_print.clicked.connect(lambda: self.print_selected(False))
        self.b_retry = QPushButton("Retry failed"); self.b_retry.clicked.connect(lambda: self.print_selected(True))
        self.b_test = QPushButton("Test print sheet 1"); self.b_test.clicked.connect(self.test_print)
        for w in (self.b_print, self.b_retry, self.b_test):
            r2.addWidget(w)
        rl.addLayout(r2)
        r3 = QHBoxLayout()
        b1 = QPushButton("Export imposed PDF\u2026"); b1.clicked.connect(self.export_pdf)
        b2 = QPushButton("Cover && spine tool\u2026"); b2.clicked.connect(self.spine)
        r3.addWidget(b1); r3.addWidget(b2); r3.addStretch(); rl.addLayout(r3)
        sc.setMinimumWidth(470)
        sp.addWidget(right); sp.setSizes([480, 760])

        self.doc.docChanged.connect(lambda _: self.load_plans())
        self.plan.currentIndexChanged.connect(self.plan_chosen)
        self.pv_sheet.valueChanged.connect(self.render_preview); self.pv_side.currentIndexChanged.connect(self.render_preview)
        self.bsize.currentTextChanged.connect(self.book_size_changed)
        self.doc.reload()
        self.book_size_changed(self.bsize.currentText())
        self.bsize.setCurrentText(ctx.settings.get("default_book_size"))
        i = self.binding.findData(ctx.settings.get("default_binding")); self.binding.setCurrentIndex(max(i, 0))
        i = self.sig.findData(ctx.settings.get("default_signature")); self.sig.setCurrentIndex(max(i, 0))
        self.dmode.setCurrentIndex(max(self.dmode.findData(ctx.settings.get("book_duplex")), 0))
        self.flip.setCurrentIndex(max(self.flip.findData(ctx.settings.get("book_flip_edge")), 0))
        self.load_plans()

    # ---------------- settings <-> form
    def book_size_changed(self, name):
        if name in BOOK_TO_SHEET:
            self.paper.setCurrentText(BOOK_TO_SHEET[name])

    def collect(self) -> BookSettings:
        sig = self.sig.currentData()
        sig = self.sigc.value() if sig == -1 else sig
        sig = (sig // 4) * 4 if sig else 0
        blanks = []
        for t in self.blank.text().replace(";", ",").split(","):
            if t.strip().isdigit():
                blanks.append(int(t))
        return BookSettings(paper=self.paper.currentText(), paper_w_mm=self.cw.value(), paper_h_mm=self.ch.value(), book_size=self.bsize.currentText(),
                            binding=self.binding.currentData(), signature_size=sig, pad_to_signature=self.pad.isChecked(), flip_edge=self.flip.currentData(),
                            duplex_mode=self.dmode.currentData(), cover_front=self.cf.value(), cover_back=self.cb.value(), blank_after=blanks,
                            inner_mm=self.inner.value(), outer_mm=self.outer.value(), top_mm=self.top.value(), bottom_mm=self.bottom.value(),
                            scale_mode=self.scale.currentData(), scale_pct=self.pct.value(), copies=self.copies.value())

    def apply(self, bs: BookSettings):
        self.bsize.setCurrentText(bs.book_size); self.paper.setCurrentText(bs.paper); self.cw.setValue(bs.paper_w_mm); self.ch.setValue(bs.paper_h_mm)
        self.binding.setCurrentIndex(max(self.binding.findData(bs.binding), 0))
        i = self.sig.findData(bs.signature_size)
        if i < 0:
            self.sig.setCurrentIndex(self.sig.count() - 1); self.sigc.setValue(bs.signature_size)
        else:
            self.sig.setCurrentIndex(i)
        self.pad.setChecked(bs.pad_to_signature); self.blank.setText(", ".join(map(str, bs.blank_after)))
        self.cf.setValue(bs.cover_front); self.cb.setValue(bs.cover_back)
        self.inner.setValue(bs.inner_mm); self.outer.setValue(bs.outer_mm); self.top.setValue(bs.top_mm); self.bottom.setValue(bs.bottom_mm)
        self.scale.setCurrentIndex(max(self.scale.findData(bs.scale_mode), 0)); self.pct.setValue(bs.scale_pct)
        self.dmode.setCurrentIndex(max(self.dmode.findData(bs.duplex_mode), 0)); self.flip.setCurrentIndex(max(self.flip.findData(bs.flip_edge), 0))
        self.copies.setValue(bs.copies)

    # ---------------- plans
    def load_plans(self):
        d = self.doc.doc_id
        self.plan.blockSignals(True); self.plan.clear(); self.plan.addItem("(new plan)", 0)
        if d:
            for p in self.ctx.plans.plans_for_doc(d):
                self.plan.addItem(f"#{p['id']}  {p['created_at'][:16]}  {p['total_sheets']} sheets", p["id"])
        self.plan.blockSignals(False)
        if self.plan.count() > 1:
            self.plan.setCurrentIndex(1)
        self.plan_chosen()

    def plan_chosen(self):
        bid = self.plan.currentData()
        self.book_id = bid or None
        if self.book_id:
            self.bs = self.ctx.plans.load_settings(self.book_id)
            self.apply(self.bs)
            self.ctx.plans.refresh_from_pages(self.book_id)
            p = self.ctx.db.one("SELECT * FROM book_settings WHERE id=?", (self.book_id,))
            self.plan_info.setText(f"<b>Plan #{self.book_id}</b>: {p['total_pages']:,} pages \u2192 {p['imposed_positions']:,} page positions "
                                   f"({p['blank_positions']} blank), {p['total_sheets']:,} physical sheets. <span style='color:#2e9e5b'>Imposition verified \u2713</span>")
            n = self.ctx.db.scalar("SELECT COUNT(*) FROM physical_sheets WHERE book_id=?", (self.book_id,), 1)
            self.pv_sheet.blockSignals(True); self.pv_sheet.setMaximum(max(1, p["total_sheets"])); self.pv_sheet.setValue(1); self.pv_sheet.blockSignals(False)
        else:
            self.bs = None
            self.plan_info.setText("No plan yet. Set the options and press \u201cGenerate / verify plan\u201d.")
        self.refresh_sigs(); self.render_preview()

    def generate(self):
        d = self.doc.doc_id
        if not d:
            warn(self, "Book", "Import a PDF first."); return
        try:
            n = self.ctx.docs.get(d)["page_count"]
            sel = parse_spec(self.spec.text(), n) if self.spec.text().strip() else None
            bs = self.collect()
            QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
            try:
                res = self.ctx.plans.create_plan(d, bs, sel)
            finally:
                QApplication.restoreOverrideCursor()
        except Exception as e:
            warn(self, "Cannot create plan", str(e)); return
        self.load_plans()
        i = self.plan.findData(res["book_id"]); self.plan.setCurrentIndex(i)

    def refresh_sigs(self):
        rows, self._sig_nos = [], []
        if self.book_id:
            for s in self.ctx.plans.signatures(self.book_id):
                rows.append([s["sig_no"], f"{s['first_page']}\u2013{s['last_page']}" if s["first_page"] else "blank", s["page_count"], s["sheet_count"] * 2,
                             s["sheet_count"], s["status"], s["attempts"]])
                self._sig_nos.append(s["sig_no"])
        fill_table(self.sigs, rows, 5)

    def refresh(self):
        if self.book_id and not self.ctx.controller.active_jobs():
            return
        if self.book_id:
            self.ctx.plans.refresh_from_pages(self.book_id)
            self.refresh_sigs()

    def select_sigs(self):
        try:
            want = set(parse_spec(self.sigsel.text(), max(self._sig_nos or [1])))
        except ValueError as e:
            warn(self, "Signatures", str(e)); return
        self.sigs.clearSelection()
        for r, n in enumerate(self._sig_nos):
            if n in want:
                self.sigs.selectRow(r) if False else self.sigs.selectionModel().select(self.sigs.model().index(r, 0), self.sigs.selectionModel().SelectionFlag.Select | self.sigs.selectionModel().SelectionFlag.Rows)

    def selected_sigs(self):
        return sorted({self._sig_nos[i.row()] for i in self.sigs.selectedIndexes()})

    # ---------------- preview
    def render_preview(self):
        if not self.book_id or not self.doc.doc_id:
            self.preview.set_data(None, [], [], "No plan", "left"); return
        sheet, side = self.pv_sheet.value(), "front" if self.pv_side.currentIndex() == 0 else "back"
        r = self.ctx.db.one("SELECT * FROM physical_sheets WHERE book_id=? AND sheet_no=? AND side=?", (self.book_id, sheet, side))
        if not r:
            return
        bs = self.ctx.plans.load_settings(self.book_id)
        try:
            src, out = fitz.open(self.ctx.docs.get(self.doc.doc_id)["path"]), fitz.open()
            page = render_side(out, src, [r["left_page"], r["right_page"]], bs)
            pix = page.get_pixmap(dpi=60, alpha=False)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            W, H = sheet_size_pt(bs)
            rects = [(a.x0 / W, a.y0 / H, a.x1 / W, a.y1 / H) for a in slot_rects(bs)]
            labels = [f"PDF p{p}" if p else "BLANK" for p in (r["left_page"], r["right_page"])]
            sig = self.ctx.db.scalar("SELECT sig_no FROM book_signatures WHERE id=?", (r["signature_id"],))
            self.preview.set_data(img, rects, labels, f"Sheet {sheet} \u2013 {side.upper()}  (signature {sig}, print order #{r['seq']})", bs.binding)
            self.cap.setText(f"Left: PDF page {r['left_page'] or 'blank'} (book page {r['left_book']})   |   Right: PDF page {r['right_page'] or 'blank'} "
                             f"(book page {r['right_book']})   |   Status: {r['status']}")
            src.close(); out.close()
        except Exception as e:
            self.cap.setText(f"Preview error: {e}")

    # ---------------- printing
    def _ready(self):
        if not self.book_id:
            warn(self, "Book", "Generate a plan first."); return False
        st = self.ctx.docs.check_file(self.doc.doc_id)
        if st != "ok":
            warn(self, "PDF problem", f"The PDF file is {st}. Fix it in the PDF Library first."); return False
        return True

    def print_selected(self, retry):
        sigs = self.selected_sigs()
        if not sigs:
            info(self, "Signatures", "Select one or more signature rows first."); return
        self.print_signature_list(self.book_id, sigs, retry)

    def print_signature_list(self, book_id, sigs, retry=False, batch_id=None):
        self.book_id = book_id if book_id == self.book_id else self.book_id
        if not self._ready():
            return
        bs = self.ctx.plans.load_settings(book_id)
        rows = self.ctx.plans.sheets(book_id, sigs)
        doc = self.doc.doc_id
        force = retry
        if not retry:
            st = self.ctx.tracker.status_of(doc, [p for r in rows for p in self.ctx.plans.sheet_row_pages(r)])
            if any(s in ("printing", "submitted") for s in st.values()):
                warn(self, "Already in a print job", "Some pages of these signatures are currently being printed or waiting in the print queue."); return
            by_sheet = {}
            for r in rows:
                by_sheet.setdefault(r["sheet_no"], []).append(r)
            done = [n for n, rs in by_sheet.items() if all(r["status"] in ("printed", "unverified") for r in rs)]
            if done:
                m = QMessageBox(QMessageBox.Icon.Warning, "Possible duplicate printing",
                                f"{len(done)} selected sheet(s) are already Printed/Unverified ({format_ranges(done, limit=6)}).", parent=self)
                s_b = m.addButton("Skip them", QMessageBox.ButtonRole.AcceptRole); r_b = m.addButton("Reprint anyway", QMessageBox.ButtonRole.DestructiveRole)
                m.addButton("Cancel", QMessageBox.ButtonRole.RejectRole); m.exec()
                if m.clickedButton() is s_b:
                    rows = [r for r in rows if r["sheet_no"] not in set(done)]
                elif m.clickedButton() is r_b:
                    force = True
                else:
                    return
        else:
            bad = {r["sheet_no"] for r in rows if r["status"] in ("failed", "cancelled")}
            rows = [r for r in rows if r["sheet_no"] in bad]
            if not rows:
                info(self, "Retry", "None of the selected signatures has failed or cancelled sheets."); return
        if not rows:
            return
        printer, copies = self.printer.printer, self.copies.value()
        n_sheets = len({r["sheet_no"] for r in rows})
        if self.dmode.currentData() == "manual":
            ManualDuplexDialog(self.ctx, doc, book_id, bs, rows, printer, force, self).exec()
            self.refresh(); return
        if self.ctx.settings.get("confirm_before_print") and not ask(
                self, "Start printing?", f"Print {n_sheets} sheet(s) of signature(s) {format_ranges(sigs)} x {copies} copy/copies on \u201c{printer}\u201d\n"
                f"with automatic duplex, flip on {self.flip.currentData()} edge.", "Print"):
            return
        try:
            units = self.ctx.controller.book_units(rows)
            self.ctx.controller.submit_units(doc, units, bs, printer, copies, self.flip.currentData(), "book", force=force, book_id=book_id,
                                             batch_id=batch_id, label=f"Signatures {format_ranges(sigs, limit=4)}")
        except PrintError as e:
            warn(self, "Cannot print", str(e)); return
        self.go("dashboard")

    def test_print(self):
        if not self._ready():
            return
        bs = self.ctx.plans.load_settings(self.book_id)
        rows = self.ctx.plans.sheets(self.book_id)[:2]
        try:
            self.ctx.controller.submit_units(self.doc.doc_id, self.ctx.controller.book_units(rows), bs, self.printer.printer, 1, self.flip.currentData(),
                                             "test", track=False, book_id=self.book_id, silent=True, label="Test print sheet 1")
            info(self, "Test print", "Sheet 1 (front and back) was sent. It is not tracked.\nCheck page order, orientation and the flip edge before printing the book.")
        except PrintError as e:
            warn(self, "Test print", str(e))

    def export_pdf(self):
        if not self._ready():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export imposed PDF", "imposed_book.pdf", "PDF (*.pdf)")
        if not path:
            return
        bs = self.ctx.plans.load_settings(self.book_id)
        units = self.ctx.controller.book_units(self.ctx.plans.sheets(self.book_id))
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            export_imposed_pdf(self.ctx.docs.get(self.doc.doc_id)["path"], units, bs, path)
            info(self, "Export", f"Saved {len(units)} imposed sides.")
        except Exception as e:
            warn(self, "Export", str(e))
        finally:
            QApplication.restoreOverrideCursor()

    def spine(self):
        if self.doc.doc_id:
            SpineDialog(self.ctx, self.doc.doc_id, self.collect(), self).exec()
