"""Recovery Manager: detects an interrupted session, preserves confirmed pages, flags uncertain ones."""
from __future__ import annotations
import os
from dataclasses import dataclass, field

from .config import ACTIVE_JOB_STATES, APP_VERSION
from .db import now


@dataclass
class DocRecovery:
    doc_id: int
    filename: str
    printed: str
    unverified: str
    pending: str
    failed: str
    cancelled: str
    n_unverified: int
    n_pending: int
    pending_spec: str = ""


@dataclass
class RecoveryReport:
    last_seen: str
    job_ids: list = field(default_factory=list)
    docs: list = field(default_factory=list)


class RecoveryManager:
    def __init__(self, db, tracker):
        self.db, self.tracker = db, tracker
        self.session_id = None

    def start_session(self):
        last = self.db.one("SELECT * FROM recovery_sessions ORDER BY id DESC LIMIT 1")
        report = None
        if last is not None and not last["clean_exit"]:
            report = self._recover(last)
        cur = self.db.execute("INSERT INTO recovery_sessions(started_at,last_seen,clean_exit,pid,app_version) VALUES(?,?,0,?,?)",
                              (now(), now(), os.getpid(), APP_VERSION))
        self.session_id = cur.lastrowid
        return report

    def heartbeat(self):
        if self.session_id:
            self.db.execute("UPDATE recovery_sessions SET last_seen=? WHERE id=?", (now(), self.session_id))

    def end_session(self):
        if self.session_id:
            self.db.execute("UPDATE recovery_sessions SET clean_exit=1, ended_at=?, last_seen=? WHERE id=?",
                            (now(), now(), self.session_id))

    def _recover(self, last):
        q = ",".join("?" * len(ACTIVE_JOB_STATES))
        jobs = self.db.query(f"SELECT * FROM print_jobs WHERE status IN ({q})", ACTIVE_JOB_STATES)
        docs = {j["doc_id"] for j in jobs if j["doc_id"]}
        docs |= {r[0] for r in self.db.query("SELECT DISTINCT doc_id FROM page_status WHERE status IN ('printing','submitted')")}
        if not jobs and not docs:
            return None
        t = now()
        with self.db.tx() as c:
            for j in jobs:
                c.execute("UPDATE print_jobs SET status='interrupted', error=?, finished_at=? WHERE id=?",
                          ("Application stopped while this job was active", t, j["id"]))
            c.execute("UPDATE physical_sheets SET status='unverified', updated_at=? WHERE status IN ('printing','submitted')", (t,))
        rep = RecoveryReport(last["last_seen"] or last["started_at"], [j["id"] for j in jobs])
        for d in sorted(docs):
            doc = self.db.one("SELECT filename FROM documents WHERE id=?", (d,))
            if doc is None:
                continue
            # 'printing'/'submitted' at crash time are uncertain: they may or may not have come out of the printer
            pages = self.tracker.pages_with(d, ("printing", "submitted"))
            self.tracker.set_status(d, pages, "unverified", source="recovery", note="session interrupted: uncertain")
            job_pending = sorted({r[0] for r in self.db.query(
                "SELECT DISTINCT jp.page_no FROM job_pages jp JOIN print_jobs j ON j.id=jp.job_id "
                "JOIN page_status ps ON ps.doc_id=j.doc_id AND ps.page_no=jp.page_no "
                f"WHERE j.id IN ({','.join('?' * len(rep.job_ids)) or 'NULL'}) AND j.doc_id=? AND ps.status='pending'",
                (*rep.job_ids, d))})
            from .ranges import format_ranges
            rep.docs.append(DocRecovery(
                d, doc["filename"], self.tracker.ranges_text(d, ("printed",)), self.tracker.ranges_text(d, ("unverified",)),
                format_ranges(job_pending, limit=12) or "-", self.tracker.ranges_text(d, ("failed",)),
                self.tracker.ranges_text(d, ("cancelled",)), len(self.tracker.pages_with(d, ("unverified",))),
                len(job_pending), format_ranges(job_pending, dash="-")))
        return rep
