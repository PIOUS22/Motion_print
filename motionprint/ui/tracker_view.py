from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget)

from ..config import STATUSES, STATUS_LABEL, STATUS_COLOR, STATUS_HELP
from ..ranges import parse_spec, format_ranges
from .common import View, DocCombo
from .widgets import PageGridWidget, Legend, make_table, fill_table, label, info, warn, ask


class TrackerView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Page Tracker", "h1"))
        top = QHBoxLayout(); self.doc = DocCombo(ctx); top.addWidget(self.doc)
        self.search = QSpinBox(); self.search.setMinimum(1); b = QPushButton("Go to page"); b.clicked.connect(self.goto)
        top.addWidget(QLabel("Page")); top.addWidget(self.search); top.addWidget(b); top.addStretch(); lay.addLayout(top)
        self.legend = Legend(); lay.addWidget(self.legend)
        flt = QHBoxLayout(); flt.addWidget(QLabel("Highlight:")); self.checks = {}
        for s in STATUSES:
            c = QCheckBox(STATUS_LABEL[s]); c.setStyleSheet(f"color:{STATUS_COLOR[s]}; font-weight:600"); c.toggled.connect(self.apply_filter)
            self.checks[s] = c; flt.addWidget(c)
        flt.addStretch(); lay.addLayout(flt)
        sp = QSplitter(Qt.Orientation.Horizontal); lay.addWidget(sp, 1)
        self.grid = PageGridWidget(cell=16); sp.addWidget(self.grid)
        side = QWidget(); sl = QVBoxLayout(side); sl.setContentsMargins(0, 0, 0, 0)
        g = QGroupBox("Selection"); gl = QVBoxLayout(g)
        self.sel_lbl = QLabel("Nothing selected"); self.sel_lbl.setWordWrap(True); gl.addWidget(self.sel_lbl)
        row = QHBoxLayout(); self.rng = QLineEdit(); self.rng.setPlaceholderText("range e.g. 1-250, 300"); bb = QPushButton("Select"); bb.clicked.connect(self.select_range)
        row.addWidget(self.rng); row.addWidget(bb); gl.addLayout(row)
        self.info = QLabel(); self.info.setWordWrap(True); self.info.setTextFormat(Qt.TextFormat.RichText); gl.addWidget(self.info)
        sl.addWidget(g)
        g = QGroupBox("Change status (manual)"); gl = QVBoxLayout(g)
        for text, st in (("Mark as Printed", "printed"), ("Mark as Failed", "failed"), ("Mark as Cancelled", "cancelled"), ("Reset to Pending", "pending"), ("Mark as Unverified", "unverified")):
            b = QPushButton(text); b.clicked.connect(lambda _=False, s=st: self.set_selected(s)); gl.addWidget(b)
        rb = QPushButton("Retry selected pages\u2026"); rb.setObjectName("primary"); rb.clicked.connect(self.retry); gl.addWidget(rb)
        sl.addWidget(g)
        sl.addWidget(label("Page history", "muted"))
        self.hist = make_table(["Time", "From", "To", "Source", "Note"], [130, 80, 80, 70]); sl.addWidget(self.hist, 1)
        sp.addWidget(side); sp.setSizes([760, 380])
        self.grid.pageClicked.connect(self.show_page); self.grid.selectionChanged.connect(self.sel_changed)
        self.doc.docChanged.connect(lambda _: self.refresh())
        self.doc.reload()

    def apply_filter(self):
        self.grid.set_filter([s for s, c in self.checks.items() if c.isChecked()])

    def goto(self):
        p = self.search.value()
        self.grid.scroll_to_page(p); self.grid.set_selection([p]); self.show_page(p)

    def select_range(self):
        d = self.doc.doc_id
        try:
            self.grid.set_selection(parse_spec(self.rng.text(), self.ctx.docs.get(d)["page_count"]))
        except ValueError as e:
            warn(self, "Range", str(e))

    def sel_changed(self):
        pg = self.grid.selected_pages()
        self.sel_lbl.setText(f"<b>{len(pg):,}</b> page(s): {format_ranges(pg, limit=8)}" if pg else "Nothing selected")

    def show_page(self, p):
        d = self.doc.doc_id
        r = self.ctx.tracker.page_info(d, p)
        if not r:
            return
        self.info.setText(f"<b>Page {p}</b> \u2013 <span style='color:{STATUS_COLOR[r['status']]}'><b>{STATUS_LABEL[r['status']]}</b></span><br>"
                          f"{STATUS_HELP[r['status']]}<br>Attempts: {r['attempts']} &nbsp; Last job: {r['last_job_id'] or '-'} &nbsp; Updated: {r['updated_at']}")
        fill_table(self.hist, [[h["ts"], h["old_status"], h["new_status"], h["source"], h["note"]] for h in self.ctx.tracker.history(d, p)])

    def set_selected(self, st):
        d, pg = self.doc.doc_id, self.grid.selected_pages()
        if not pg:
            info(self, "Selection", "Select pages in the grid first."); return
        cur = self.ctx.tracker.status_of(d, pg)
        n_printed = sum(1 for s in cur.values() if s == "printed")
        extra = f"\n\n{n_printed:,} of them are currently confirmed Printed and will be overwritten." if n_printed and st != "printed" else ""
        if not ask(self, "Change status", f"Mark {len(pg):,} page(s) ({format_ranges(pg, limit=4)}) as {STATUS_LABEL[st]}?{extra}", "Change"):
            return
        self.ctx.tracker.set_status(d, pg, st, source="user", note="manual change")
        self.after_change(d)

    def after_change(self, d):
        for p in self.ctx.db.query("SELECT id FROM book_settings WHERE doc_id=?", (d,)):
            self.ctx.plans.refresh_from_pages(p["id"])
        self.refresh()

    def retry(self):
        d, pg = self.doc.doc_id, self.grid.selected_pages()
        if not pg:
            info(self, "Retry", "Select the pages to retry first."); return
        busy = [p for p, s in self.ctx.tracker.status_of(d, pg).items() if s in ("printing", "submitted")]
        if busy:
            warn(self, "Retry", "Some selected pages are in an active print job."); return
        self.ctx.tracker.set_status(d, pg, "pending", source="user", note="reset for retry")
        self.after_change(d)
        self.go("normal", doc_id=d, spec=format_ranges(pg, dash="-"))

    def refresh(self):
        d = self.doc.doc_id
        if not d:
            return
        self.grid.set_data(self.ctx.tracker.array(d))
        self.legend.update_counts(self.ctx.tracker.counts(d))
        self.search.setMaximum(self.ctx.docs.get(d)["page_count"])
