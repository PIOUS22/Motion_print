"""LinuxPrintBackend - CUPS. Uses pycups when installed, otherwise the cups-client command line tools.

Motion Print hands CUPS a finished, imposed *vector PDF* (CUPS filters/driver do the rest), so quality and speed do not
depend on Qt's printing plugins. Job state comes from IPP job attributes; whether a sheet physically left the printer is
never assumed.
"""
from __future__ import annotations
import re
import shutil
import subprocess
import time

from .base import PrintBackend, BackendError

SIDES = {"none": "one-sided", "long": "two-sided-long-edge", "short": "two-sided-short-edge"}
JOB_ATTRS = ["job-id", "job-name", "job-state", "job-state-reasons", "job-state-message", "job-originating-user-name",
             "job-impressions-completed", "job-media-sheets-completed", "job-impressions", "job-printer-uri"]
PRINTER_ATTRS = ["printer-state", "printer-state-reasons", "printer-state-message", "printer-is-accepting-jobs",
                 "device-uri", "printer-make-and-model", "printer-info"]

# printer-state-reasons that matter for a running job (IPP keyword prefixes)
PROBLEM_REASONS = ("media-empty", "media-needed", "media-jam", "media-low", "door-open", "cover-open", "offline-report",
                   "toner-empty", "marker-supply-empty", "marker-waste-full", "output-area-full", "paused", "shutdown",
                   "timed-out", "stopped-partly", "connecting-to-device", "other", "input-tray-missing", "interlock-open")
REASON_TEXT = {
    "media-empty": "Out of paper", "media-needed": "Paper needed", "media-jam": "Paper jam", "media-low": "Paper low",
    "door-open": "Door open", "cover-open": "Cover open", "offline-report": "Printer offline", "toner-empty": "Out of toner",
    "marker-supply-empty": "Out of ink/toner", "marker-waste-full": "Waste container full", "output-area-full": "Output tray full",
    "paused": "Printer paused", "shutdown": "Printer shut down", "timed-out": "Printer not responding",
    "stopped-partly": "Stopped", "connecting-to-device": "Connecting to printer", "toner-low": "Toner low",
    "marker-supply-low": "Ink/toner low", "printer-stopped": "Printer stopped", "other": "Printer reports a problem",
    "input-tray-missing": "Paper tray missing", "interlock-open": "Cover open",
}


# ---------------------------------------------------------------- pure decoding helpers (unit-tested)
def _as_list(v):
    if v is None:
        return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


HARD_REASONS = {"media-empty", "media-needed", "media-jam", "door-open", "cover-open", "toner-empty", "marker-supply-empty",
                "marker-waste-full", "output-area-full", "paused", "shutdown", "timed-out", "printer-stopped", "input-tray-missing",
                "interlock-open", "offline-report"}


def decode_printer(attrs: dict) -> tuple[str, str]:
    """-> (level ok|warn|error, text) from CUPS printer attributes. IPP severity suffixes: -error, -warning, -report."""
    state = attrs.get("printer-state", 3)
    reasons = [r for r in _as_list(attrs.get("printer-state-reasons")) if r and r != "none"]
    errs, warns = [], []
    for r in reasons:
        m = re.match(r"^(.*)-(error|warning|report)$", r)
        key, sev = (m.group(1), m.group(2)) if m else (r, "")
        if r == "offline-report":                       # CUPS' own keyword for 'printer is offline'
            key, sev = "offline-report", "error"
        text = REASON_TEXT.get(key, key.replace("-", " "))
        if sev == "error" or (not sev and key in HARD_REASONS):
            errs.append(text)
        elif sev == "warning" or (sev == "report" and key in HARD_REASONS) or key in ("media-low", "toner-low", "marker-supply-low", "connecting-to-device"):
            warns.append(text)
    if attrs.get("printer-is-accepting-jobs") is False:
        errs.append("Not accepting jobs")
    if state == 5 and not errs:
        errs.append("Printer stopped / disabled")
    msg = attrs.get("printer-state-message") or ""
    if errs:
        return "error", ", ".join(dict.fromkeys(errs)) + (f" ({msg})" if msg else "")
    if warns:
        return "warn", ", ".join(dict.fromkeys(warns))
    return "ok", {3: "Ready", 4: "Printing"}.get(state, "Ready") + (f" - {msg}" if msg else "")


def decode_job(attrs: dict, printer: str = "") -> dict:
    """CUPS job attributes -> normalised job dict."""
    st = attrs.get("job-state", 3)
    reasons = [r for r in _as_list(attrs.get("job-state-reasons")) if r and r != "none"]
    state = {3: "queued", 4: "paused", 5: "printing", 6: "error", 7: "cancelled", 8: "aborted", 9: "completed"}.get(st, "queued")
    text = attrs.get("job-state-message") or ", ".join(reasons) or state
    if state in ("queued", "printing", "error"):
        probs = []
        for r in reasons:
            key = re.sub(r"-(error|warning|report)$", "", r)
            if key in ("printer-stopped", "offline-report", "media-empty", "media-needed", "media-jam", "door-open", "cover-open",
                       "toner-empty", "marker-supply-empty", "output-area-full", "timed-out", "shutdown", "paused", "input-tray-missing"):
                probs.append(REASON_TEXT.get(key, key.replace("-", " ")))
            elif key in ("job-hold-until-specified", "job-held-on-create"):
                state = "paused"
        if probs and state != "paused":
            state, text = "error", ", ".join(dict.fromkeys(probs))
        elif st == 6 and not probs:
            state = "error"
    if state == "completed":
        text = ("Completed with errors (check the output)" if "job-completed-with-errors" in reasons else
                "Completed with warnings" if "job-completed-with-warnings" in reasons else "Job completed")
    elif state == "cancelled":
        text = "Job cancelled"
    pp = attrs.get("job-impressions-completed")
    return {"job_id": attrs.get("job-id", 0), "document": attrs.get("job-name") or "", "state": state, "status_text": text,
            "pages_printed": pp if isinstance(pp, int) and pp > 0 else 0, "total_pages": attrs.get("job-impressions") or 0,
            "user": attrs.get("job-originating-user-name") or "", "printer": printer, "reasons": reasons}


def pick_media(supported, w_mm: float, h_mm: float):
    """Choose a CUPS/IPP media keyword of the right size from the printer's media-supported list (None if unknown)."""
    want = sorted((w_mm, h_mm))
    for m in _as_list(supported):
        mt = re.search(r"_(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)(mm|in)$", str(m))
        if not mt:
            continue
        a, b = float(mt.group(1)), float(mt.group(2))
        if mt.group(3) == "in":
            a, b = a * 25.4, b * 25.4
        if abs(sorted((a, b))[0] - want[0]) < 1.0 and abs(sorted((a, b))[1] - want[1]) < 1.0:
            return str(m)
    return None


def print_options(copies, duplex, media=None, fit=True) -> dict:
    o = {"copies": str(max(1, int(copies))), "sides": SIDES.get(duplex, "one-sided"),
         "print-scaling": "fit" if fit else "none"}
    if media:
        o["media"] = media
    return o


# ---------------------------------------------------------------- pycups backend
class CupsBackend(PrintBackend):
    name = "cups"
    platform = "linux"
    supports_file_submit = True

    def __init__(self):
        import cups                              # ImportError -> factory falls back to the CLI backend
        self.cups = cups
        self._reason, self._ok, self._t = "", False, 0.0
        self._duplex_cache: dict[str, tuple[float, bool | None]] = {}
        self.probe(True)

    # --- connection / errors
    def _conn(self):
        try:
            return self.cups.Connection()
        except RuntimeError as e:
            raise BackendError("The CUPS print service is not running or cannot be reached (" + str(e) + ").\n"
                               "Start it with:  sudo systemctl enable --now cups", "unavailable")

    def _wrap(self, e: Exception) -> BackendError:
        if isinstance(e, BackendError):
            return e
        if isinstance(e, self.cups.IPPError):
            code = e.args[0] if e.args else 0
            msg = e.args[1] if len(e.args) > 1 else str(e)
            denied = tuple(getattr(self.cups, n) for n in ("IPP_FORBIDDEN", "IPP_NOT_AUTHORIZED", "IPP_AUTHENTICATION_NEEDED")
                           if hasattr(self.cups, n))
            if code in denied:
                return BackendError(f"CUPS denied the request ({msg}). Add your user to the 'lpadmin' group "
                                    "(sudo usermod -aG lpadmin $USER) and log in again.", "permission")
            if code == self.cups.IPP_SERVICE_UNAVAILABLE:
                return BackendError("The CUPS service is unavailable.", "unavailable")
            if code == self.cups.IPP_NOT_FOUND:
                return BackendError("Printer or job not found in CUPS.", "printer")
            return BackendError(f"CUPS error: {msg}", "other")
        if isinstance(e, RuntimeError):
            return BackendError("The CUPS print service is not running or cannot be reached.", "unavailable")
        return BackendError(str(e), "other")

    def probe(self, force=False):
        if not force and time.time() - self._t < 4:
            return self._ok
        self._t = time.time()
        try:
            self._conn()
            self._ok, self._reason = True, ""
        except BackendError as e:
            self._ok, self._reason = False, str(e)
        return self._ok

    @property
    def available(self):
        return self.probe()

    @property
    def unavailable_reason(self):
        self.probe()
        return self._reason

    @property
    def limitations(self):
        return ("CUPS reports job state (pending, processing, stopped, completed, cancelled, aborted) and printer problems such as "
                "out of paper, jam or offline. Impression counts are only available for some drivers. USB/network printers behave the same. "
                "CUPS cannot prove a sheet physically came out, so pages stay Unverified until you confirm.")

    # --- queries
    def _duplex(self, c, name):
        ts, v = self._duplex_cache.get(name, (0, None))
        if time.time() - ts < 120:
            return v
        v = None
        try:
            a = c.getPrinterAttributes(name, requested_attributes=["sides-supported"])
            s = _as_list(a.get("sides-supported"))
            if s:
                v = any(x.startswith("two-sided") for x in s)
        except Exception:
            pass
        if v is None:
            try:
                ppd = self.cups.PPD(c.getPPD(name))
                opt = ppd.findOption("Duplex")
                v = bool(opt and len(opt.choices) > 1)
            except Exception:
                v = None
        self._duplex_cache[name] = (time.time(), v)
        return v

    def list_printers(self):
        try:
            c = self._conn()
            printers, default = c.getPrinters(), c.getDefault()
            counts = {}
            try:
                for a in c.getJobs(which_jobs="not-completed", requested_attributes=["job-printer-uri"]).values():
                    n = str(a.get("job-printer-uri", "")).rsplit("/", 1)[-1]
                    counts[n] = counts.get(n, 0) + 1
            except Exception:
                pass
            out = []
            for name, a in sorted(printers.items()):
                level, text = decode_printer(a)
                out.append({"name": name, "port": a.get("device-uri", ""), "driver": a.get("printer-make-and-model", ""),
                            "is_default": name == default, "duplex": self._duplex(c, name), "level": level, "status": text,
                            "jobs": counts.get(name, 0)})
            return out
        except Exception as e:
            raise self._wrap(e)

    def default_printer(self):
        try:
            return self._conn().getDefault() or ""
        except Exception:
            return ""

    def printer_status(self, printer):
        try:
            c = self._conn()
            a = c.getPrinters().get(printer)
            if a is None:
                return "error", "Printer not found in CUPS"
            return decode_printer(a)
        except Exception as e:
            return "error", str(self._wrap(e))

    def list_jobs(self, printer, job_ids=None):
        try:
            c = self._conn()
            out = []
            if job_ids:
                for jid in job_ids:
                    try:
                        out.append(decode_job(c.getJobAttributes(jid, requested_attributes=JOB_ATTRS), printer))
                    except self.cups.IPPError:
                        continue                              # purged from history
                return out
            seen = set()
            for which in ("not-completed", "completed"):
                jobs = c.getJobs(which_jobs=which, my_jobs=False, limit=60 if which == "completed" else -1, requested_attributes=JOB_ATTRS)
                for jid, a in jobs.items():
                    if str(a.get("job-printer-uri", "")).rsplit("/", 1)[-1] == printer and jid not in seen:
                        seen.add(jid)
                        a = dict(a); a["job-id"] = jid
                        out.append(decode_job(a, printer))
            return out
        except Exception as e:
            raise self._wrap(e)

    # --- actions
    def control_job(self, printer, job_id, action):
        try:
            c = self._conn()
            if action == "delete":
                c.cancelJob(job_id)
            elif action == "pause":
                c.setJobHoldUntil(job_id, "indefinite")
            elif action == "resume":
                c.setJobHoldUntil(job_id, "no-hold")
            else:
                return False
            return True
        except Exception as e:
            raise self._wrap(e)

    def submit_file(self, printer, path, title, copies, duplex, w_mm, h_mm, fit=True):
        try:
            c = self._conn()
            media = None
            try:
                media = pick_media(c.getPrinterAttributes(printer, requested_attributes=["media-supported"]).get("media-supported"), w_mm, h_mm)
            except Exception:
                pass
            return int(c.printFile(printer, path, title, print_options(copies, duplex, media, fit)))
        except Exception as e:
            raise self._wrap(e)


# ---------------------------------------------------------------- command-line fallback
class CupsCliBackend(PrintBackend):
    """cups-client tools (lp, lpstat, cancel, lpoptions). Fewer details than pycups: the job name is not listed by lpstat,
    so jobs are followed by their id, and a cancelled job cannot be told from a completed one (pages stay Unverified)."""
    name = "cups-cli"
    platform = "linux"
    supports_file_submit = True

    def __init__(self):
        if not (shutil.which("lp") and shutil.which("lpstat")):
            raise ImportError("cups-client tools (lp, lpstat) are not installed")
        self._reason, self._ok, self._t = "", False, 0.0
        self.probe(True)

    def _run(self, *args, check=True, timeout=15):
        try:
            r = subprocess.run(list(args), capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            raise BackendError("cups-client tools are not installed (install 'cups-client').", "unavailable")
        except subprocess.TimeoutExpired:
            raise BackendError("CUPS did not answer in time.", "unavailable")
        if check and r.returncode != 0:
            msg = (r.stderr or r.stdout).strip()
            kind = "unavailable" if re.search(r"refused|not running|Bad file descriptor|cannot connect", msg, re.I) else \
                   "permission" if re.search(r"forbidden|not authorized|unauthorized|permission", msg, re.I) else "other"
            raise BackendError(msg or f"{args[0]} failed", kind)
        return r.stdout

    def probe(self, force=False):
        if not force and time.time() - self._t < 4:
            return self._ok
        self._t = time.time()
        try:
            out = self._run("lpstat", "-r", check=False)
            self._ok = "is running" in out and "not running" not in out
            self._reason = "" if self._ok else "The CUPS print service is not running. Start it with: sudo systemctl enable --now cups"
        except BackendError as e:
            self._ok, self._reason = False, str(e)
        return self._ok

    @property
    def available(self):
        return self.probe()

    @property
    def unavailable_reason(self):
        self.probe()
        return self._reason

    @property
    def limitations(self):
        return ("Running without pycups (python3-cups): printers and jobs are read through lpstat. Page counts and job names are not "
                "available and cancelled jobs look like completed ones, so pages always stay Unverified until you confirm. "
                "Install python3-cups for richer monitoring.")

    def list_printers(self):
        out = self._run("lpstat", "-p", "-d", "-v", check=False)
        default = (re.search(r"system default destination: (\S+)", out) or [None, ""])[1]
        uris = dict(re.findall(r"device for (\S+): (\S+)", out))
        res = []
        for line in out.splitlines():
            m = re.match(r"printer (\S+) (is idle|now printing|disabled|is not ready|unable)", line)
            if not m:
                continue
            name, st = m.group(1), m.group(2)
            level, text = ("error", "Disabled / stopped") if "disabled" in line else (("ok", "Printing") if "now printing" in st else ("ok", "Ready"))
            res.append({"name": name, "port": uris.get(name, ""), "driver": "", "is_default": name == default, "duplex": self._duplex(name),
                        "level": level, "status": text, "jobs": 0})
        return res

    def _duplex(self, name):
        try:
            out = self._run("lpoptions", "-p", name, "-l", check=False)
            if re.search(r"^(Duplex|sides)\S*/.*(Duplex|two-sided)", out, re.M | re.I):
                return True
            return False if out.strip() else None
        except BackendError:
            return None

    def default_printer(self):
        m = re.search(r"destination: (\S+)", self._run("lpstat", "-d", check=False))
        return m.group(1) if m else ""

    def printer_status(self, printer):
        for p in self.list_printers():
            if p["name"] == printer:
                return p["level"], p["status"]
        return "error", "Printer not found in CUPS"

    def list_jobs(self, printer, job_ids=None):
        out, printing = [], self._run("lpstat", "-p", printer, check=False)
        busy = re.findall(r"now printing \S+-(\d+)", printing)
        for which, state in (("not-completed", "queued"), ("completed", "completed")):
            txt = self._run("lpstat", "-W", which, "-o", printer, check=False)
            for m in re.finditer(r"^\S+-(\d+)\s+(\S+)\s+\d+", txt, re.M):
                jid = int(m.group(1))
                st = "printing" if (state == "queued" and str(jid) in busy) else state
                out.append({"job_id": jid, "document": "", "state": st, "status_text": st, "pages_printed": 0, "total_pages": 0,
                            "user": m.group(2), "printer": printer})
        return out

    def control_job(self, printer, job_id, action):
        if action == "delete":
            self._run("cancel", f"{printer}-{job_id}")
        elif action == "pause":
            self._run("lp", "-i", f"{printer}-{job_id}", "-H", "hold")
        elif action == "resume":
            self._run("lp", "-i", f"{printer}-{job_id}", "-H", "resume")
        else:
            return False
        return True

    def submit_file(self, printer, path, title, copies, duplex, w_mm, h_mm, fit=True):
        o = print_options(copies, duplex, None, fit)
        args = ["lp", "-d", printer, "-t", title, "-n", o.pop("copies")]
        for k, v in o.items():
            args += ["-o", f"{k}={v}"]
        out = self._run(*args, path, timeout=60)
        m = re.search(r"request id is \S+-(\d+)", out)
        if not m:
            raise BackendError("lp did not return a job id: " + out.strip(), "other")
        return int(m.group(1))
