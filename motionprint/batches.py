from __future__ import annotations
from .db import now
from .ranges import parse_spec, format_ranges


class BatchManager:
    def __init__(self, db, tracker, plans):
        self.db, self.tracker, self.plans = db, tracker, plans

    def create_page_batches(self, doc_id, pages, size, settings_json="") -> list[int]:
        size = max(1, int(size))
        pages = list(pages)
        t = now()
        base = self.db.scalar("SELECT COALESCE(MAX(batch_no),0) FROM print_batches WHERE doc_id=? AND mode='pages'", (doc_id,), 0)
        ids = []
        with self.db.tx() as c:
            for i in range(0, len(pages), size):
                grp = pages[i:i + size]
                spec = format_ranges(grp, dash="-")
                cur = c.execute("INSERT INTO print_batches(doc_id,mode,batch_no,label,spec,settings_json,created_at,updated_at)"
                                " VALUES(?,?,?,?,?,?,?,?)",
                                (doc_id, "pages", base + len(ids) + 1, f"Pages {format_ranges(grp, limit=3)}", spec,
                                 settings_json, t, t))
                ids.append(cur.lastrowid)
        return ids

    def create_signature_batches(self, doc_id, book_id, sig_nos, per_batch=1, settings_json="") -> list[int]:
        sig_nos = sorted(sig_nos)
        per_batch = max(1, int(per_batch))
        t = now()
        base = self.db.scalar("SELECT COALESCE(MAX(batch_no),0) FROM print_batches WHERE doc_id=? AND mode='signatures'", (doc_id,), 0)
        ids = []
        with self.db.tx() as c:
            for i in range(0, len(sig_nos), per_batch):
                grp = sig_nos[i:i + per_batch]
                cur = c.execute("INSERT INTO print_batches(doc_id,book_id,mode,batch_no,label,spec,sig_from,sig_to,settings_json,"
                                "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                (doc_id, book_id, "signatures", base + len(ids) + 1,
                                 f"Signature {grp[0]}" + (f"\u2013{grp[-1]}" if len(grp) > 1 else ""),
                                 ",".join(map(str, grp)), grp[0], grp[-1], settings_json, t, t))
                ids.append(cur.lastrowid)
        return ids

    def get(self, bid):
        return self.db.one("SELECT * FROM print_batches WHERE id=?", (bid,))

    def list(self, doc_id, mode=None):
        if mode:
            return self.db.query("SELECT * FROM print_batches WHERE doc_id=? AND mode=? ORDER BY batch_no", (doc_id, mode))
        return self.db.query("SELECT * FROM print_batches WHERE doc_id=? ORDER BY mode, batch_no", (doc_id,))

    def pages_of(self, batch) -> list[int]:
        d = self.db.one("SELECT page_count FROM documents WHERE id=?", (batch["doc_id"],))
        if batch["mode"] == "pages":
            return parse_spec(batch["spec"], d["page_count"])
        sigs = [int(x) for x in batch["spec"].split(",") if x]
        return [p for r in self.plans.sheets(batch["book_id"], sigs) for p in self.plans.sheet_row_pages(r)]

    def sig_list(self, batch) -> list[int]:
        return [int(x) for x in (batch["spec"] or "").split(",") if x]

    def refresh_status(self, bid) -> str:
        b = self.get(bid)
        if b is None:
            return "pending"
        st = self.tracker.status_of(b["doc_id"], self.pages_of(b))
        cnt = {}
        for v in st.values():
            cnt[v] = cnt.get(v, 0) + 1
        n = len(st) or 1
        active = self.db.scalar("SELECT COUNT(*) FROM print_jobs WHERE batch_id=? AND status IN "
                                "('created','rendering','submitted','spooled','printing','paused')", (bid,), 0)
        if b["status"] == "cancelled" and not active and not cnt.get("printed") and not cnt.get("printing"):
            return "cancelled"
        if cnt.get("printed", 0) == n:
            s = "completed"
        elif active or cnt.get("printing", 0) or cnt.get("submitted", 0):
            s = "printing"
        elif cnt.get("printed", 0) or cnt.get("unverified", 0):
            s = "partial"
        elif cnt.get("failed", 0):
            s = "failed"
        elif cnt.get("cancelled", 0) == n:
            s = "cancelled"
        else:
            s = "pending"
        self.db.execute("UPDATE print_batches SET status=?, updated_at=? WHERE id=?", (s, now(), bid))
        return s

    def set_cancelled(self, bid):
        self.db.execute("UPDATE print_batches SET status='cancelled', updated_at=? WHERE id=?", (now(), bid))
