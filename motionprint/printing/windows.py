"""WindowsPrintBackend - Windows Print Spooler through pywin32. Printing itself goes through Qt (GDI)."""
from __future__ import annotations
from .base import PrintBackend, BackendError

J_PAUSED, J_ERROR, J_DELETING, J_SPOOLING, J_PRINTING, J_OFFLINE, J_PAPEROUT, J_PRINTED, J_DELETED = \
    0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x40, 0x80, 0x100
J_BLOCKED, J_INTERVENTION, J_RESTART, J_COMPLETE = 0x200, 0x400, 0x800, 0x1000
J_ERRORS = J_ERROR | J_OFFLINE | J_PAPEROUT | J_BLOCKED | J_INTERVENTION

PRINTER_FLAGS = {
    0x1: "Paused", 0x2: "Error", 0x4: "Pending deletion", 0x8: "Paper jam", 0x10: "Out of paper",
    0x20: "Manual feed", 0x40: "Paper problem", 0x80: "Offline", 0x800: "Output bin full",
    0x1000: "Not available", 0x20000: "Toner low", 0x40000: "Out of toner", 0x100000: "User intervention needed",
    0x200000: "Out of memory", 0x400000: "Door open", 0x800000: "Server unknown",
}
PRINTER_BUSY = {0x200: "Busy", 0x400: "Printing", 0x4000: "Processing", 0x8000: "Initializing",
                0x10000: "Warming up", 0x2000: "Waiting", 0x1000000: "Power save"}
WARN_ONLY = 0x20000 | 0x20          # toner low, manual feed


def describe_job_flags(f: int) -> str:
    names = {J_PAUSED: "Paused", J_ERROR: "Error", J_DELETING: "Deleting", J_SPOOLING: "Spooling", J_PRINTING: "Printing",
             J_OFFLINE: "Printer offline", J_PAPEROUT: "Out of paper", J_PRINTED: "Printed", J_DELETED: "Deleted",
             J_BLOCKED: "Blocked", J_INTERVENTION: "Needs user intervention", J_RESTART: "Restarting", J_COMPLETE: "Complete"}
    return ", ".join(v for k, v in names.items() if f & k) or "Queued"


def job_state_from_flags(f: int) -> str:
    if f & (J_DELETING | J_DELETED):
        return "deleting"
    if f & J_ERRORS:
        return "error"
    if f & (J_PRINTED | J_COMPLETE):
        return "completed"
    if f & J_PRINTING:
        return "printing"
    if f & J_PAUSED:
        return "paused"
    if f & J_SPOOLING:
        return "spooling"
    return "queued"


def printer_level_from_status(st: int, attrs: int = 0):
    bad = [n for f, n in PRINTER_FLAGS.items() if st & f]
    if attrs & 0x400:
        bad.append("Set to 'use printer offline'")
    if bad:
        hard = st & ~WARN_ONLY & 0xFFFFFFFF & (0x1 | 0x2 | 0x8 | 0x10 | 0x40 | 0x80 | 0x1000 | 0x40000 | 0x100000 | 0x200000 | 0x400000 | 0x800000)
        return ("error" if hard or attrs & 0x400 else "warn"), ", ".join(bad)
    busy = [n for f, n in PRINTER_BUSY.items() if st & f]
    return "ok", ", ".join(busy) or "Ready"


class WindowsPrintBackend(PrintBackend):
    name = "windows-spooler"
    platform = "win32"
    supports_file_submit = False

    def __init__(self):
        import win32print                       # raises ImportError if pywin32 is missing
        self.wp = win32print

    @property
    def available(self):
        return True

    @property
    def can_print(self):
        return True

    @property
    def limitations(self):
        return ("Windows reports: job queued, pages printed (some drivers), finished, deleted, paused, offline, paper out and "
                "other driver errors. It cannot confirm that each sheet physically came out. Such pages stay Unverified until you confirm.")

    def list_printers(self):
        wp = self.wp
        try:
            default = wp.GetDefaultPrinter()
        except Exception:
            default = ""
        out = []
        for p in wp.EnumPrinters(wp.PRINTER_ENUM_LOCAL | wp.PRINTER_ENUM_CONNECTIONS, None, 2):
            name = p["pPrinterName"]
            try:
                duplex = wp.DeviceCapabilities(name, p["pPortName"], 7) == 1      # DC_DUPLEX
            except Exception:
                duplex = None
            level, text = self.printer_status(name, p)
            out.append({"name": name, "port": p["pPortName"], "driver": p["pDriverName"], "is_default": name == default,
                        "duplex": duplex, "level": level, "status": text, "jobs": p.get("cJobs", 0)})
        return out

    def default_printer(self):
        try:
            return self.wp.GetDefaultPrinter()
        except Exception:
            return ""

    def printer_status(self, printer, info=None):
        wp = self.wp
        try:
            if info is None:
                h = wp.OpenPrinter(printer)
                try:
                    info = wp.GetPrinter(h, 2)
                finally:
                    wp.ClosePrinter(h)
            return printer_level_from_status(info["Status"], info.get("Attributes", 0))
        except Exception as e:
            return "error", f"Printer unreachable: {e}"

    def list_jobs(self, printer, job_ids=None):
        wp = self.wp
        h = wp.OpenPrinter(printer)
        try:
            jobs = wp.EnumJobs(h, 0, -1, 2)
        finally:
            wp.ClosePrinter(h)
        return [{"job_id": j["JobId"], "document": j.get("pDocument") or "", "state": job_state_from_flags(j.get("Status", 0)),
                 "status_text": j.get("pStatus") or describe_job_flags(j.get("Status", 0)),
                 "pages_printed": j.get("PagesPrinted", 0), "total_pages": j.get("TotalPages", 0),
                 "user": j.get("pUserName", ""), "printer": printer} for j in jobs]

    def control_job(self, printer, job_id, action):
        cmd = {"pause": 1, "resume": 2, "restart": 4, "delete": 5}[action]
        h = self.wp.OpenPrinter(printer)
        try:
            self.wp.SetJob(h, job_id, 0, None, cmd)
        finally:
            self.wp.ClosePrinter(h)
        return True
