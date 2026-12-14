from __future__ import annotations
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget, QMessageBox)

from ..controller import PrintError
from ..models import LayoutSettings, PAPERS_MM
from ..ranges import parse_spec, apply_order, format_ranges
from .common import View, DocCombo, PrinterCombo
from .widgets import label, info, warn, ask

ORDERS = [("All selected pages, in order", "all"), ("Odd pages only", "odd"), ("Even pages only", "even"),
          ("Reverse order", "reverse"), ("Odd pages, reversed", "odd_reverse"), ("Even pages, reversed", "even_reverse")]
DUPLEX = [("Single-sided", "none"), ("Double-sided \u2013 flip on long edge", "long"), ("Double-sided \u2013 flip on short edge", "short")]


def spin(lo, hi, val, dec=1, suffix=" mm"):
    s = QDoubleSpinBox(); s.setRange(lo, hi); s.setDecimals(dec); s.setValue(val); s.setSuffix(suffix)
    return s


class NormalPrintView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        outer = QVBoxLayout(self)
        outer.addWidget(label("Normal Printing", "h1"))
        outer.addWidget(label("Print selected pages of a PDF. Pages are tracked individually; nothing is marked \u201cPrinted\u201d until it is confirmed.", "muted", True))
        sc = QScrollArea(); sc.setWidgetResizable(True); body = QWidget(); sc.setWidget(body); outer.addWidget(sc, 1)
        lay = QVBoxLayout(body)

        g = QGroupBox("What to print"); f = QFormLayout(g)
        self.doc = DocCombo(ctx); f.addRow("Document", self.doc)
        row = QHBoxLayout(); self.spec = QLineEdit(); self.spec.setPlaceholderText("e.g. 1-500, 650-1000, 1500-end   (empty = all pages)")
        b = QPushButton("All"); b.clicked.connect(lambda: self.spec.setText(""))
        row.addWidget(self.spec, 1); row.addWidget(b); f.addRow("Pages / ranges", row)
        self.order = QComboBox(); [self.order.addItem(t, v) for t, v in ORDERS]; f.addRow("Order / filter", self.order)
        self.skip = QCheckBox("Skip pages that are already Printed or Unverified (prevents duplicate printing)"); self.skip.setChecked(True)
        f.addRow("", self.skip)
        self.summary = QLabel(); self.summary.setWordWrap(True); f.addRow("Result", self.summary)
        lay.addWidget(g)

        g2 = QGroupBox("Printer and paper"); f2 = QFormLayout(g2)
        self.printer = PrinterCombo(ctx); f2.addRow("Printer", self.printer)
        self.duplex = QComboBox(); [self.duplex.addItem(t, v) for t, v in DUPLEX]; f2.addRow("Sides", self.duplex)
        self.copies = QSpinBox(); self.copies.setRange(1, 999); f2.addRow("Copies", self.copies)
        self.nup = QComboBox(); [self.nup.addItem(f"{n} page(s) per side", n) for n in (1, 2, 4, 8)]; f2.addRow("Pages per sheet side", self.nup)
        self.paper = QComboBox(); [self.paper.addItem(k) for k in PAPERS_MM]; self.paper.addItem("Custom"); f2.addRow("Paper size", self.paper)
        cw = QHBoxLayout(); self.cw, self.ch = spin(50, 1000, 210), spin(50, 1000, 297); cw.addWidget(self.cw); cw.addWidget(QLabel("\u00d7")); cw.addWidget(self.ch)
        f2.addRow("Custom size (W \u00d7 H)", cw)
        self.orient = QComboBox(); self.orient.addItems(["portrait", "landscape"]); f2.addRow("Orientation", self.orient)
        self.dpi_note = label("Rendering resolution is set in Settings.", "muted"); f2.addRow("", self.dpi_note)
        lay.addWidget(g2)

        g3 = QGroupBox("Margins and scaling"); f3 = QFormLayout(g3)
        self.m_outer, self.m_top, self.m_bottom, self.m_inner = spin(0, 100, 0), spin(0, 100, 0), spin(0, 100, 0), spin(0, 100, 0)
        f3.addRow("Left/right margin", self.m_outer); f3.addRow("Top margin", self.m_top); f3.addRow("Bottom margin", self.m_bottom)
        f3.addRow("Gap between pages (n-up)", self.m_inner)
        self.scale = QComboBox(); self.scale.addItem("Fit to paper", "fit"); self.scale.addItem("Actual size (never enlarged)", "actual"); self.scale.addItem("Custom scale", "custom")
        self.pct = spin(10, 400, 100, 0, " %"); f3.addRow("Scaling", self.scale); f3.addRow("Custom scale", self.pct)
        lay.addWidget(g3); lay.addStretch()

        bar = QHBoxLayout()
        self.btn_test = QPushButton("Test print (first page, not tracked)"); self.btn_test.clicked.connect(self.test_print)
        self.btn_print = QPushButton("Print"); self.btn_print.setObjectName("primary"); self.btn_print.clicked.connect(self.print_now)
        bar.addWidget(self.btn_test); bar.addStretch(); bar.addWidget(self.btn_print); outer.addLayout(bar)

        for w in (self.spec,):
            w.textChanged.connect(self.update_summary)
        for w in (self.order, self.skip, self.nup, self.duplex):
            (w.currentIndexChanged if isinstance(w, QComboBox) else w.toggled).connect(self.update_summary)
        self.doc.docChanged.connect(lambda _: self.update_summary())
        self.apply_defaults()
        self.doc.reload()

    def apply_defaults(self):
        s = self.ctx.settings
        i = self.paper.findText(s.get("default_paper")); self.paper.setCurrentIndex(max(i, 0))
        i = self.duplex.findData(s.get("duplex_default")); self.duplex.setCurrentIndex(max(i, 0))

    # ------------------------------------------------------------------ collecting
    def settings(self):
        ls = LayoutSettings(kind="normal", paper=self.paper.currentText(), paper_w_mm=self.cw.value(), paper_h_mm=self.ch.value(),
                            orientation=self.orient.currentText(), pages_per_side=self.nup.currentData(),
                            inner_mm=self.m_inner.value(), outer_mm=self.m_outer.value(), top_mm=self.m_top.value(),
                            bottom_mm=self.m_bottom.value(), scale_mode=self.scale.currentData(), scale_pct=self.pct.value())
        return ls, self.printer.printer, self.copies.value(), self.duplex.currentData()

    def selected_pages(self, skip=None):
        d = self.doc.doc_id
        if not d:
            raise ValueError("Import a PDF first (PDF Library).")
        n = self.ctx.docs.get(d)["page_count"]
        pages = apply_order(parse_spec(self.spec.text(), n), self.order.currentData())
        if (self.skip.isChecked() if skip is None else skip):
            st = self.ctx.tracker.status_of(d, pages)
            pages = [p for p in pages if st.get(p) not in ("printed", "unverified")]
        return pages

    def update_summary(self):
        try:
            allp = self.selected_pages(skip=False)
            pages = self.selected_pages()
            n = self.nup.currentData(); sides = -(-len(pages) // n); sheets = -(-sides // 2) if self.duplex.currentData() != "none" else sides
            self.summary.setStyleSheet("")
            self.summary.setText(f"{len(allp):,} pages selected; {len(allp) - len(pages):,} skipped (already printed/unverified) \u2192 "
                                 f"<b>{len(pages):,}</b> to print = {sides:,} sides on {sheets:,} sheet(s).  Ranges: {format_ranges(pages, limit=6) or '-'}")
        except ValueError as e:
            self.summary.setStyleSheet("color:#e04646"); self.summary.setText(str(e))

    def refresh(self):
        self.update_summary()

    def prefill(self, doc_id=None, spec=None):
        if doc_id:
            self.doc.select(doc_id)
        if spec is not None:
            self.spec.setText(spec)
        self.skip.setChecked(False)

    # ------------------------------------------------------------------ actions
    def _check_ready(self):
        d = self.doc.doc_id
        st = self.ctx.docs.check_file(d)
        if st != "ok":
            warn(self, "PDF problem", "The PDF file is " + ("missing" if st == "missing" else "modified since import") + ". Fix it in the PDF Library first.")
            return False
        return True

    def test_print(self):
        try:
            pages = self.selected_pages(skip=False)[:1]
            if not pages or not self._check_ready():
                return
            ls, pr, _, dup = self.settings()
            self.ctx.controller.submit_normal(self.doc.doc_id, pages, ls, pr, 1, dup, mode="test", track=False, silent=True, label="Test print")
            info(self, "Test print", "Test page sent. It is not tracked and does not change any page status.\nCheck orientation, margins and scaling.")
        except (ValueError, PrintError) as e:
            warn(self, "Test print", str(e))

    def print_now(self):
        try:
            pages = self.selected_pages()
        except ValueError as e:
            warn(self, "Pages", str(e)); return
        d = self.doc.doc_id
        if not pages:
            info(self, "Nothing to print", "All selected pages are already printed or awaiting confirmation."); return
        if not self._check_ready():
            return
        st = self.ctx.tracker.status_of(d, pages)
        busy = [p for p, s in st.items() if s in ("printing", "submitted")]
        if busy:
            warn(self, "Pages already in a print job", f"{len(busy):,} selected pages are currently being printed or waiting in the print queue "
                 f"({format_ranges(busy, limit=5)}). Wait for that job to finish, or cancel it first."); return
        done = [p for p, s in st.items() if s in ("printed", "unverified")]
        force = False
        if done:
            m = QMessageBox(QMessageBox.Icon.Warning, "Possible duplicate printing",
                            f"{len(done):,} selected pages are already Printed/Unverified ({format_ranges(done, limit=5)}).", parent=self)
            skip_b = m.addButton("Skip them", QMessageBox.ButtonRole.AcceptRole)
            re_b = m.addButton("Reprint them anyway", QMessageBox.ButtonRole.DestructiveRole)
            m.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
            m.exec()
            if m.clickedButton() is skip_b:
                pages = [p for p in pages if p not in set(done)]
                if not pages:
                    return
            elif m.clickedButton() is re_b:
                force = True
            else:
                return
        ls, pr, copies, dup = self.settings()
        if self.ctx.settings.get("confirm_before_print"):
            if not ask(self, "Start printing?", f"Print {len(pages):,} page(s) ({format_ranges(pages, limit=4)}) x {copies} copy/copies\n"
                       f"on \u201c{pr}\u201d, {self.duplex.currentText().lower()}, {ls.pages_per_side} page(s) per side.", "Print"):
                return
        try:
            self.ctx.controller.submit_normal(d, pages, ls, pr, copies, dup, force=force, label=f"Pages {format_ranges(pages, limit=3)}")
        except PrintError as e:
            warn(self, "Cannot print", str(e)); return
        self.go("dashboard")
