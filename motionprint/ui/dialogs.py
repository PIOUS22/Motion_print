from __future__ import annotations
import json
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QPushButton, QSpinBox, QVBoxLayout, QPlainTextEdit)

from ..controller import PrintError
from ..covers import spine_width_mm, sheets_for_pages, make_cover_spread
from ..models import PAPERS_MM
from .widgets import label, info, warn, ask


class ConfirmJobDialog(QDialog):
    """Shown when a job finished at job level. Pages stay 'Unverified' until the user decides."""
    def __init__(self, ctx, job_id, parent=None):
        super().__init__(parent)
        self.ctx, self.job_id = ctx, job_id
        j = ctx.db.one("SELECT * FROM print_jobs WHERE id=?", (job_id,))
        self.setWindowTitle(f"Job {job_id} finished \u2013 confirm output")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)
        virt = "no paper" in (j["printer_name"] or "")
        n = j["total_pages"]
        lay.addWidget(label(f"<b>{j['doc_name']}</b> \u2013 {n:,} page(s) on \u201c{j['printer_name']}\u201d", wrap=True))
        lay.addWidget(label(
            ("This was a PDF-file job (no paper).<br>" if virt else
             "The Windows spooler reports this job as finished. That does <b>not</b> prove every page came out of the printer"
             f" (confidence: {j['confidence'] or 'unknown'}).<br>") +
            "Look at the printed pages, then choose:", wrap=True))
        row = QHBoxLayout()
        a = QPushButton("All pages printed correctly"); a.setObjectName("primary"); a.clicked.connect(lambda: self.done_with("printed"))
        b = QPushButton("Decide later (keep Unverified)"); b.clicked.connect(self.accept)
        c = QPushButton("Printing failed"); c.setObjectName("danger"); c.clicked.connect(lambda: self.done_with("failed"))
        for w in (a, b, c):
            row.addWidget(w)
        lay.addLayout(row)
        lay.addWidget(label("For partial results use Page Tracker: select the good pages and mark them Printed.", "muted", True))

    def done_with(self, status):
        self.ctx.controller.confirm_job(self.job_id, status)
        self.accept()


class RecoveryDialog(QDialog):
    def __init__(self, ctx, report, parent=None):
        super().__init__(parent)
        self.ctx, self.report, self.choice = ctx, report, None
        self.setWindowTitle("Previous session interrupted")
        self.setMinimumSize(640, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(label(f"<h3>Previous session interrupted</h3>Last activity: {report.last_seen}. Confirmed pages were preserved. "
                            "Pages that were being printed are now <b>Unverified</b> \u2013 they are never assumed printed and never reprinted automatically.", wrap=True))
        t = QPlainTextEdit(); t.setReadOnly(True)
        out = []
        for d in report.docs:
            out += [d.filename, f"  Confirmed printed: {d.printed}", f"  Unverified (check these): {d.unverified}",
                    f"  Pending in the interrupted job: {d.pending}", f"  Failed: {d.failed}   Cancelled: {d.cancelled}", ""]
        t.setPlainText("\n".join(out))
        lay.addWidget(t, 1)
        row = QHBoxLayout()
        for text, key, prim in (("Review unverified pages", "review", True), ("Prepare remaining (pending) pages", "resume", False), ("Close", None, False)):
            b = QPushButton(text)
            if prim:
                b.setObjectName("primary")
            b.clicked.connect(lambda _=False, k=key: self._pick(k))
            row.addWidget(b)
        lay.addLayout(row)

    def _pick(self, k):
        self.choice = k
        self.accept()


class SpineDialog(QDialog):
    def __init__(self, ctx, doc_id, bs, parent=None):
        super().__init__(parent)
        self.ctx, self.doc_id, self.bs = ctx, doc_id, bs
        self.doc = ctx.docs.get(doc_id)
        self.setWindowTitle("Cover and spine tool")
        f = QFormLayout(self)
        self.folded = QCheckBox("Folded signatures (each sheet counts as two leaves)")
        self.sheets = QSpinBox(); self.sheets.setRange(1, 100000)
        self.thick = QDoubleSpinBox(); self.thick.setDecimals(3); self.thick.setRange(0.01, 2); self.thick.setValue(0.1); self.thick.setSuffix(" mm per sheet")
        self.cover = QDoubleSpinBox(); self.cover.setDecimals(2); self.cover.setRange(0, 5); self.cover.setSuffix(" mm per cover")
        self.res = QLabel()
        self.front, self.back = QSpinBox(), QSpinBox()
        for s in (self.front, self.back):
            s.setRange(0, self.doc["page_count"])
        self.front.setValue(1); self.back.setValue(self.doc["page_count"])
        self.bleed = QDoubleSpinBox(); self.bleed.setValue(3); self.bleed.setSuffix(" mm")
        f.addRow(self.folded); f.addRow("Sheet count", self.sheets); f.addRow("Paper thickness", self.thick); f.addRow("Cover thickness", self.cover)
        f.addRow("Spine width", self.res); f.addRow("Front cover = PDF page", self.front); f.addRow("Back cover = PDF page", self.back); f.addRow("Bleed", self.bleed)
        b = QPushButton("Create cover spread PDF\u2026"); b.setObjectName("primary"); b.clicked.connect(self.make)
        f.addRow(b)
        self.folded.toggled.connect(self.autosheets); self.thick.valueChanged.connect(self.calc); self.cover.valueChanged.connect(self.calc); self.sheets.valueChanged.connect(self.calc)
        self.autosheets()

    def autosheets(self):
        inner = max(1, self.doc["page_count"] - self.bs.cover_front - self.bs.cover_back)
        self.sheets.setValue(sheets_for_pages(inner, self.folded.isChecked()))
        self.calc()

    def calc(self):
        self.res.setText(f"<b>{spine_width_mm(self.sheets.value(), self.thick.value(), self.cover.value(), self.folded.isChecked()):.2f} mm</b>")

    def make(self):
        w, h = PAPERS_MM.get(self.bs.book_size, (self.bs.paper_w_mm, self.bs.paper_h_mm))
        path, _ = QFileDialog.getSaveFileName(self, "Save cover spread", "cover_spread.pdf", "PDF (*.pdf)")
        if path:
            try:
                make_cover_spread(self.doc["path"], path, self.front.value(), self.back.value(),
                                  spine_width_mm(self.sheets.value(), self.thick.value(), self.cover.value(), self.folded.isChecked()),
                                  min(w, h), max(w, h), self.bleed.value(), self.bs.binding)
                info(self, "Cover", "Cover spread saved. Print it separately on your cover stock.")
            except Exception as e:
                warn(self, "Cover", str(e))


class ManualDuplexDialog(QDialog):
    """Fronts first, reload instructions, then backs. Never marks anything printed on its own."""
    def __init__(self, ctx, doc_id, book_id, bs, sheets, printer, force=False, parent=None):
        super().__init__(parent)
        self.ctx, self.doc_id, self.book_id, self.bs, self.sheets, self.printer, self.force = ctx, doc_id, book_id, bs, sheets, printer, force
        self.jobs: list[int] = []
        self.watch_id, self.state, self.test = None, "ready", False
        self.setWindowTitle("Manual duplex assistant")
        self.setMinimumWidth(560)
        n = len({s["sheet_no"] for s in sheets})
        lay = QVBoxLayout(self)
        lay.addWidget(label(f"<h3>Manual duplex \u2013 {n} sheet(s)</h3>Step 1: print all front sides. Step 2: reload the paper. Step 3: print the back sides. "
                            "Keep the batch small enough for your paper tray.", wrap=True))
        self.rev = QCheckBox("Print back sides in reverse order (usual when the printer delivers pages face-down)"); self.rev.setChecked(True)
        self.orient = QComboBox()
        self.orient.addItem("Reinsert in the same direction as the first pass", False)
        self.orient.addItem("Reinsert turned around 180\u00b0 (back pages are rotated to match)", True)
        lay.addWidget(self.rev); lay.addWidget(label("Paper reinsertion orientation", "muted")); lay.addWidget(self.orient)
        self.msg = QLabel(); self.msg.setWordWrap(True); self.msg.setTextFormat(Qt.TextFormat.RichText); lay.addWidget(self.msg)
        self.reloaded = QCheckBox("I have removed the printed fronts and reloaded the paper"); self.reloaded.toggled.connect(self.sync); lay.addWidget(self.reloaded)
        row = QHBoxLayout()
        self.b_test = QPushButton("Test print (sheet 1, not tracked)"); self.b_test.clicked.connect(self.start_test)
        self.b_main = QPushButton(); self.b_main.setObjectName("primary"); self.b_main.clicked.connect(self.main_action)
        row.addWidget(self.b_test); row.addStretch(); row.addWidget(self.b_main); lay.addLayout(row)
        self.timer = QTimer(self); self.timer.timeout.connect(self.poll); self.timer.start(600)
        self.sync()

    # -- helpers
    def units(self, side, test=False):
        rows = self.sheets[:1] if test else self.sheets
        return self.ctx.controller.book_units(rows, side, reverse=(side == "back" and self.rev.isChecked() and not test),
                                              rotate_back=self.orient.currentData())

    def submit(self, side, test=False):
        try:
            jid = self.ctx.controller.submit_units(self.doc_id, self.units(side, test), self.bs, self.printer, 1, "none", "book",
                                                   track=not test, force=self.force, book_id=self.book_id, silent=True,
                                                   label=f"Manual duplex {side}{' (test)' if test else ''}")
        except PrintError as e:
            warn(self, "Cannot print", str(e)); return
        self.watch_id = jid
        if not test:
            self.jobs.append(jid)

    def poll(self):
        if self.watch_id is None:
            return
        st = self.ctx.db.scalar("SELECT status FROM print_jobs WHERE id=?", (self.watch_id,))
        if st in ("completed", "failed", "cancelled", "interrupted"):
            self.watch_id = None
            if st != "completed":
                self.state = "ready" if self.state == "fronts" else "reload"
                warn(self, "Job did not complete", f"The job ended as \u201c{st}\u201d. You can start this step again.")
            elif self.test:
                self.state = "test_reload" if self.state == "test_front" else "test_done"
            else:
                self.state = "reload" if self.state == "fronts" else "verify"
            self.sync()

    # -- steps
    def start_test(self):
        self.test, self.state = True, "test_front"
        self.submit("front", True); self.sync()

    def main_action(self):
        s = self.state
        if s == "ready":
            self.test, self.state = False, "fronts"; self.submit("front")
        elif s == "reload":
            self.state = "backs"; self.submit("back")
        elif s == "test_reload":
            self.state = "test_back"; self.submit("back", True)
        elif s == "test_done":
            self.test, self.state = False, "ready"
        elif s == "verify":
            for j in self.jobs:
                self.ctx.controller.confirm_job(j, "printed")
            self.accept(); return
        if self.watch_id is None and s in ("ready", "reload", "test_reload"):     # submit was refused
            self.state = s
        self.reloaded.setChecked(False)
        self.sync()

    def sync(self):
        s = self.state
        busy = s in ("fronts", "backs", "test_front", "test_back")
        self.b_test.setEnabled(s in ("ready",))
        self.rev.setEnabled(s in ("ready", "reload", "test_reload")); self.orient.setEnabled(s in ("ready", "reload", "test_reload"))
        self.reloaded.setVisible(s in ("reload", "test_reload"))
        text, btn, ok = {
            "ready": ("Ready. Optionally run the test print first.", "1. Print front sides", True),
            "fronts": ("Printing front sides\u2026", "Printing\u2026", False),
            "reload": ("<b>Fronts done.</b> Take the printed stack out, turn it so the blank sides will be printed, and put it back "
                       "in the tray. For a booklet the flip is on the <b>short edge</b>. Check the pages above, then confirm below.",
                       "2. Print back sides", self.reloaded.isChecked()),
            "backs": ("Printing back sides\u2026", "Printing\u2026", False),
            "verify": ("<b>Both sides were sent.</b> Check the sheets: front/back order and orientation. Pages stay <b>Unverified</b> until you confirm.",
                       "Confirm all printed correctly", True),
            "test_front": ("Printing test front\u2026", "Printing\u2026", False),
            "test_reload": ("Test front printed. Reinsert it like the real batch, tick the box, then print the test back.", "Print test back", self.reloaded.isChecked()),
            "test_back": ("Printing test back\u2026", "Printing\u2026", False),
            "test_done": ("Test finished. The back must carry the facing pages of the front, upright and not mirrored. If it is upside-down, change the "
                          "orientation; if the wrong page is behind, toggle reverse order. Then start the real run.", "Done \u2013 back to the real run", True),
        }[s]
        self.msg.setText(text); self.b_main.setText(btn); self.b_main.setEnabled(ok and not busy)
