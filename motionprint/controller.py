"""Print controller: orchestrates DB, page tracker, print worker and spooler monitor.

Status rules (never mark 'printed' just because a job was submitted):
  pending -> printing (rendering/sending) -> submitted (handed to spooler)
          -> unverified (spooler says the job finished; physical output NOT confirmed)
          -> printed    (only by the user, or by the optional auto-confirm setting)
"""
from __future__ import annotations
import json
import logging
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Optional

from PySide6.QtCore import QObject, Signal

from .config import VIRTUAL_PRINTER, ACTIVE_JOB_STATES
from .db import now
from .engine import UnitSpec, JobSpec, PrintWorker
from .imposition import impose_nup
from .models import LayoutSettings
from .ranges import format_ranges

log = logging.getLogger("motionprint.controller")


class PrintError(Exception):
    pass


@dataclass
class Job:
    id: int
    doc_id: int
    token: str
    units: list
    track: bool
    printer: str
    copies: int
    virtual: bool
    force: bool = False
    status: str = "created"
    done: int = 0
    marked: int = 0
    last_pp: int = 0
    total_pp: int = 0
    started: float = field(default_factory=time.time)
    worker: Optional[PrintWorker] = None
    error: str = ""
    label: str = ""
    note: str = ""
    silent: bool = False

    def speed_ppm(self) -> float:
        el = max(time.time() - self.started, 1e-6)
        return max(self.last_pp, self.done) / el * 60.0

    def progress_units(self) -> int:
        return max(self.last_pp, self.done) if self.copies == 1 else self.done


def build_normal_units(pages, per_side: int, duplex: bool) -> list[UnitSpec]:
    return [UnitSpec(s.seq - 1, s.slots, None, s.side if duplex else None) for s in impose_nup(pages, per_side, duplex)]


class PrintController(QObject):
    jobs_changed = Signal()
    pages_changed = Signal(int)
    alert = Signal(str, str)           # level(info|warn|error), message
    confirm_needed = Signal(int)       # job id finished at job level, waiting for user confirmation
    progress = Signal(int, int, int)

    def __init__(self, ctx, monitor):
        super().__init__()
        self.ctx, self.db, self.tracker, self.plans, self.monitor = ctx, ctx.db, ctx.tracker, ctx.plans, monitor
        self.jobs: dict[int, Job] = {}
        monitor.job_update.connect(self._on_monitor)
        monitor.job_seen.connect(lambda jid, sid: self.db.execute("UPDATE print_jobs SET spooler_job_id=? WHERE id=?", (sid, jid)))

    # ------------------------------------------------------------------ submit
    def active_jobs(self) -> list[Job]:
        return [j for j in self.jobs.values() if j.status in ACTIVE_JOB_STATES]

    def submit_units(self, doc_id, units, layout: LayoutSettings, printer, copies=1, duplex="none", mode="normal",
                     track=True, force=False, batch_id=None, book_id=None, label="", spec_text="",
                     output_file=None, silent=False) -> int:
        if not units:
            raise PrintError("Nothing to print.")
        if not printer:
            raise PrintError("Select a printer first.")
        state = self.ctx.docs.check_file(doc_id)
        if state != "ok":
            raise PrintError("The PDF file is " + ("missing" if state == "missing" else "modified since it was imported") +
                             ". Fix it in the PDF Library first.")
        doc = self.ctx.docs.get(doc_id)
        virtual = printer == VIRTUAL_PRINTER
        be = self.ctx.backend
        if not virtual and not be.can_print:
            raise PrintError((be.unavailable_reason or "No print system is available.") +
                             "\n\nYou can still use the printer \u201c" + VIRTUAL_PRINTER + "\u201d to create the imposed PDF.")
        if not virtual and be.supports_file_submit and not be.available:
            raise PrintError(be.unavailable_reason)
        if be.platform.startswith("linux") and self.ctx.settings.get("linux_swap_flip"):
            duplex = {"long": "short", "short": "long"}.get(duplex, duplex)
        pages = [p for u in units for p in u.slots if p]
        attempts = 1 + (self.db.scalar("SELECT COUNT(*) FROM print_jobs WHERE batch_id=?", (batch_id,), 0) if batch_id else 0)
        t = now()
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT INTO print_jobs(token,doc_id,doc_name,batch_id,book_id,printer_name,mode,label,status,settings_json,"
                "selection_spec,copies,duplex_mode,total_pages,total_units,tracked,force_reprint,attempts,created_at,backend)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                ("pending-" + uuid.uuid4().hex, doc_id, doc["filename"], batch_id, book_id, printer, mode, label, "created",
                 layout.to_json(), spec_text or format_ranges(pages, limit=20), copies, duplex, len(set(pages)), len(units),
                 1 if track else 0, 1 if force else 0, attempts, t, "file" if virtual else be.name))
            jid = cur.lastrowid
            token = f"MotionPrint-J{jid}-{uuid.uuid4().hex[:6]}"
            c.execute("UPDATE print_jobs SET token=? WHERE id=?", (token, jid))
            c.executemany("INSERT INTO job_pages(job_id,seq,page_no) VALUES(?,?,?)", [(jid, i, p) for i, p in enumerate(pages)])
            ids = [(jid, u.sheet_id) for u in units if u.sheet_id]
            if ids:
                c.executemany("UPDATE physical_sheets SET job_id=? WHERE id=?", ids)
        out = None
        if virtual:
            out = output_file or str(self.ctx.data_dir / "exports" / f"{token}.pdf")
        job = Job(jid, doc_id, token, units, track, printer, copies, virtual, force, label=label, total_pp=len(units), silent=silent)
        spec = JobSpec(jid, token, doc["path"], units, layout, printer, copies, duplex,
                       int(self.ctx.settings.get("render_dpi") or 300), out,
                       None if virtual else be, bool(self.ctx.settings.get("linux_fit_to_page")))
        w = PrintWorker(spec)
        w.progress.connect(self._on_progress)
        w.finished_ok.connect(self._on_sent)
        w.failed.connect(self._on_failed)
        w.cancelled.connect(self._on_cancelled)
        job.worker = w
        self.jobs[jid] = job
        self._set_job(jid, "rendering", started_at=t)
        job.status = "rendering"
        self.monitor.set_interest([printer])
        w.start()
        self.jobs_changed.emit()
        return jid

    def submit_normal(self, doc_id, pages, layout: LayoutSettings, printer, copies=1, duplex="none", **kw) -> int:
        units = build_normal_units(pages, layout.pages_per_side, duplex != "none")
        mode = kw.pop("mode", "normal")
        return self.submit_units(doc_id, units, layout, printer, copies, duplex, mode, **kw)

    def book_units(self, sheet_rows, side=None, reverse=False, rotate_back=False) -> list[UnitSpec]:
        rows = [r for r in sheet_rows if side in (None, r["side"])]
        rows.sort(key=lambda r: r["seq"], reverse=reverse)
        return [UnitSpec(i, [r["left_page"], r["right_page"]], r["id"], r["side"],
                         rotate_back and r["side"] == "back") for i, r in enumerate(rows)]

    # ------------------------------------------------------------------ job control
    def pause(self, job_id):
        j = self.jobs.get(job_id)
        if not j:
            return
        if j.worker and j.worker.isRunning():
            j.worker.pause()
        else:
            self.monitor.control(job_id, "pause")
        j.status = "paused"
        self._set_job(job_id, "paused")
        self.jobs_changed.emit()

    def resume(self, job_id):
        j = self.jobs.get(job_id)
        if not j:
            return
        if j.worker and j.worker.isRunning():
            j.worker.resume()
            j.status = "rendering"
        else:
            self.monitor.control(job_id, "resume")
            j.status = "spooled"
        self._set_job(job_id, j.status)
        self.jobs_changed.emit()

    def cancel(self, job_id):
        j = self.jobs.get(job_id)
        if not j:
            return
        if j.worker and j.worker.isRunning():
            j.worker.cancel()
        else:
            self.monitor.control(job_id, "delete")
            if not self.ctx.backend.available:       # no spooler feedback: we can only record the user's decision
                self._finish(j, "cancelled", "Cancelled by user (no spooler feedback)")
                self._db_mark(job_id, "cancelled", ("printing", "submitted"), "user", "cancelled by user")

    # ------------------------------------------------------------------ marking helpers
    def _set_job(self, jid, status, **cols):
        sets = ", ".join(["status=?"] + [f"{k}=?" for k in cols])
        self.db.execute(f"UPDATE print_jobs SET {sets} WHERE id=?", (status, *cols.values(), jid))

    def _mark_units(self, job: Job, idxs, new, note="", count_attempt=False, only_from=None):
        if not job.track:
            return
        units = [job.units[i] for i in idxs if 0 <= i < len(job.units)]
        pages = sorted({p for u in units for p in u.pages})
        sheets = [u.sheet_id for u in units if u.sheet_id]
        if sheets:
            self.plans.set_sheet_status(sheets, new, job_id=job.id, source="engine", note=note,
                                        only_from=only_from, force=job.force, count_attempt=count_attempt)
        else:
            self.tracker.set_status(job.doc_id, pages, new, source="engine", job_id=job.id, note=note,
                                    only_from=only_from, force=job.force, count_attempt=count_attempt)
        self.pages_changed.emit(job.doc_id)

    def _db_mark(self, job_id, new, from_states, source="spooler", note=""):
        """Status change for every page/sheet of a job, straight from the database (works after a restart too)."""
        row = self.db.one("SELECT doc_id,tracked,force_reprint FROM print_jobs WHERE id=?", (job_id,))
        if not row or not row["tracked"]:
            return
        pages = [r[0] for r in self.db.query("SELECT DISTINCT page_no FROM job_pages WHERE job_id=?", (job_id,))]
        self.tracker.set_status(row["doc_id"], pages, new, source=source, job_id=job_id, note=note,
                                only_from=from_states, force=bool(row["force_reprint"]))
        sheets = [r[0] for r in self.db.query("SELECT id FROM physical_sheets WHERE job_id=?", (job_id,))]
        if sheets:
            self.plans.set_sheet_status(sheets, new, job_id=job_id, source=source, note=note, only_from=from_states,
                                        force=bool(row["force_reprint"]))
        self.pages_changed.emit(row["doc_id"])

    def confirm_job(self, job_id, new="printed", only_from=("unverified",)):
        """User decision after a job finished: 'printed' (confirm), 'failed', or leave unverified."""
        self._db_mark(job_id, new, only_from, source="user", note="confirmed by user" if new == "printed" else "set by user")
        self._refresh_batch(job_id)
        self._history(job_id, "confirmed by user" if new == "printed" else f"marked {new} by user")
        self.jobs_changed.emit()

    # ------------------------------------------------------------------ worker events
    def _on_progress(self, jid, done, total):
        j = self.jobs.get(jid)
        if not j:
            return
        j.done = done
        if done - j.marked >= 10 or done == total:
            self._mark_units(j, range(j.marked, done), "printing", "sending to spooler", count_attempt=True)
            j.marked = done
        self.progress.emit(jid, done, total)

    def _on_sent(self, jid, spooler_id=0):
        j = self.jobs.get(jid)
        if not j:
            return
        self._mark_units(j, range(len(j.units)), "submitted", "handed to the Windows spooler")
        t = now()
        j.status = "submitted"
        self._set_job(jid, "submitted", submitted_at=t, **({"spooler_job_id": spooler_id} if spooler_id else {}))
        if j.virtual:
            self._job_level_done(j, "PDF file written (no physical printing)", "high")
        elif self.ctx.backend.available:
            self.monitor.watch(jid, j.token, j.printer, spooler_id=spooler_id)
        else:
            j.note = "No Windows spooler feedback on this system: confirm the output manually."
            self.alert.emit("warn", j.note)
        self.jobs_changed.emit()

    def _on_failed(self, jid, msg, idx):
        j = self.jobs.get(jid)
        if not j:
            return
        j.error = msg
        upto = max(j.done, idx + 1)
        self._mark_units(j, range(0, upto), "cancelled", "job aborted: " + msg)
        if idx >= 0:
            self._mark_units(j, [idx], "failed", msg)
        else:
            self._mark_units(j, range(0, len(j.units)), "failed", msg, only_from=("pending", "printing", "cancelled"))
        self._finish(j, "failed", msg)
        self.alert.emit("error", f"Print job {jid} failed: {msg}")

    def _on_cancelled(self, jid):
        j = self.jobs.get(jid)
        if not j:
            return
        self._mark_units(j, range(0, max(j.done, j.marked)), "cancelled", "cancelled by user")
        self._finish(j, "cancelled", "Cancelled by user")

    # ------------------------------------------------------------------ spooler events
    def _on_monitor(self, jid, state, pp, total, text):
        j = self.jobs.get(jid)
        if state in ("spooled", "printing", "paused"):
            self._set_job(jid, "paused" if state == "paused" else state, pages_printed=pp)
            if j:
                j.status = "paused" if state == "paused" else state
                j.last_pp = pp
                if state == "printing" and j.copies == 1 and pp > 0 and total >= 0:
                    # driver says pp sides are done: still not physical confirmation -> unverified
                    self._mark_units(j, range(0, min(pp, len(j.units))), "unverified", "spooler: page printed (unconfirmed)",
                                     only_from=("submitted", "printing"))
                    self._mark_units(j, [pp] if pp < len(j.units) else [], "printing", "being printed by the spooler",
                                     only_from=("submitted",))
        elif state == "error":
            self._set_job(jid, "printing", error=text)
            if j:
                j.error = text
            self.alert.emit("warn", f"Job {jid}: {text}. Fix the printer; the job continues when it is ready.")
        elif state == "completed":
            self._job_level_done(j, text, "medium" if pp else "low", jid=jid)
        elif state == "deleted":
            self._db_mark(jid, "unverified", ("printing",), note="job removed from queue")
            if j and j.copies == 1 and j.last_pp:
                self._mark_units(j, range(0, min(j.last_pp, len(j.units))), "unverified", "spooler: printed before removal",
                                 only_from=("submitted", "printing"))
            self._db_mark(jid, "cancelled", ("submitted", "printing"), note="job deleted from the print queue")
            self._finish(j, "cancelled", text, jid=jid)
        elif state == "aborted":
            if j and j.copies == 1 and j.last_pp:
                self._mark_units(j, range(0, min(j.last_pp, len(j.units))), "unverified", "print system: printed before abort",
                                 only_from=("submitted", "printing"))
            self._db_mark(jid, "failed", ("submitted", "printing"), note="print system aborted the job: " + text)
            self._finish(j, "failed", text, jid=jid)
            self.alert.emit("error", f"Job {jid} was aborted by the print system: {text}")
        elif state == "not_found":
            self._job_level_done(j, "Job not observed in the spooler (it may have finished very quickly)", "low", jid=jid)
        self.jobs_changed.emit()

    def _job_level_done(self, j: Optional[Job], text, confidence, jid=None):
        jid = jid or j.id
        self._db_mark(jid, "unverified", ("printing", "submitted"), note="job completed at job level: " + text)
        auto = bool(self.ctx.settings.get("auto_confirm_on_complete")) and confidence != "low" and \
            not (j and j.virtual)
        if auto:
            self._db_mark(jid, "printed", ("unverified",), note="auto-confirmed: spooler reported completion")
        self._set_job(jid, "completed", confidence=confidence, error="")
        if j:
            j.status = "completed"
        self._finish(j, "completed", text, jid=jid, confidence=confidence)
        if not auto and not (j and j.silent):
            self.confirm_needed.emit(jid)

    def _finish(self, j: Optional[Job], status, text, jid=None, confidence=None):
        jid = jid or j.id
        self._set_job(jid, status, finished_at=now(), error=(text if status != "completed" else ""),
                      **({"confidence": confidence} if confidence else {}))
        if j:
            j.status = status
        self.monitor.unwatch(jid)
        self._refresh_batch(jid)
        self._history(jid, text)
        self.jobs_changed.emit()

    def _refresh_batch(self, jid):
        b = self.db.scalar("SELECT batch_id FROM print_jobs WHERE id=?", (jid,))
        if b:
            self.ctx.batches.refresh_status(b)

    def _history(self, jid, outcome):
        j = self.db.one("SELECT * FROM print_jobs WHERE id=?", (jid,))
        if not j:
            return
        counts = {r[0]: r[1] for r in self.db.query(
            "SELECT ps.status, COUNT(*) FROM job_pages jp JOIN page_status ps ON ps.doc_id=? AND ps.page_no=jp.page_no "
            "WHERE jp.job_id=? GROUP BY ps.status", (j["doc_id"], jid))}
        pages = [r[0] for r in self.db.query("SELECT DISTINCT page_no FROM job_pages WHERE job_id=?", (jid,))]
        batch = self.db.one("SELECT label FROM print_batches WHERE id=?", (j["batch_id"],)) if j["batch_id"] else None
        sigs = ""
        if j["book_id"]:
            sigs = format_ranges([r[0] for r in self.db.query(
                "SELECT DISTINCT bs.sig_no FROM physical_sheets ps JOIN book_signatures bs ON bs.id=ps.signature_id "
                "WHERE ps.job_id=?", (jid,))])
        with self.db.tx() as c:
            c.execute("DELETE FROM print_history WHERE job_id=?", (jid,))
            c.execute("INSERT INTO print_history(job_id,doc_id,filename,printer_name,print_date,started_at,finished_at,ranges,"
                      "batch_info,signature_info,settings_json,attempts,outcome,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (jid, j["doc_id"], j["doc_name"], j["printer_name"], (j["created_at"] or "")[:10], j["started_at"],
                       j["finished_at"], format_ranges(pages, limit=30), batch["label"] if batch else "", sigs,
                       j["settings_json"], j["attempts"], outcome, json.dumps(counts)))

    # ------------------------------------------------------------------ recovery re-attach
    def reattach(self, interrupted_job_ids):
        """After a crash: jobs still known to the print system are watched again. Nothing is ever assumed printed."""
        n = 0
        be = self.ctx.backend
        if not be.available:
            return 0
        for jid in interrupted_job_ids:
            row = self.db.one("SELECT * FROM print_jobs WHERE id=?", (jid,))
            if not row or not row["printer_name"] or row["backend"] == "file":
                continue
            sid = row["spooler_job_id"] or None
            try:
                found = be.list_jobs(row["printer_name"], [sid] if sid else None)
            except Exception:
                continue
            j = next((x for x in found if (sid and x["job_id"] == sid) or row["token"] in x["document"]), None)
            if j is None:
                continue
            if j["state"] in ("completed",):
                self.db.execute("UPDATE print_jobs SET status='completed', confidence='medium', error='' WHERE id=?", (jid,))
                self._history(jid, "Finished in the print system while Motion Print was closed")
                continue
            if j["state"] in ("cancelled", "aborted"):
                continue                                   # pages stay Unverified (safe)
            self.db.execute("UPDATE print_jobs SET status='spooled', finished_at=NULL, error='' WHERE id=?", (jid,))
            self._db_mark(jid, "submitted", ("unverified",), source="recovery", note="job still present in the print queue")
            self.jobs[jid] = Job(jid, row["doc_id"], row["token"], [], bool(row["tracked"]), row["printer_name"], row["copies"], False,
                                 bool(row["force_reprint"]), status="spooled")
            self.monitor.watch(jid, row["token"], row["printer_name"], spooler_id=j["job_id"])
            n += 1
        return n
