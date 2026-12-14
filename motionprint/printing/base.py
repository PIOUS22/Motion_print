"""Platform-independent printing interface.

Everything above this layer (controller, monitor, UI) only talks to PrintBackend. Job states are normalised:
  queued | spooling | printing | paused | error | completed | deleting | cancelled | aborted
These describe the SPOOLER/JOB, never individual physical pages. 'completed' means "the spooler finished the job".
"""
from __future__ import annotations

JOB_STATES = ("queued", "spooling", "printing", "paused", "error", "completed", "deleting", "cancelled", "aborted")
TERMINAL_STATES = ("completed", "cancelled", "aborted")


class BackendError(Exception):
    """kind: unavailable (service not running / not installed) | permission | printer | other"""

    def __init__(self, message, kind="other"):
        super().__init__(message)
        self.kind = kind


class PrintBackend:
    name = "base"
    platform = ""
    supports_file_submit = False      # True: the engine hands a finished imposed PDF to the backend (CUPS)
                                      # False: the engine prints through Qt/QPrinter (Windows GDI spooler)

    # -------- availability
    def probe(self) -> bool:
        return self.available

    @property
    def available(self) -> bool:
        """True when the spooler can be queried (printers listed, jobs monitored)."""
        return False

    @property
    def unavailable_reason(self) -> str:
        return ""

    @property
    def can_print(self) -> bool:
        """True when real printing is possible at all (monitoring may still be limited)."""
        return self.available

    @property
    def limitations(self) -> str:
        return ("Drivers differ in what they report. A finished job means the spooler is done, not that every sheet was "
                "physically checked. Motion Print keeps such pages Unverified until you confirm them.")

    # -------- queries
    def list_printers(self) -> list[dict]:
        """[{name, port, driver, is_default, duplex(bool|None), level(ok|warn|error|unknown), status, jobs}]"""
        return []

    def default_printer(self) -> str:
        for p in self.list_printers():
            if p.get("is_default"):
                return p["name"]
        return ""

    def printer_status(self, printer: str) -> tuple[str, str]:
        return "unknown", self.unavailable_reason or "No spooler feedback"

    def list_jobs(self, printer: str, job_ids=None) -> list[dict]:
        """[{job_id, document, state, status_text, pages_printed, total_pages, user, printer}]
        job_ids is an optimisation hint (look up only these ids, including finished ones)."""
        return []

    # -------- actions
    def control_job(self, printer: str, job_id: int, action: str) -> bool:   # pause | resume | delete
        return False

    def submit_file(self, printer, path, title, copies, duplex, w_mm, h_mm, fit=True) -> int:
        raise BackendError("This backend prints through Qt, not through file submission", "other")
