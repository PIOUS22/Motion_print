from __future__ import annotations
import datetime as dt
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QComboBox, QDateEdit, QFileDialog, QHBoxLayout, QPushButton, QVBoxLayout, QLabel

from .common import View
from .widgets import make_table, fill_table, label, info, warn


class ReportsView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Reports", "h1"))
        r = QHBoxLayout()
        self.kind = QComboBox(); [self.kind.addItem(t, k) for t, k in (("Daily", "daily"), ("Weekly", "weekly"), ("Monthly", "monthly"), ("Document-wise", "document"))]
        self.d1, self.d2 = QDateEdit(QDate.currentDate().addDays(-30)), QDateEdit(QDate.currentDate())
        for d in (self.d1, self.d2):
            d.setCalendarPopup(True); d.setDisplayFormat("yyyy-MM-dd")
        b = QPushButton("Generate"); b.setObjectName("primary"); b.clicked.connect(self.generate)
        for w in (self.kind, QLabel("from"), self.d1, QLabel("to"), self.d2, b):
            r.addWidget(w)
        r.addStretch(); lay.addLayout(r)
        self.table = make_table(["-"]); lay.addWidget(self.table, 1)
        r = QHBoxLayout()
        for t, f in (("Export PDF\u2026", "pdf"), ("Export CSV\u2026", "csv"), ("Export Excel (XLSX)\u2026", "xlsx")):
            b = QPushButton(t); b.clicked.connect(lambda _=False, x=f: self.export(x)); r.addWidget(b)
        r.addStretch(); lay.addLayout(r)
        self.data = None

    def generate(self):
        self.data = self.ctx.reports.build(self.kind.currentData(), self.d1.date().toString("yyyy-MM-dd"), self.d2.date().toString("yyyy-MM-dd"))
        title, headers, rows = self.data
        self.table.setColumnCount(len(headers)); self.table.setHorizontalHeaderLabels(headers)
        fill_table(self.table, rows)

    def export(self, fmt):
        if not self.data:
            self.generate()
        title, headers, rows = self.data
        path, _ = QFileDialog.getSaveFileName(self, "Export report", f"motionprint_report.{fmt}", f"{fmt.upper()} (*.{fmt})")
        if not path:
            return
        try:
            {"pdf": lambda: self.ctx.reports.to_pdf(path, title, headers, rows), "csv": lambda: self.ctx.reports.to_csv(path, headers, rows),
             "xlsx": lambda: self.ctx.reports.to_xlsx(path, title, headers, rows)}[fmt]()
            info(self, "Report", f"Saved {path}")
        except Exception as e:
            warn(self, "Report", str(e))
