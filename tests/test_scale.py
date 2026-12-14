import time
import pymupdf as fitz
from conftest import wait_for
from motionprint.models import BookSettings
from motionprint.config import VIRTUAL_PRINTER
from motionprint.models import LayoutSettings


def test_20000_pages(ctx, qapp, tmp_path):
    doc = fitz.open()
    for i in range(20000):
        doc.new_page(width=300, height=400)
    p = tmp_path / "huge.pdf"; doc.save(str(p)); doc.close()
    t = time.time(); did, _ = ctx.docs.import_pdf(str(p)); t_import = time.time() - t
    assert ctx.tracker.counts(did)["pending"] == 20000
    t = time.time(); ctx.tracker.set_status(did, range(1, 10001), "printed", source="user"); t_mark = time.time() - t
    t = time.time(); arr = ctx.tracker.array(did); t_arr = time.time() - t
    assert arr[0] == 4 and arr[19999] == 0
    t = time.time(); plan = ctx.plans.create_plan(did, BookSettings(signature_size=32)); t_plan = time.time() - t
    assert plan["verified"] and plan["sheets"] == 5000
    print(f"import {t_import:.2f}s  mark10k {t_mark:.2f}s  array {t_arr:.3f}s  plan(20k pages) {t_plan:.2f}s")
    assert t_import < 15 and t_mark < 10 and t_plan < 20
    # print a 200-page batch of it end to end
    pages = list(range(10001, 10201))
    jid = ctx.controller.submit_normal(did, pages, LayoutSettings(paper="A5"), VIRTUAL_PRINTER, silent=True)
    assert wait_for(qapp, lambda: ctx.db.one("SELECT status FROM print_jobs WHERE id=?", (jid,))["status"] == "completed", 120)
    assert ctx.tracker.counts(did)["unverified"] == 200
