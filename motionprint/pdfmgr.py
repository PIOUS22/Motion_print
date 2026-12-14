"""PDF Manager: import, verify, preview. Never loads all pages into memory."""
from __future__ import annotations
import hashlib
import os
import uuid
import pymupdf as fitz

from .db import now


class PDFManager:
    def __init__(self, db, tracker):
        self.db, self.tracker = db, tracker
        self._open: dict[int, fitz.Document] = {}   # preview cache (GUI thread only)

    @staticmethod
    def quick_hash(path: str) -> str:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            head = f.read(65536)
            f.seek(max(0, size - 65536))
            tail = f.read(65536)
        return hashlib.sha1(head + tail + str(size).encode()).hexdigest()

    def get(self, doc_id):
        return self.db.one("SELECT * FROM documents WHERE id=?", (doc_id,))

    def all(self):
        return self.db.query("SELECT * FROM documents ORDER BY filename COLLATE NOCASE")

    def import_pdf(self, path: str):
        path = os.path.abspath(path)
        ex = self.db.one("SELECT id FROM documents WHERE path=?", (path,))
        if ex:
            return ex["id"], False
        doc = fitz.open(path)
        if doc.needs_pass:
            raise ValueError("This PDF is password protected. Remove the password first.")
        n = doc.page_count
        if n == 0:
            raise ValueError("This PDF has no pages.")
        meta = doc.metadata or {}
        toc = [t for t in doc.get_toc(simple=True) if 1 <= t[2] <= n]
        st = os.stat(path)
        chapter_of = [None] * n
        lvl1 = [t for t in toc if t[0] == 1]
        for i, t in enumerate(lvl1):
            end = (lvl1[i + 1][2] - 1) if i + 1 < len(lvl1) else n
            for p in range(t[2], max(t[2], end) + 1):
                chapter_of[p - 1] = t[1]
        with self.db.tx() as c:
            cur = c.execute(
                "INSERT INTO documents(uid,path,filename,file_size,mtime,quick_hash,page_count,title,author,imported_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                (uuid.uuid4().hex, path, os.path.basename(path), st.st_size, st.st_mtime, self.quick_hash(path), n,
                 meta.get("title"), meta.get("author"), now()))
            did = cur.lastrowid
            rows = []
            for i, (lvl, title, pg) in enumerate(toc):
                end = n
                for lvl2, _, pg2 in toc[i + 1:]:
                    if lvl2 <= lvl:
                        end = max(pg, pg2 - 1)
                        break
                rows.append((did, lvl, title, pg, end))
            c.executemany("INSERT INTO bookmarks(doc_id,level,title,page_no,end_page) VALUES(?,?,?,?,?)", rows)
            self.tracker.init_document(did, n, chapter_of)
        doc.close()
        return did, True

    def check_file(self, doc_id: int) -> str:
        """'ok' | 'missing' | 'modified' (also persisted in documents.file_state)."""
        d = self.get(doc_id)
        if d is None:
            return "missing"
        if not os.path.exists(d["path"]):
            state = "missing"
        else:
            st = os.stat(d["path"])
            state = "ok"
            if st.st_size != d["file_size"] or abs(st.st_mtime - (d["mtime"] or 0)) > 1:
                state = "ok" if self.quick_hash(d["path"]) == d["quick_hash"] else "modified"
        self.db.execute("UPDATE documents SET file_state=? WHERE id=?", (state, doc_id))
        return state

    def check_all(self) -> dict[int, str]:
        return {d["id"]: self.check_file(d["id"]) for d in self.all()}

    def relink(self, doc_id: int, new_path: str) -> str:
        d = self.get(doc_id)
        doc = fitz.open(new_path)
        n = doc.page_count
        doc.close()
        st = os.stat(new_path)
        self.db.execute("UPDATE documents SET path=?, filename=?, file_size=?, mtime=?, quick_hash=?, file_state='ok' WHERE id=?",
                        (os.path.abspath(new_path), os.path.basename(new_path), st.st_size, st.st_mtime,
                         self.quick_hash(new_path), doc_id))
        return "" if n == d["page_count"] else f"Page count differs: {d['page_count']} -> {n}. Review the page tracker."

    def accept_modified(self, doc_id: int) -> str:
        """User accepts the changed file as the new reference (page statuses are kept)."""
        d = self.get(doc_id)
        doc = fitz.open(d["path"])
        n = doc.page_count
        doc.close()
        old = d["page_count"]
        with self.db.tx() as c:
            if n > old:
                self.tracker.init_document(doc_id, n, start=old + 1)
            elif n < old:
                c.execute("DELETE FROM pdf_pages WHERE doc_id=? AND page_no>?", (doc_id, n))
                c.execute("DELETE FROM page_status WHERE doc_id=? AND page_no>?", (doc_id, n))
            st = os.stat(d["path"])
            c.execute("UPDATE documents SET page_count=?, file_size=?, mtime=?, quick_hash=?, file_state='ok' WHERE id=?",
                      (n, st.st_size, st.st_mtime, self.quick_hash(d["path"]), doc_id))
        self._close(doc_id)
        return f"Page count changed {old} -> {n}." if n != old else ""

    def remove(self, doc_id: int):
        with self.db.tx() as c:
            c.execute("DELETE FROM page_history WHERE doc_id=?", (doc_id,))
            c.execute("DELETE FROM documents WHERE id=?", (doc_id,))   # cascades pages, status, books, batches
        self._close(doc_id)

    def bookmarks(self, doc_id):
        return self.db.query("SELECT * FROM bookmarks WHERE doc_id=? ORDER BY id", (doc_id,))

    # ---- preview ----
    def _close(self, doc_id):
        d = self._open.pop(doc_id, None)
        if d:
            d.close()

    def render_page(self, doc_id: int, page_no: int, width_px: int = 480):
        """Returns (rgb_bytes, w, h, stride) for a preview image."""
        if doc_id not in self._open:
            if len(self._open) > 2:
                self._close(next(iter(self._open)))
            self._open[doc_id] = fitz.open(self.get(doc_id)["path"])
        page = self._open[doc_id][page_no - 1]
        zoom = width_px / page.rect.width
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return bytes(pix.samples), pix.width, pix.height, pix.stride
