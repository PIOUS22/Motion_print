"""Book plans: imposed sheets/signatures stored in SQLite, mapped to original PDF pages."""
from __future__ import annotations
from .db import now
from .imposition import impose_booklet, insert_blanks, verify, summarize
from .models import BookSettings
from .tracker import USER


def aggregate_status(statuses: list[str]) -> str:
    s = set(statuses)
    if not s:
        return "pending"
    if s == {"printed"}:
        return "printed"
    for st in ("printing", "submitted", "failed", "cancelled", "unverified"):
        if st in s:
            return st
    return "partial" if "printed" in s else "pending"


class BookPlanManager:
    def __init__(self, db, tracker):
        self.db, self.tracker = db, tracker

    def create_plan(self, doc_id: int, bs: BookSettings, selection=None, name: str = "") -> dict:
        doc = self.db.one("SELECT * FROM documents WHERE id=?", (doc_id,))
        n = doc["page_count"]
        sel = list(selection) if selection else list(range(1, n + 1))
        covers = set(range(1, bs.cover_front + 1)) | set(range(n - bs.cover_back + 1, n + 1) if bs.cover_back else [])
        inner = [p for p in sel if p not in covers]
        if not inner:
            raise ValueError("No inner pages left to print after removing the cover pages.")
        seq_pages = insert_blanks(inner, bs.blank_after)
        sides = impose_booklet(seq_pages, bs.signature_size, bs.binding, bs.pad_to_signature)
        problems = verify(sides, inner)
        if problems:
            raise RuntimeError("Imposition verification failed: " + "; ".join(problems[:5]))
        summ = summarize(sides, len(inner))
        t = now()
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT INTO book_settings(doc_id,name,settings_json,selection_spec,total_pages,imposed_positions,"
                "total_sheets,blank_positions,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (doc_id, name or f"Book plan {t}", bs.to_json(), "", len(inner), summ["positions"], summ["sheets"],
                 summ["blanks"], t))
            book_id = cur.lastrowid
            sig_ids = {}
            for sig in sorted({s.signature for s in sides}):
                ss = [s for s in sides if s.signature == sig]
                pg = [p for s in ss for p in s.pages]
                cur = c.execute("INSERT INTO book_signatures(book_id,sig_no,first_page,last_page,page_count,sheet_count)"
                                " VALUES(?,?,?,?,?,?)",
                                (book_id, sig, min(pg) if pg else None, max(pg) if pg else None, len(pg), len(ss) // 2))
                sig_ids[sig] = cur.lastrowid
            c.executemany(
                "INSERT INTO physical_sheets(book_id,signature_id,sheet_no,sig_sheet,side,seq,left_page,right_page,"
                "left_book,right_book,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                [(book_id, sig_ids[s.signature], s.sheet_no, s.sig_sheet, s.side, s.seq, s.slots[0], s.slots[1],
                  s.book_pos[0], s.book_pos[1], t) for s in sides])
        summ["book_id"] = book_id
        summ["verified"] = True
        return summ

    def plans_for_doc(self, doc_id):
        return self.db.query("SELECT * FROM book_settings WHERE doc_id=? ORDER BY id DESC", (doc_id,))

    def load_settings(self, book_id) -> BookSettings:
        return BookSettings.from_json(self.db.scalar("SELECT settings_json FROM book_settings WHERE id=?", (book_id,)))

    def signatures(self, book_id):
        return self.db.query("SELECT * FROM book_signatures WHERE book_id=? ORDER BY sig_no", (book_id,))

    def sheets(self, book_id, signature_nos=None):
        if signature_nos:
            q = ",".join("?" * len(signature_nos))
            return self.db.query(
                f"SELECT ps.* FROM physical_sheets ps JOIN book_signatures bs ON bs.id=ps.signature_id "
                f"WHERE ps.book_id=? AND bs.sig_no IN ({q}) ORDER BY ps.seq", (book_id, *signature_nos))
        return self.db.query("SELECT * FROM physical_sheets WHERE book_id=? ORDER BY seq", (book_id,))

    def sheet_row_pages(self, row) -> list[int]:
        return [p for p in (row["left_page"], row["right_page"]) if p is not None]

    def set_sheet_status(self, sheet_ids, new, job_id=None, source="engine", note="", only_from=None,
                         force=False, count_attempt=False):
        """Update sheet sides AND their original pages together."""
        sheet_ids = list(sheet_ids)
        if not sheet_ids:
            return
        only_from = set(only_from) if only_from else None
        t = now()
        book_ids: set = set()
        with self.db.tx() as c:
            for i in range(0, len(sheet_ids), 500):
                chunk = sheet_ids[i:i + 500]
                q = ",".join("?" * len(chunk))
                rows = c.execute(f"SELECT ps.*, bs.doc_id FROM physical_sheets ps JOIN book_settings bs ON bs.id=ps.book_id "
                                 f"WHERE ps.id IN ({q})", chunk).fetchall()
                upd, pages_by_doc = [], {}
                book_ids.update(r['book_id'] for r in rows)
                for r in rows:
                    if only_from and r["status"] not in only_from:
                        continue
                    if r["status"] == "printed" and source != USER and not force:
                        continue
                    upd.append((new, t, r["id"]))
                    pages_by_doc.setdefault(r["doc_id"], []).extend(self.sheet_row_pages(r))
                if upd:
                    c.executemany("UPDATE physical_sheets SET status=?, updated_at=? WHERE id=?", upd)
                for doc_id, pages in pages_by_doc.items():
                    self.tracker.set_status(doc_id, pages, new, source=source, job_id=job_id, note=note,
                                            force=force, count_attempt=count_attempt)
        for b in book_ids:
            self.refresh_signatures(b)

    def refresh_from_pages(self, book_id):
        """Derive sheet-side status from the authoritative per-page status (e.g. after manual edits)."""
        b = self.db.one("SELECT doc_id FROM book_settings WHERE id=?", (book_id,))
        arr = {r[0]: r[1] for r in self.db.query("SELECT page_no,status FROM page_status WHERE doc_id=?", (b["doc_id"],))}
        upd = []
        for r in self.sheets(book_id):
            pg = self.sheet_row_pages(r)
            if not pg:
                continue
            st = aggregate_status([arr.get(p, "pending") for p in pg])
            if st == "partial":
                st = "unverified"
            if st != r["status"]:
                upd.append((st, r["id"]))
        if upd:
            self.db.conn.executemany("UPDATE physical_sheets SET status=? WHERE id=?", upd)
        self.refresh_signatures(book_id)

    def refresh_signatures(self, book_id):
        rows = self.db.query("SELECT signature_id, status FROM physical_sheets WHERE book_id=?", (book_id,))
        by = {}
        for r in rows:
            by.setdefault(r["signature_id"], []).append(r["status"])
        with self.db.tx() as c:
            c.executemany("UPDATE book_signatures SET status=? WHERE id=?",
                          [(aggregate_status(v), k) for k, v in by.items()])
