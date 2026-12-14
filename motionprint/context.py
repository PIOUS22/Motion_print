from __future__ import annotations
from pathlib import Path

from . import config
from .batches import BatchManager
from .bookplan import BookPlanManager
from .db import Database
from .pdfmgr import PDFManager
from .recovery import RecoveryManager
from .reports import ReportGenerator
from .settings import Settings
from .printing import make_backend
from .tracker import PageTracker


class AppContext:
    """Wires the independent modules together. Qt objects (monitor/controller) are added by init_qt()."""

    def __init__(self, data_dir=None, backend=None):
        self.data_dir = Path(data_dir) if data_dir else config.data_dir()
        (self.data_dir / "exports").mkdir(parents=True, exist_ok=True)
        (self.data_dir / "backups").mkdir(parents=True, exist_ok=True)
        self.db = Database(self.data_dir / "motionprint.db")
        self.settings = Settings(self.db)
        self.tracker = PageTracker(self.db)
        self.docs = PDFManager(self.db, self.tracker)
        self.plans = BookPlanManager(self.db, self.tracker)
        self.batches = BatchManager(self.db, self.tracker, self.plans)
        self.reports = ReportGenerator(self.db)
        self.recovery = RecoveryManager(self.db, self.tracker)
        self.backend = backend if backend is not None else make_backend()
        self.monitor = None
        self.controller = None

    def init_qt(self):
        from .monitor import PrinterMonitor
        from .controller import PrintController
        self.monitor = PrinterMonitor(self.backend)
        self.controller = PrintController(self, self.monitor)
        self.monitor.start()

    def shutdown(self):
        if self.monitor:
            self.monitor.stop()
            self.monitor.wait(3000)
        self.recovery.end_session()
