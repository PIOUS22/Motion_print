"""Page Tracking Engine - the single source of truth for per-page status."""
from __future__ import annotations
from .config import STATUSES, STATUS_CODE
from .db import now
from .ranges import format_ranges

USER = "user"   # only an explicit user action may overwrite a 'printed' (confirmed) page


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


class PageTracker:
    def __init__(self, db):
        self.db = db

    def init_document(self, doc_id: int, page_count: int, chapter_of=None, start: int = 1):
        t = now()
        with self.db.tx() as c:
            for chunk in _chunks(list(range(start, page_count + 1)), 5000):
                c.executemany("INSERT OR IGNORE INTO pdf_pages(doc_id,page_no,chapter) VALUES(?,?,?)",
                              [(doc_id, p, chapter_of[p - 1] if chapter_of and p - 1 < len(chapter_of) else None)
                               for p in chunk])
                c.executemany("INSERT OR IGNORE INTO page_status(doc_id,page_no,status,updated_at) "
                              "VALUES(?,?, 'pending', ?)", [(doc_id, p, t) for p in chunk])

    def set_status(self, doc_id, pages, new, source="system", job_id=None, note="",
                   only_from=None, force=False, count_attempt=False) -> int:
        """Change status of pages. Automatic sources can never overwrite 'printed' (never lose confirmed
        information) unless force=True (explicit user-approved reprint)."""
        assert new in STATUS_CODE, new
        pages = sorted(set(int(p) for p in pages))
        if not pages:
            return 0
        only_from = set(only_from) if only_from else None
        t, changed = now(), 0
        with self.db.tx() as c:
            for chunk in _chunks(pages, 500):
                q = ",".join("?" * len(chunk))
                rows = c.execute(f"SELECT page_no,status FROM page_status WHERE doc_id=? AND page_no IN ({q})",
                                 [doc_id, *chunk]).fetchall()
                upd, hist = [], []
                for r in rows:
                    old = r["status"]
                    if old == new or (only_from and old not in only_from):
                        continue
                    if old == "printed" and source != USER and not force:
                        continue
                    upd.append((new, t, job_id, note, 1 if count_attempt else 0, doc_id, r["page_no"]))
                    hist.append((doc_id, r["page_no"], t, old, new, source, job_id, note))
                if upd:
                    c.executemany("UPDATE page_status SET status=?, updated_at=?, last_job_id=COALESCE(?,last_job_id),"
                                  " note=?, attempts=attempts+? WHERE doc_id=? AND page_no=?", upd)
                    c.executemany("INSERT INTO page_history(doc_id,page_no,ts,old_status,new_status,source,job_id,note)"
                                  " VALUES(?,?,?,?,?,?,?,?)", hist)
                    changed += len(upd)
        return changed

    def counts(self, doc_id=None) -> dict:
        out = {s: 0 for s in STATUSES}
        if doc_id is None:
            rows = self.db.query("SELECT status,COUNT(*) n FROM page_status GROUP BY status")
        else:
            rows = self.db.query("SELECT status,COUNT(*) n FROM page_status WHERE doc_id=? GROUP BY status", (doc_id,))
        for r in rows:
            out[r["status"]] = r["n"]
        return out

    def array(self, doc_id: int) -> bytearray:
        n = self.db.scalar("SELECT page_count FROM documents WHERE id=?", (doc_id,), 0)
        arr = bytearray(n)
        for r in self.db.query("SELECT page_no,status FROM page_status WHERE doc_id=? AND status!='pending'", (doc_id,)):
            if r[0] <= n:
                arr[r[0] - 1] = STATUS_CODE[r[1]]
        return arr

    def pages_with(self, doc_id, statuses) -> list[int]:
        q = ",".join("?" * len(statuses))
        return [r[0] for r in self.db.query(
            f"SELECT page_no FROM page_status WHERE doc_id=? AND status IN ({q}) ORDER BY page_no",
            (doc_id, *statuses))]

    def ranges_text(self, doc_id, statuses, limit=12) -> str:
        return format_ranges(self.pages_with(doc_id, statuses), limit=limit) or "-"

    def status_of(self, doc_id, pages) -> dict[int, str]:
        out = {}
        pages = sorted(set(pages))
        for chunk in _chunks(pages, 500):
            q = ",".join("?" * len(chunk))
            for r in self.db.query(f"SELECT page_no,status FROM page_status WHERE doc_id=? AND page_no IN ({q})",
                                   (doc_id, *chunk)):
                out[r[0]] = r[1]
        return out

    def page_info(self, doc_id, page):
        return self.db.one("SELECT * FROM page_status WHERE doc_id=? AND page_no=?", (doc_id, page))

    def history(self, doc_id, page, limit=100):
        return self.db.query("SELECT * FROM page_history WHERE doc_id=? AND page_no=? ORDER BY id DESC LIMIT ?",
                             (doc_id, page, limit))
