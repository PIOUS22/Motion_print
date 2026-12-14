from __future__ import annotations
import json
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QPlainTextEdit, QDialog

from ..reports import job_rows
from .common import View
from .widgets import make_table, fill_table, label, info, ask


class HistoryView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Print History", "h1"))
        r = QHBoxLayout(); self.q = QLineEdit(); self.q.setPlaceholderText("Search document / printer / pages\u2026")
        self.st = QComboBox(); self.st.addItems(["all", "completed", "failed", "cancelled", "interrupted", "rendering", "submitted", "spooled", "printing"])
        b = QPushButton("Details"); b.clicked.connect(self.details)
        c = QPushButton("Confirm unverified pages of this job"); c.clicked.connect(self.confirm)
        for w in (self.q, self.st, b, c):
            r.addWidget(w)
        lay.addLayout(r)
        self.table = make_table(["Job", "Date", "Document", "Printer", "Mode", "Pages", "Confirmed", "Unverified", "Failed", "Cancelled", "Tries", "Status", "Ranges"],
                                [45, 140, 180, 160, 55, 60, 75, 80, 55, 70, 40, 90])
        lay.addWidget(self.table, 1)
        self.q.textChanged.connect(self.refresh); self.st.currentIndexChanged.connect(self.refresh)
        self._ids = []

    def refresh(self):
        where, params = [], []
        if self.st.currentText() != "all":
            where.append("j.status=?"); params.append(self.st.currentText())
        t = self.q.text().strip()
        if t:
            where.append("(j.doc_name LIKE ? OR j.printer_name LIKE ? OR j.selection_spec LIKE ? OR j.label LIKE ?)"); params += [f"%{t}%"] * 4
        rows, self._ids = [], []
        for r in job_rows(self.ctx.db, " AND ".join(where), params)[:1000]:
            rows.append([r["id"], r["created_at"], r["doc_name"], r["printer_name"], r["mode"], r["total_pages"], r["n_printed"], r["n_unverified"],
                         r["n_failed"], r["n_cancelled"], r["attempts"], r["status"], r["selection_spec"]])
            self._ids.append(r["id"])
        fill_table(self.table, rows)

    def current(self):
        r = self.table.currentRow()
        return self._ids[r] if 0 <= r < len(self._ids) else None

    def details(self):
        j = self.current()
        if not j:
            return
        row = self.ctx.db.one("SELECT * FROM print_jobs WHERE id=?", (j,))
        h = self.ctx.db.one("SELECT * FROM print_history WHERE job_id=?", (j,))
        d = QDialog(self); d.setWindowTitle(f"Job {j}"); d.resize(640, 480); lay = QVBoxLayout(d)
        t = QPlainTextEdit(); t.setReadOnly(True)
        lines = [f"{k}: {row[k]}" for k in row.keys() if k != "settings_json"]
        if h:
            lines += ["", f"Batch: {h['batch_info']}", f"Signatures: {h['signature_info']}", f"Outcome: {h['outcome']}", f"Page counts at finish: {h['snapshot_json']}"]
        lines += ["", "Settings:", json.dumps(json.loads(row["settings_json"] or "{}"), indent=2)]
        t.setPlainText("\n".join(lines)); lay.addWidget(t); d.exec()

    def confirm(self):
        j = self.current()
        if j and ask(self, "Confirm pages", "Mark all Unverified pages of this job as Printed? Only do this after checking the printed output.", "Confirm printed"):
            self.ctx.controller.confirm_job(j, "printed"); self.refresh()
