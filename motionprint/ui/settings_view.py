from __future__ import annotations
import os
import sys
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLineEdit, QPushButton, QScrollArea, QSpinBox,
                               QVBoxLayout, QWidget)
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl

from ..models import PAPERS_MM, BOOK_SIZES
from .common import View, PrinterCombo
from .widgets import label, info, warn, ask


class SettingsView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        outer = QVBoxLayout(self)
        outer.addWidget(label("Settings", "h1"))
        sc = QScrollArea(); sc.setWidgetResizable(True); body = QWidget(); sc.setWidget(body); outer.addWidget(sc, 1)
        lay = QVBoxLayout(body)
        g = QGroupBox("Printing defaults"); f = QFormLayout(g)
        self.printer = PrinterCombo(ctx); f.addRow("Default printer", self.printer)
        self.paper = QComboBox(); self.paper.addItems(list(PAPERS_MM)); f.addRow("Default paper size", self.paper)
        self.mode = QComboBox(); [self.mode.addItem(t, v) for t, v in (("Normal printing", "normal"), ("Book printing", "book"), ("Batch printing", "batch"))]; f.addRow("Default print mode", self.mode)
        self.bsize = QComboBox(); self.bsize.addItems(BOOK_SIZES[:-1]); f.addRow("Default book size", self.bsize)
        self.sig = QComboBox(); [self.sig.addItem(t, v) for t, v in (("Whole book", 0), ("4", 4), ("8", 8), ("16", 16), ("24", 24), ("32", 32))]; f.addRow("Default signature size", self.sig)
        self.bind = QComboBox(); self.bind.addItem("Left", "left"); self.bind.addItem("Right", "right"); f.addRow("Default binding", self.bind)
        self.duplex = QComboBox(); [self.duplex.addItem(t, v) for t, v in (("Single-sided", "none"), ("Double-sided, long edge", "long"), ("Double-sided, short edge", "short"))]; f.addRow("Default duplex (normal)", self.duplex)
        self.bduplex = QComboBox(); self.bduplex.addItem("Automatic", "auto"); self.bduplex.addItem("Manual assistant", "manual"); f.addRow("Book duplex", self.bduplex)
        self.flip = QComboBox(); self.flip.addItem("Short edge", "short"); self.flip.addItem("Long edge", "long"); f.addRow("Book flip edge", self.flip)
        self.batch = QSpinBox(); self.batch.setRange(1, 100000); f.addRow("Default batch size", self.batch)
        self.dpi = QComboBox(); [self.dpi.addItem(f"{d} dpi", d) for d in (150, 200, 300, 400, 600)]; f.addRow("Rendering resolution", self.dpi)
        self.confirm = QCheckBox("Ask for confirmation before printing"); f.addRow("", self.confirm)
        self.auto = QCheckBox("Auto-confirm pages as Printed when the spooler reports the job finished (trusts the driver!)"); f.addRow("", self.auto)
        lay.addWidget(g)
        g = QGroupBox("Session and data safety"); f = QFormLayout(g)
        self.autosave = QSpinBox(); self.autosave.setRange(2, 600); self.autosave.setSuffix(" s"); f.addRow("Session heartbeat interval", self.autosave)
        self.backup = QCheckBox("Automatic database backup"); f.addRow("", self.backup)
        self.bhours = QSpinBox(); self.bhours.setRange(1, 168); self.bhours.setSuffix(" h"); f.addRow("Backup every", self.bhours)
        self.bkeep = QSpinBox(); self.bkeep.setRange(1, 200); f.addRow("Backups to keep", self.bkeep)
        self.recov = QComboBox(); self.recov.addItem("Show recovery summary and let me decide", "ask"); self.recov.addItem("Only mark uncertain pages Unverified (quiet)", "quiet"); f.addRow("Recovery behaviour", self.recov)
        r = QHBoxLayout()
        for t, fn in (("Back up now", self.backup_now), ("Restore from backup\u2026", self.restore), ("Open data folder", self.open_folder)):
            b = QPushButton(t); b.clicked.connect(fn); r.addWidget(b)
        r.addStretch(); f.addRow(r)
        lay.addWidget(g)
        g = QGroupBox("Linux / CUPS and updates"); f = QFormLayout(g)
        self.fit = QCheckBox("Fit to page when sending to CUPS (recommended; avoids clipping on printers with unprintable edges)"); f.addRow("", self.fit)
        self.swap = QCheckBox("Invert flip edge on Linux (use if the test print shows the back side upside-down)"); f.addRow("", self.swap)
        self.repo = QLineEdit(); self.repo.setPlaceholderText("owner/name  (GitHub repository that publishes the releases)"); f.addRow("GitHub repository", self.repo)
        self.upd_chk = QCheckBox("Notify me when a new version is released (checks GitHub at start-up and every 6 hours; sends no personal data)"); f.addRow("", self.upd_chk)
        bu = QPushButton("Check now"); bu.clicked.connect(self.check_updates); f.addRow(bu)
        lay.addWidget(g)
        g = QGroupBox("Appearance"); f = QFormLayout(g)
        self.theme = QComboBox(); self.theme.addItem("Light", "light"); self.theme.addItem("Dark", "dark"); f.addRow("Theme", self.theme)
        lay.addWidget(g); lay.addStretch()
        b = QPushButton("Save settings"); b.setObjectName("primary"); b.clicked.connect(self.save); outer.addWidget(b)
        self.load()

    def load(self):
        s = self.ctx.settings
        self.printer.setCurrentText(s.get("default_printer") or self.printer.currentText())
        self.paper.setCurrentText(s.get("default_paper")); self.mode.setCurrentIndex(max(self.mode.findData(s.get("default_mode")), 0))
        self.bsize.setCurrentText(s.get("default_book_size")); self.sig.setCurrentIndex(max(self.sig.findData(s.get("default_signature")), 0))
        for cb, k in ((self.bind, "default_binding"), (self.duplex, "duplex_default"), (self.bduplex, "book_duplex"), (self.flip, "book_flip_edge"),
                      (self.dpi, "render_dpi"), (self.recov, "recovery_behavior"), (self.theme, "theme")):
            cb.setCurrentIndex(max(cb.findData(s.get(k)), 0))
        self.batch.setValue(s.get("default_batch_size")); self.confirm.setChecked(s.get("confirm_before_print")); self.auto.setChecked(s.get("auto_confirm_on_complete"))
        self.fit.setChecked(s.get("linux_fit_to_page")); self.swap.setChecked(s.get("linux_swap_flip"))
        self.repo.setText(s.get("github_repo") or ""); self.upd_chk.setChecked(s.get("check_updates"))
        self.autosave.setValue(s.get("autosave_seconds")); self.backup.setChecked(s.get("backup_enabled")); self.bhours.setValue(s.get("backup_hours")); self.bkeep.setValue(s.get("backup_keep"))

    def save(self):
        if self.auto.isChecked() and not self.ctx.settings.get("auto_confirm_on_complete") and not ask(
                self, "Auto-confirm", "With auto-confirm, a finished spooler job marks its pages Printed without you looking at the paper.\n"
                "Drivers can report success for jobs that jammed or lost pages. Enable anyway?", "Enable"):
            self.auto.setChecked(False)
        s = self.ctx.settings
        for k, v in (("default_printer", self.printer.printer), ("default_paper", self.paper.currentText()), ("default_mode", self.mode.currentData()),
                     ("default_book_size", self.bsize.currentText()), ("default_signature", self.sig.currentData()), ("default_binding", self.bind.currentData()),
                     ("duplex_default", self.duplex.currentData()), ("book_duplex", self.bduplex.currentData()), ("book_flip_edge", self.flip.currentData()),
                     ("default_batch_size", self.batch.value()), ("render_dpi", self.dpi.currentData()), ("confirm_before_print", self.confirm.isChecked()),
                     ("auto_confirm_on_complete", self.auto.isChecked()), ("autosave_seconds", self.autosave.value()), ("backup_enabled", self.backup.isChecked()),
                     ("backup_hours", self.bhours.value()), ("backup_keep", self.bkeep.value()), ("recovery_behavior", self.recov.currentData()),
                     ("theme", self.theme.currentData()), ("linux_fit_to_page", self.fit.isChecked()), ("linux_swap_flip", self.swap.isChecked()),
                     ("github_repo", self.repo.text().strip()), ("check_updates", self.upd_chk.isChecked())):
            s.set(k, v)
        self.go("apply_theme"); info(self, "Settings", "Settings saved.")

    def backup_now(self):
        p = self.ctx.db.backup("manual", self.ctx.settings.get("backup_keep"))
        info(self, "Backup", f"Backup created:\n{p}")

    def restore(self):
        f, _ = QFileDialog.getOpenFileName(self, "Choose a backup", str(self.ctx.data_dir / "backups"), "Database (*.db)")
        if f and ask(self, "Restore", "Restore this backup? The CURRENT database is saved as a safety backup first, and Motion Print will close. "
                     "Start it again afterwards.", "Restore"):
            self.ctx.db.backup("before_restore", 999)
            self.ctx.shutdown()
            from ..db import Database
            Database.restore(f, self.ctx.db.path)
            sys.exit(0)

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.ctx.data_dir)))

    def check_updates(self):
        self.save_quiet()
        self.go("check_updates")

    def save_quiet(self):
        self.ctx.settings.set("github_repo", self.repo.text().strip())
        self.ctx.settings.set("check_updates", self.upd_chk.isChecked())
