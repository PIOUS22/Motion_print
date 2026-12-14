from __future__ import annotations
from PySide6.QtWidgets import (QHBoxLayout, QVBoxLayout, QPushButton, QProgressBar, QSplitter, QLabel, QFrame, QGridLayout)
from PySide6.QtCore import Qt

from ..config import STATUS_COLOR, JOB_STATUS_LABEL
from .common import View, DocCombo
from .widgets import StatCard, PageGridWidget, Legend, make_table, fill_table, label


class DashboardView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Dashboard", "h1"))
        row = QHBoxLayout()
        self.cards = {k: StatCard(t, c) for k, t, c in [
            ("docs", "Total documents", "#0a5bd6"), ("pages", "Total pages", "#0a5bd6"),
            ("printed", "Printed (confirmed)", STATUS_COLOR["printed"]), ("pending", "Pending", STATUS_COLOR["pending"]),
            ("failed", "Failed", STATUS_COLOR["failed"]), ("active", "Active print jobs", STATUS_COLOR["printing"])]}
        for c in self.cards.values():
            row.addWidget(c)
        lay.addLayout(row)
        self.attention = QLabel()
        self.attention.setWordWrap(True)
        self.attention.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.attention)

        # live job panel
        live = QFrame(); live.setObjectName("card")
        g = QGridLayout(live)
        self.job_title = QLabel("No active print job"); self.job_title.setStyleSheet("font-weight:700; font-size: 12pt;")
        self.bar = QProgressBar()
        self.job_info = QLabel(""); self.job_info.setObjectName("muted")
        self.printer_lbl = QLabel("Printer: -")
        g.addWidget(self.job_title, 0, 0, 1, 4)
        g.addWidget(self.bar, 1, 0, 1, 4)
        g.addWidget(self.job_info, 2, 0, 1, 4)
        g.addWidget(self.printer_lbl, 3, 0, 1, 2)
        self.btn_pause, self.btn_resume, self.btn_cancel = QPushButton("Pause"), QPushButton("Resume"), QPushButton("Cancel job")
        self.btn_cancel.setObjectName("danger")
        for i, b in enumerate((self.btn_pause, self.btn_resume, self.btn_cancel)):
            g.addWidget(b, 3, 2 + i if i < 2 else 4)
        self.btn_pause.clicked.connect(lambda: self._ctl("pause"))
        self.btn_resume.clicked.connect(lambda: self._ctl("resume"))
        self.btn_cancel.clicked.connect(lambda: self._ctl("cancel"))
        lay.addWidget(live)

        sp = QSplitter(Qt.Orientation.Horizontal)
        left = QFrame(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(label("Active print jobs", "muted"))
        self.jobs = make_table(["Job", "Document", "Printer", "Mode", "Pages", "Status", "Speed"], [45, 170, 140, 60, 60, 90])
        ll.addWidget(self.jobs)
        ll.addWidget(label("Recent printing history", "muted"))
        self.hist = make_table(["Job", "Date", "Document", "Pages", "Confirmed", "Unverified", "Outcome"], [45, 85, 170, 60, 75, 80])
        ll.addWidget(self.hist)
        right = QFrame(); rl = QVBoxLayout(right); rl.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout(); top.addWidget(label("Page tracking grid", "muted")); self.doc = DocCombo(ctx); top.addWidget(self.doc); top.addStretch()
        rl.addLayout(top)
        self.grid = PageGridWidget(cell=11)
        rl.addWidget(self.grid, 1)
        self.legend = Legend()
        rl.addWidget(self.legend)
        sp.addWidget(left); sp.addWidget(right); sp.setSizes([560, 560])
        lay.addWidget(sp, 1)
        self.doc.docChanged.connect(lambda _: self.refresh())
        self.doc.reload()

    def _active(self):
        a = self.ctx.controller.active_jobs()
        return a[-1] if a else None

    def _ctl(self, what):
        j = self._active()
        if j:
            getattr(self.ctx.controller, what)(j.id)

    def refresh(self):
        db, tr = self.ctx.db, self.ctx.tracker
        c = tr.counts()
        self.cards["docs"].set(db.scalar("SELECT COUNT(*) FROM documents", (), 0))
        self.cards["pages"].set(sum(c.values()))
        self.cards["printed"].set(c["printed"]); self.cards["pending"].set(c["pending"]); self.cards["failed"].set(c["failed"])
        act = self.ctx.controller.active_jobs()
        self.cards["active"].set(len(act))
        need = c["unverified"]
        self.attention.setText(
            f"<span style='color:{STATUS_COLOR['unverified']}'>\u26a0</span> <b>{need:,}</b> page(s) are <b>Unverified</b> \u2013 the printer/spooler "
            f"reported them but nothing is confirmed yet. Review them in <i>Page Tracker</i>." if need else "")
        j = self._active()
        if j:
            tot = max(len(j.units), 1)
            prog = min(j.progress_units(), tot)
            self.job_title.setText(f"Job {j.id}: {j.label or 'print job'}  \u2013  {JOB_STATUS_LABEL.get(j.status, j.status)}")
            self.bar.setMaximum(tot); self.bar.setValue(prog)
            self.bar.setFormat(f"{prog:,} / {tot:,} sides  ({prog / tot:.0%})")
            spd = j.speed_ppm()
            eta = (tot - prog) / spd if spd > 0 else 0
            self.job_info.setText(f"Speed ~{spd:.0f} sides/min   |   Est. remaining {int(eta // 60)}m {int(eta % 60)}s   |   Started "
                                  f"{__import__('datetime').datetime.fromtimestamp(j.started):%H:%M:%S}" + (f"   |   {j.error}" if j.error else ""))
            self.printer_lbl.setText(f"Printer: {j.printer}")
        else:
            self.job_title.setText("No active print job"); self.bar.setMaximum(1); self.bar.setValue(0); self.bar.setFormat("")
            self.job_info.setText("Printing speed and remaining time appear here while a job runs.")
        for b in (self.btn_pause, self.btn_resume, self.btn_cancel):
            b.setEnabled(bool(j))
        fill_table(self.jobs, [[x.id, x.label or "", x.printer, "", len(x.units), JOB_STATUS_LABEL.get(x.status, x.status), f"{x.speed_ppm():.0f}/min"] for x in act], 5)
        rows = db.query("SELECT * FROM print_history ORDER BY id DESC LIMIT 12")
        import json
        out = []
        for r in rows:
            s = json.loads(r["snapshot_json"] or "{}")
            out.append([r["job_id"], r["print_date"], r["filename"], sum(s.values()), s.get("printed", 0), s.get("unverified", 0), r["outcome"]])
        fill_table(self.hist, out)
        d = self.doc.doc_id
        if d:
            self.grid.set_data(tr.array(d))
            self.legend.update_counts(tr.counts(d))
