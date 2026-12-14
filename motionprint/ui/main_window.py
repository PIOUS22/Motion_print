from __future__ import annotations
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QApplication, QFrame, QLabel, QListWidget, QMainWindow, QStackedWidget, QVBoxLayout, QHBoxLayout, QWidget, QPushButton)

from ..config import APP_NAME, APP_VERSION, TAGLINE, resource_path
from .batch_view import BatchView
from .book import BookPrintView
from .dashboard import DashboardView
from .dialogs import ConfirmJobDialog, RecoveryDialog
from .history import HistoryView
from .library import LibraryView
from .normal import NormalPrintView
from .printers import PrinterView
from .reports_view import ReportsView
from .settings_view import SettingsView
from .theme import stylesheet
from .update_ui import UpdateManager, UpdateDialog
from .tracker_view import TrackerView
from .widgets import warn, info

NAV = [("dashboard", "Dashboard"), ("library", "PDF Library"), ("normal", "Normal Printing"), ("book", "Book Printing"), ("tracker", "Page Tracker"),
       ("batches", "Batch Manager"), ("printers", "Printer Manager"), ("history", "Print History"), ("reports", "Reports"), ("settings", "Settings")]


class MainWindow(QMainWindow):
    def __init__(self, ctx, recovery_report=None):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION} \u2013 {TAGLINE}")
        self.setWindowIcon(QIcon(str(resource_path("assets/icon.ico"))))
        self.resize(1360, 860)
        root = QWidget(); self.setCentralWidget(root)
        h = QHBoxLayout(root); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(0)
        side = QFrame(); side.setObjectName("sidebar"); side.setFixedWidth(230)
        sl = QVBoxLayout(side); sl.setContentsMargins(0, 10, 0, 10)
        logo = QLabel(); logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet("background:#ffffff; border-radius:10px; margin:6px 10px; padding:4px;")
        logo.setPixmap(QPixmap(str(resource_path("assets/logo_small.png"))).scaledToWidth(196, Qt.TransformationMode.SmoothTransformation))
        sl.addWidget(logo)
        self.nav = QListWidget(); self.nav.setObjectName("nav")
        for _, t in NAV:
            self.nav.addItem(t)
        sl.addWidget(self.nav, 1)
        self.theme_btn = QPushButton("Light / dark theme"); self.theme_btn.clicked.connect(self.toggle_theme)
        self.update_btn = QPushButton(""); self.update_btn.setVisible(False)
        self.update_btn.setStyleSheet("background:#f2994a; color:#1b1b1b; font-weight:700; border:none; margin:4px 10px;")
        self.update_btn.clicked.connect(self.show_update)
        sl.addWidget(self.update_btn)
        sl.addWidget(self.theme_btn)
        h.addWidget(side)
        self.stack = QStackedWidget(); h.addWidget(self.stack, 1)

        self.views = {
            "dashboard": DashboardView(ctx), "library": LibraryView(ctx), "normal": NormalPrintView(ctx), "book": BookPrintView(ctx),
            "tracker": TrackerView(ctx), "batches": BatchView(ctx), "printers": PrinterView(ctx), "history": HistoryView(ctx),
            "reports": ReportsView(ctx), "settings": SettingsView(ctx)}
        for k, _ in NAV:
            v = self.views[k]; v.go = self.go; self.stack.addWidget(v)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.currentRowChanged.connect(lambda _: self.refresh_current())
        self.nav.setCurrentRow(0)

        self.sb = self.statusBar()
        self.printer_lbl, self.pending_lbl = QLabel("Printer: -"), QLabel("")
        self.sb.addWidget(self.printer_lbl, 1); self.sb.addPermanentWidget(self.pending_lbl)
        c = ctx.controller
        c.jobs_changed.connect(self.refresh_current); c.pages_changed.connect(lambda _: None)
        c.alert.connect(self.on_alert); c.confirm_needed.connect(self.queue_confirm)
        ctx.monitor.printer_status.connect(self.on_printer_status)
        self._confirm_q: list[int] = []
        self._dialog_open = False

        self.timer = QTimer(self); self.timer.timeout.connect(self.tick); self.timer.start(1000)
        self._hb = self._bk = 0
        self.apply_theme()
        if ctx.settings.get("recovery_behavior") == "ask" and recovery_report:
            QTimer.singleShot(400, lambda: self.show_recovery(recovery_report))
        elif recovery_report:
            ctx.controller.reattach(recovery_report.job_ids)
        QTimer.singleShot(1500, self.startup_checks)
        self.updates = UpdateManager(ctx, self)
        self.updates.available.connect(self.on_update_available)
        self.updates.message.connect(lambda m: m and (self.sb.showMessage(m, 15000), self._manual_msg(m)))
        QTimer.singleShot(2500, self.update_checks)

    # ---------------- navigation
    def go(self, name, **kw):
        if name == "reload_docs":
            for k in ("normal", "book", "tracker", "batches"):
                self.views[k].doc.reload() if hasattr(self.views[k], "doc") else None
            self.views["dashboard"].doc.reload(); return None
        if name == "normal_settings":
            return self.views["normal"].settings()
        if name == "check_updates":
            self.updates.check(True); return None
        if name == "apply_theme":
            self.apply_theme(); return None
        if name == "book_print":
            return self.views["book"].print_signature_list(kw["book_id"], kw["sigs"], kw.get("retry", False), kw.get("batch_id"))
        if name == "normal":
            self.views["normal"].prefill(kw.get("doc_id"), kw.get("spec"))
        if name == "tracker" and kw.get("doc_id"):
            self.views["tracker"].doc.select(kw["doc_id"])
            self.views["tracker"].checks["unverified"].setChecked(True)
        idx = [k for k, _ in NAV].index(name)
        self.nav.setCurrentRow(idx)
        return None

    def refresh_current(self):
        v = self.stack.currentWidget()
        if v is not None:
            v.refresh()

    def tick(self):
        self.refresh_current()
        c = self.ctx.tracker.counts()
        self.pending_lbl.setText(f"Unverified: {c['unverified']:,}   Failed: {c['failed']:,}   Active jobs: {len(self.ctx.controller.active_jobs())}")
        self._hb += 1; self._bk += 1
        if self._hb >= int(self.ctx.settings.get("autosave_seconds")):
            self._hb = 0; self.ctx.recovery.heartbeat()
        if self.ctx.settings.get("backup_enabled") and self._bk >= int(self.ctx.settings.get("backup_hours")) * 3600:
            self._bk = 0; self.ctx.db.backup("auto", self.ctx.settings.get("backup_keep"))

    def update_checks(self):
        from ..updater import note_startup_version
        old = note_startup_version(self.ctx)
        if old:
            self.sb.showMessage(f"Motion Print was updated from {old}. Your data and settings were kept (backup created).", 15000)
        self.updates.check(False)

    def _manual_msg(self, m):
        if self.updates._manual:
            info(self, "Updates", m)

    def on_update_available(self, inf):
        self.update_btn.setText(f"\u2b06 Update {inf.version} available")
        self.update_btn.setVisible(True)
        self.sb.showMessage(f"Motion Print {inf.version} is available.", 20000)
        if self.updates._manual or inf.version != self.ctx.settings.get("skipped_version"):
            QTimer.singleShot(300, self.show_update)

    def show_update(self):
        inf = self.updates.info
        if inf and not getattr(self, "_upd_open", False):
            self._upd_open = True
            try:
                UpdateDialog(self.ctx, inf, lambda: bool(self.ctx.controller.active_jobs()), self).exec()
            finally:
                self._upd_open = False
            if inf.version == self.ctx.settings.get("skipped_version"):
                self.update_btn.setVisible(False)

    def startup_checks(self):
        if not self.ctx.db.integrity_ok():
            warn(self, "Database check", "The database failed its integrity check. Use Settings \u2192 Restore from backup.")
        elif self.ctx.settings.get("backup_enabled"):
            self.ctx.db.backup("startup", self.ctx.settings.get("backup_keep"))
        if not self.ctx.backend.can_print or (self.ctx.backend.supports_file_submit and not self.ctx.backend.available):
            self.sb.showMessage(self.ctx.backend.unavailable_reason.replace(chr(10), ' '), 30000)
        bad = [d for d, s in self.ctx.docs.check_all().items() if s != "ok"]
        if bad:
            self.sb.showMessage(f"{len(bad)} PDF(s) are missing or modified \u2013 see PDF Library.", 15000)

    # ---------------- events
    def on_alert(self, level, msg):
        self.sb.showMessage(msg, 20000)
        if level in ("warn", "error"):
            QTimer.singleShot(0, lambda: warn(self, "Motion Print", msg))

    def on_printer_status(self, printer, level, text):
        colors = {"ok": "#2e9e5b", "warn": "#f2994a", "error": "#e04646", "unknown": "#9aa3ad"}
        self.printer_lbl.setText(f"<span style='color:{colors.get(level, '#999')}'>\u25cf</span> {printer}: {text}")

    def queue_confirm(self, jid):
        self._confirm_q.append(jid)
        QTimer.singleShot(200, self._next_confirm)

    def _next_confirm(self):
        if self._dialog_open or not self._confirm_q:
            return
        self._dialog_open = True
        try:
            ConfirmJobDialog(self.ctx, self._confirm_q.pop(0), self).exec()
        finally:
            self._dialog_open = False
        self.refresh_current()
        if self._confirm_q:
            QTimer.singleShot(100, self._next_confirm)

    def show_recovery(self, rep):
        dlg = RecoveryDialog(self.ctx, rep, self)
        dlg.exec()
        n = self.ctx.controller.reattach(rep.job_ids)
        if n:
            info(self, "Recovery", f"{n} job(s) are still in the Windows print queue and are being watched again.")
        if dlg.choice == "review" and rep.docs:
            self.go("tracker", doc_id=rep.docs[0].doc_id)
        elif dlg.choice == "resume" and rep.docs:
            d = rep.docs[0]
            self.go("normal", doc_id=d.doc_id, spec=d.pending_spec)

    def toggle_theme(self):
        s = self.ctx.settings
        s.set("theme", "dark" if s.get("theme") == "light" else "light")
        self.apply_theme()

    def apply_theme(self):
        QApplication.instance().setStyleSheet(stylesheet(self.ctx.settings.get("theme")))

    def closeEvent(self, e):
        act = self.ctx.controller.active_jobs()
        if act:
            from .widgets import ask
            if not ask(self, "Print jobs active", f"{len(act)} print job(s) are still being sent. If you quit now, pages that were being sent become "
                       "Unverified. Quit anyway?", "Quit"):
                e.ignore(); return
            for j in act:
                if j.worker and j.worker.isRunning():
                    j.worker.cancel(); j.worker.wait(3000)
        self.ctx.shutdown()
        e.accept()
