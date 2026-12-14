from __future__ import annotations
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QLineEdit, QPlainTextEdit

from ..controller import PrintError
from ..ranges import parse_spec, format_ranges
from .common import View, DocCombo
from .widgets import make_table, fill_table, label, info, warn, ask


class BatchView(View):
    def __init__(self, ctx):
        super().__init__(ctx)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Batch Manager", "h1"))
        lay.addWidget(label("Split a big job into small batches. Pages use the settings of the Normal Printing tab; signature batches use the saved book plan "
                            "and Book Printing settings.", "muted", True))
        r = QHBoxLayout(); self.doc = DocCombo(ctx); self.mode = QComboBox(); self.mode.addItem("Page batches", "pages"); self.mode.addItem("Signature batches", "signatures")
        self.spec = QLineEdit(); self.spec.setPlaceholderText("pages (empty = all)"); self.size = QSpinBox(); self.size.setRange(1, 100000); self.size.setValue(ctx.settings.get("default_batch_size"))
        self.size.setSuffix(" per batch")
        b = QPushButton("Create batches"); b.setObjectName("primary"); b.clicked.connect(self.create)
        for w in (self.doc, self.mode, self.spec, self.size, b):
            r.addWidget(w)
        lay.addLayout(r)
        self.table = make_table(["#", "Batch", "Type", "Pages", "Status", "Attempts", "Spec"], [40, 220, 90, 70, 110, 70])
        self.table.setSelectionMode(self.table.SelectionMode.ExtendedSelection)
        lay.addWidget(self.table, 1)
        r = QHBoxLayout()
        for text, fn, name in (("Print selected", self.print_sel, "primary"), ("Pause", self.pause, None), ("Resume", self.resume, None),
                               ("Retry failed", self.retry, None), ("Cancel selected", self.cancel, "danger"), ("Batch history", self.history, None)):
            b = QPushButton(text)
            if name:
                b.setObjectName(name)
            b.clicked.connect(fn); r.addWidget(b)
        r.addStretch(); lay.addLayout(r)
        self.doc.docChanged.connect(lambda _: self.refresh())
        self.doc.reload()
        self._ids = []

    def selected(self):
        return [self._ids[i.row()] for i in self.table.selectionModel().selectedRows()]

    def create(self):
        d = self.doc.doc_id
        if not d:
            return
        n = self.ctx.docs.get(d)["page_count"]
        try:
            if self.mode.currentData() == "pages":
                pages = parse_spec(self.spec.text(), n)
                self.ctx.batches.create_page_batches(d, pages, self.size.value())
            else:
                plan = self.ctx.plans.plans_for_doc(d)
                if not plan:
                    warn(self, "Batches", "Create a book plan in Book Printing first."); return
                sigs = [s["sig_no"] for s in self.ctx.plans.signatures(plan[0]["id"])]
                self.ctx.batches.create_signature_batches(d, plan[0]["id"], sigs, self.size.value())
        except ValueError as e:
            warn(self, "Batches", str(e)); return
        self.refresh()

    def _active_job(self, bid):
        r = self.ctx.db.one("SELECT id FROM print_jobs WHERE batch_id=? AND status IN ('created','rendering','submitted','spooled','printing','paused') "
                            "ORDER BY id DESC LIMIT 1", (bid,))
        return r["id"] if r else None

    def _print(self, bid, retry=False):
        b = self.ctx.batches.get(bid)
        d = b["doc_id"]
        if self._active_job(bid):
            return
        if b["mode"] == "pages":
            pages = self.ctx.batches.pages_of(b)
            st = self.ctx.tracker.status_of(d, pages)
            pages = [p for p in pages if (st.get(p) in ("failed", "cancelled")) if retry] if retry else \
                    [p for p in pages if st.get(p) in ("pending", "failed", "cancelled")]
            if not pages:
                info(self, "Batch", f"{b['label']}: nothing to print (everything is printed, unverified or in progress)."); return
            nv = self.go("normal_settings")
            ls, pr, copies, dup = nv
            try:
                self.ctx.controller.submit_normal(d, pages, ls, pr, copies, dup, batch_id=bid, label=b["label"], force=False)
            except PrintError as e:
                warn(self, "Batch", str(e))
        else:
            self.go("book_print", book_id=b["book_id"], sigs=self.ctx.batches.sig_list(b), retry=retry, batch_id=bid)

    def print_sel(self):
        ids = self.selected()
        if not ids:
            info(self, "Batches", "Select batches first."); return
        if len(ids) > 1 and not ask(self, "Print several batches", "Batches are sent one at a time by you. Only the first selected batch will be started now.", "OK"):
            return
        self._print(ids[0]); self.refresh()

    def retry(self):
        ids = self.selected() or [r["id"] for r in self.ctx.batches.list(self.doc.doc_id) if r["status"] in ("failed", "partial")]
        if ids:
            self._print(ids[0], True)
        self.refresh()

    def pause(self):
        for b in self.selected():
            j = self._active_job(b)
            if j:
                self.ctx.controller.pause(j)

    def resume(self):
        for b in self.selected():
            j = self._active_job(b)
            if j:
                self.ctx.controller.resume(j)

    def cancel(self):
        ids = self.selected()
        if ids and ask(self, "Cancel batches", f"Cancel {len(ids)} batch(es)? Active jobs are stopped; already confirmed pages stay Printed.", "Cancel batches"):
            for b in ids:
                j = self._active_job(b)
                if j:
                    self.ctx.controller.cancel(j)
                self.ctx.batches.set_cancelled(b)
            self.refresh()

    def history(self):
        ids = self.selected()
        if not ids:
            return
        rows = self.ctx.db.query("SELECT id,status,created_at,finished_at,error FROM print_jobs WHERE batch_id=? ORDER BY id DESC", (ids[0],))
        info(self, "Batch history", "\n".join(f"Job {r['id']}: {r['status']}  {r['created_at']} \u2192 {r['finished_at'] or '...'}  {r['error'] or ''}" for r in rows) or "No jobs yet.")

    def refresh(self):
        d = self.doc.doc_id
        rows, self._ids = [], []
        if d:
            for b in self.ctx.batches.list(d):
                st = self.ctx.batches.refresh_status(b["id"]) if not self.table.hasFocus() or True else b["status"]
                n = len(self.ctx.batches.pages_of(b))
                rows.append([b["batch_no"], b["label"], b["mode"], n, st if st != "completed" else "printed", b["attempts"], (b["spec"] or "")[:40]])
                self._ids.append(b["id"])
        fill_table(self.table, rows, 4)
