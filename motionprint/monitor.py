"""Printer Monitor: watches our jobs in the Windows spooler and reports what the spooler really says."""
from __future__ import annotations
import threading
import time
from dataclasses import dataclass

from PySide6.QtCore import QThread, Signal



@dataclass
class Watch:
    job_id: int
    token: str
    printer: str
    deadline: float
    seen: bool = False
    deleting: bool = False
    last_state: str = ""
    last_pp: int = -1
    spooler_id: int | None = None
    last_raw: str = ""


class PrinterMonitor(QThread):
    # db_job_id, state(spooled|printing|paused|error|completed|deleted|aborted|not_found), pages_printed, total_pages, text
    job_seen = Signal(int, int)                 # db_job_id, spooler job id (stored so a restart can find the job again)
    job_update = Signal(int, str, int, int, str)
    printer_status = Signal(str, str, str)      # printer, level(ok|error|unknown), text

    def __init__(self, backend, interval: float = 1.5, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.interval = interval
        self._lock = threading.Lock()
        self._watches: dict[int, Watch] = {}
        self._interest: set[str] = set()
        self._last_pstatus: dict[str, tuple] = {}
        self._stop = threading.Event()

    # --- API (GUI thread) ---
    def watch(self, job_id: int, token: str, printer: str, grace: float = 90.0, spooler_id: int | None = None):
        with self._lock:
            self._watches[job_id] = Watch(job_id, token, printer, time.time() + grace, spooler_id=spooler_id or None)

    def unwatch(self, job_id: int):
        with self._lock:
            self._watches.pop(job_id, None)

    def set_interest(self, printers):
        with self._lock:
            self._interest = {p for p in printers if p}

    def control(self, job_id: int, action: str) -> bool:
        with self._lock:
            w = self._watches.get(job_id)
        if not w or w.spooler_id is None:
            return False
        try:
            return self.backend.control_job(w.printer, w.spooler_id, action)
        except Exception as e:
            self.printer_status.emit(w.printer, "error", f"Could not {action} job: {e}")
            return False

    def scan_tokens(self) -> list[dict]:
        """Find Motion Print jobs that are still in any queue (used after a crash/restart)."""
        found = []
        try:
            for p in self.backend.list_printers():
                for j in self.backend.list_jobs(p["name"]):
                    if "MotionPrint-J" in j["document"] and j["state"] not in ("completed", "cancelled", "aborted"):
                        found.append(j)
        except Exception:
            pass
        return found

    def stop(self):
        self._stop.set()

    # --- thread ---
    def run(self):
        while not self._stop.is_set():
            try:
                self._tick()
            except Exception as e:      # never kill the monitor
                self.printer_status.emit("", "error", f"Monitor error: {e}")
            self._stop.wait(self.interval)

    def _tick(self):
        with self._lock:
            watches = list(self._watches.values())
            interest = set(self._interest)
        by_printer: dict[str, list[Watch]] = {}
        for w in watches:
            by_printer.setdefault(w.printer, []).append(w)
        for printer, ws in by_printer.items():
            try:
                ids = [w.spooler_id for w in ws if w.spooler_id]
                jobs = self.backend.list_jobs(printer, ids if len(ids) == len(ws) else None)
            except Exception as e:
                self._pstatus(printer, "error", f"Cannot read print queue: {e}")
                continue
            for w in ws:
                self._eval(w, jobs)
        if self.backend.available:
            for p in interest | set(by_printer):
                self._pstatus(p, *self.backend.printer_status(p))

    def _pstatus(self, printer, level, text):
        if self._last_pstatus.get(printer) != (level, text):
            self._last_pstatus[printer] = (level, text)
            self.printer_status.emit(printer, level, text)

    def _emit(self, w: Watch, state, pp, total, text=""):
        if (state, pp) != (w.last_state, w.last_pp) or state == "error":
            if state == "error" and w.last_state == "error" and pp == w.last_pp:
                return
            w.last_state, w.last_pp = state, pp
            self.job_update.emit(w.job_id, state, pp, total, text)

    def _eval(self, w: Watch, jobs):
        j = next((x for x in jobs if (w.spooler_id and x["job_id"] == w.spooler_id) or w.token in x["document"]), None)
        if j is not None:
            if w.spooler_id != j["job_id"]:
                self.job_seen.emit(w.job_id, j["job_id"])
            w.seen, w.spooler_id, st = True, j["job_id"], j["state"]
            w.last_raw = st
            pp, total, text = j["pages_printed"], j["total_pages"], j.get("status_text", "")
            if st == "deleting":
                w.deleting = True
            elif st == "error":
                self._emit(w, "error", pp, total, text)
            elif st == "completed":
                self._emit(w, "completed", pp, total, text if text and text != "completed" else "Spooler reports the job as finished")
                self.unwatch(w.job_id)
            elif st == "cancelled":
                self.job_update.emit(w.job_id, "deleted", pp, total, "Job was cancelled")
                self.unwatch(w.job_id)
            elif st == "aborted":
                self.job_update.emit(w.job_id, "aborted", pp, total, text or "The print system aborted the job")
                self.unwatch(w.job_id)
            elif st == "printing":
                self._emit(w, "printing", pp, total)
            elif st == "paused":
                self._emit(w, "paused", pp, total, "Job paused in the queue")
            else:
                self._emit(w, "spooled", pp, total)
        elif w.seen:
            self.unwatch(w.job_id)
            if w.deleting or w.last_raw == "error":
                self.job_update.emit(w.job_id, "deleted", max(w.last_pp, 0), 0, "Job was removed from the queue")
            else:
                self.job_update.emit(w.job_id, "completed", max(w.last_pp, 0), 0, "Job left the print queue normally")
        elif time.time() > w.deadline:
            self.unwatch(w.job_id)
            self.job_update.emit(w.job_id, "not_found", 0, 0, "Job was never observed in the queue")
