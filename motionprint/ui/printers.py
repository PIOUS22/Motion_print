from __future__ import annotations
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QLabel

from PySide6.QtCore import Qt

from ..config import VIRTUAL_PRINTER
from .common import View
from .widgets import make_table, fill_table, label, info, warn, ask


class PrinterView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Printer Manager", "h1"))
        self.banner = QLabel(); self.banner.setWordWrap(True); self.banner.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(self.banner)
        lay.addWidget(label(ctx.backend.limitations, "muted", True))
        self.table = make_table(["Printer", "Default", "Duplex", "Status", "Port", "Driver", "Jobs"], [260, 60, 60, 200, 110, 180])
        self.table.itemSelectionChanged.connect(self.load_queue)
        lay.addWidget(self.table, 1)
        r = QHBoxLayout()
        for t, f in (("Refresh", self.refresh), ("Use as default printer", self.set_default)):
            b = QPushButton(t); b.clicked.connect(f); r.addWidget(b)
        r.addStretch(); lay.addLayout(r)
        lay.addWidget(label("Queue of the selected printer", "muted"))
        self.queue = make_table(["Job", "Document", "User", "Status", "Pages printed", "Total"], [60, 280, 100, 200, 100])
        lay.addWidget(self.queue, 1)
        r = QHBoxLayout()
        for t, a in (("Pause job", "pause"), ("Resume job", "resume"), ("Delete job", "delete")):
            b = QPushButton(t); b.clicked.connect(lambda _=False, x=a: self.job_action(x)); r.addWidget(b)
            if a == "delete":
                b.setObjectName("danger")
        r.addStretch(); lay.addLayout(r)
        self._names, self._jobs = [], []
        self.refresh()

    def refresh(self):
        rows, self._names = [], []
        be = self.ctx.backend
        default = self.ctx.settings.get("default_printer") or be.default_printer()
        reason = "" if be.available else be.unavailable_reason
        self.banner.setText(f"<b style='color:#e04646'>Print system problem:</b> {reason}".replace("\n", "<br>") if reason else
                            f"<span style='color:#2e9e5b'>\u25cf</span> Print system: <b>{be.name}</b> ({be.platform})")
        if be.available:
            try:
                for p in be.list_printers():
                    rows.append([p["name"], "\u2713" if p["is_default"] or p["name"] == default else "", {True: "yes", False: "no", None: "?"}[p["duplex"]],
                                 f"[{p['level']}] {p['status']}", p["port"], p["driver"], p["jobs"]])
                    self._names.append(p["name"])
            except Exception as e:
                self.banner.setText(f"<b style='color:#e04646'>Cannot list printers:</b> {e}")
        rows.append([VIRTUAL_PRINTER, "", "n/a", "Always ready (writes a PDF in the exports folder)", "FILE", "Motion Print", ""])
        self._names.append(VIRTUAL_PRINTER)
        sel = self.table.currentRow()
        fill_table(self.table, rows)
        if sel >= 0:
            self.table.selectRow(sel)

    def current(self):
        r = self.table.currentRow()
        return self._names[r] if 0 <= r < len(self._names) else None

    def load_queue(self):
        p, rows, self._jobs = self.current(), [], []
        if p and self.ctx.backend.available and p != VIRTUAL_PRINTER:
            try:
                for j in self.ctx.backend.list_jobs(p):
                    if j["state"] in ("completed", "cancelled", "aborted") and not j["document"].startswith("MotionPrint"):
                        continue
                    rows.append([j["job_id"], j["document"], j["user"], f"{j['state']}: {j['status_text']}", j["pages_printed"], j["total_pages"]])
                    self._jobs.append(j["job_id"])
            except Exception as e:
                rows.append(["", f"Cannot read queue: {e}", "", "", "", ""])
        fill_table(self.queue, rows)

    def set_default(self):
        p = self.current()
        if p:
            self.ctx.settings.set("default_printer", p); self.refresh()

    def job_action(self, act):
        r, p = self.queue.currentRow(), self.current()
        if p is None or not (0 <= r < len(self._jobs)):
            return
        if act == "delete" and not ask(self, "Delete job", "Delete this job from the print queue? Pages of Motion Print jobs become Cancelled.", "Delete"):
            return
        try:
            self.ctx.backend.control_job(p, self._jobs[r], act)
        except Exception as e:
            warn(self, "Printer", str(e))
        self.load_queue()
