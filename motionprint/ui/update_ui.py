from __future__ import annotations
import datetime as dt
import os
import sys

from PySide6.QtCore import QObject, QThread, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton, QVBoxLayout)

from .. import updater
from ..config import APP_VERSION, data_dir


class _Check(QThread):
    result = Signal(object, str)          # UpdateInfo | None, error text

    def __init__(self, repo):
        super().__init__()
        self.repo = repo

    def run(self):
        try:
            self.result.emit(updater.check_for_updates(self.repo), "")
        except updater.UpdateError as e:
            self.result.emit(None, str(e))
        except Exception as e:
            self.result.emit(None, f"{type(e).__name__}: {e}")


class _Download(QThread):
    progress = Signal(int, int)
    done = Signal(str, str)               # path, error

    def __init__(self, info):
        super().__init__()
        self.info, self._stop = info, False

    def cancel(self):
        self._stop = True

    def run(self):
        try:
            dest = str(data_dir() / "updates")
            self.done.emit(updater.download_asset(self.info, dest, lambda d, t: self.progress.emit(d, t), lambda: self._stop), "")
        except Exception as e:
            self.done.emit("", str(e))


class UpdateManager(QObject):
    """Checks GitHub Releases at start-up and every few hours; tells the UI when a newer version exists."""
    available = Signal(object)            # UpdateInfo
    message = Signal(str)

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx, self.info, self._th, self._manual = ctx, None, None, False
        self.timer = QTimer(self); self.timer.timeout.connect(lambda: self.check(False)); self.timer.start(6 * 3600 * 1000)

    def repo(self):
        return updater.repo_from_settings(self.ctx.settings)

    def check(self, manual=False):
        if self._th and self._th.isRunning():
            return
        if not manual and not self.ctx.settings.get("check_updates"):
            return
        repo = self.repo()
        if not repo:
            if manual:
                self.message.emit("Updates: set the GitHub repository (owner/name) in Settings first.")
            return
        self._manual = manual
        self._th = _Check(repo)
        self._th.result.connect(self._got)
        self._th.start()

    def _got(self, info, err):
        self.ctx.settings.set("last_update_check", dt.datetime.now().isoformat(timespec="seconds"))
        if err:
            self.message.emit(f"Update check failed: {err}" if self._manual else "")
            return
        if info is None:
            self.message.emit(f"Motion Print {APP_VERSION} is up to date." if self._manual else "")
            return
        if not self._manual and info.version == self.ctx.settings.get("skipped_version"):
            return
        self.info = info
        self.available.emit(info)


class UpdateDialog(QDialog):
    def __init__(self, ctx, info: updater.UpdateInfo, busy_check, parent=None):
        super().__init__(parent)
        self.ctx, self.info, self.busy_check = ctx, info, busy_check
        self.setWindowTitle("Update available"); self.setMinimumSize(560, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"<h3>Motion Print {info.version} is available</h3>You have {APP_VERSION}. Your data and settings are kept; "
                             "a database backup is made automatically."))
        notes = QPlainTextEdit(info.notes.strip() or "(no release notes)"); notes.setReadOnly(True)
        lay.addWidget(notes, 1)
        pkg = (f"Package for this installation ({info.kind}): <b>{info.asset_name}</b> ({info.asset_size / 1048576:.0f} MB), "
               + ("checksum will be verified." if info.sha256 else "<span style='color:#e04646'>no checksum published</span>.")) if info.asset_url else \
              f"No ready-made package for this installation type ({info.kind}). Use the release page."
        l = QLabel(pkg); l.setWordWrap(True); lay.addWidget(l)
        row = QHBoxLayout()
        self.b_dl = QPushButton("Download and verify"); self.b_dl.setObjectName("primary"); self.b_dl.setEnabled(bool(info.asset_url)); self.b_dl.clicked.connect(self.download)
        b_pg = QPushButton("Release page"); b_pg.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(info.page)))
        b_later = QPushButton("Remind me later"); b_later.clicked.connect(self.reject)
        b_skip = QPushButton("Skip this version"); b_skip.clicked.connect(self.skip)
        for w in (self.b_dl, b_pg, b_later, b_skip):
            row.addWidget(w)
        lay.addLayout(row)

    def skip(self):
        self.ctx.settings.set("skipped_version", self.info.version)
        self.reject()

    def download(self):
        th = _Download(self.info)
        pd = QProgressDialog("Downloading update\u2026", "Cancel", 0, 100, self)
        pd.setWindowModality(Qt.WindowModality.WindowModal); pd.setMinimumDuration(0)
        th.progress.connect(lambda d, t: pd.setValue(int(d * 100 / t) if t else 0))
        pd.canceled.connect(th.cancel)
        res = {}
        th.done.connect(lambda p, e: (res.update(path=p, err=e), pd.close()))
        th.start()
        while th.isRunning():
            QApplication_process()
        th.wait()
        if res.get("err"):
            QMessageBox.warning(self, "Update", res["err"]); return
        path = res["path"]
        hint = updater.install_hint(self.info.kind, path)
        box = QMessageBox(QMessageBox.Icon.Information, "Update downloaded",
                          f"Saved and verified:\n{path}\n\n{hint}", parent=self)
        open_b = box.addButton("Open folder", QMessageBox.ButtonRole.ActionRole)
        run_b = box.addButton("Run installer and close Motion Print", QMessageBox.ButtonRole.AcceptRole) if self.info.kind == "windows-setup" else None
        box.addButton("Close", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is open_b:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))
        elif run_b is not None and box.clickedButton() is run_b:
            if self.busy_check():
                QMessageBox.warning(self, "Update", "Print jobs are still active. Finish or cancel them first."); return
            os.startfile(path)                     # Windows only; the installer closes/upgrades the app
            self.accept(); self.parent().close()


def QApplication_process():
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    QThread.msleep(20)
