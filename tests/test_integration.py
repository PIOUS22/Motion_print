import json
import pymupdf as fitz
from conftest import make_pdf, wait_for
from motionprint.config import VIRTUAL_PRINTER
from motionprint.models import LayoutSettings, BookSettings
from motionprint.ranges import parse_spec


def test_import_and_tracking_rules(ctx, tmp_path):
    pdf = make_pdf(tmp_path / "book.pdf", 40)
    did, created = ctx.docs.import_pdf(pdf)
    assert created and ctx.docs.import_pdf(pdf) == (did, False)
    assert ctx.tracker.counts(did)["pending"] == 40
    assert len(ctx.docs.bookmarks(did)) == 3
    ctx.tracker.set_status(did, range(1, 11), "printed", source="user")
    # automatic sources can never overwrite a confirmed page
    ctx.tracker.set_status(did, [1, 2], "failed", source="spooler")
    assert ctx.tracker.status_of(did, [1, 2]) == {1: "printed", 2: "printed"}
    ctx.tracker.set_status(did, [1], "failed", source="user")
    assert ctx.tracker.page_info(did, 1)["status"] == "failed"
    assert ctx.tracker.history(did, 1)[0]["new_status"] == "failed"


def test_file_change_detection(ctx, tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", 12)
    did, _ = ctx.docs.import_pdf(pdf)
    assert ctx.docs.check_file(did) == "ok"
    make_pdf(tmp_path / "a.pdf", 13)
    assert ctx.docs.check_file(did) == "modified"
    (tmp_path / "a.pdf").unlink()
    assert ctx.docs.check_file(did) == "missing"


def test_normal_print_never_auto_confirms(ctx, qapp, tmp_path):
    did, _ = ctx.docs.import_pdf(make_pdf(tmp_path / "n.pdf", 30))
    pages = parse_spec("1-10, 20-25", 30)
    jid = ctx.controller.submit_normal(did, pages, LayoutSettings(paper="A5"), VIRTUAL_PRINTER)
    assert wait_for(qapp, lambda: ctx.db.one("SELECT status FROM print_jobs WHERE id=?", (jid,))["status"] == "completed")
    c = ctx.tracker.counts(did)
    assert c["printed"] == 0 and c["unverified"] == 16 and c["pending"] == 14     # job done != physically printed
    out = ctx.data_dir / "exports"
    pdfs = list(out.glob("*.pdf"))
    assert len(pdfs) == 1 and fitz.open(pdfs[0]).page_count == 16
    ctx.controller.confirm_job(jid)                                                # user confirms
    assert ctx.tracker.counts(did)["printed"] == 16
    h = ctx.db.one("SELECT * FROM print_history WHERE job_id=?", (jid,))
    assert json.loads(h["snapshot_json"])["printed"] == 16 and h["ranges"] == "1\u201310, 20\u201325"


def test_book_plan_and_print(ctx, qapp, tmp_path):
    did, _ = ctx.docs.import_pdf(make_pdf(tmp_path / "b.pdf", 38))
    bs = BookSettings(paper="A4", signature_size=16, outer_mm=0, top_mm=0, bottom_mm=0)
    plan = ctx.plans.create_plan(did, bs)
    assert plan["pages"] == 38 and plan["blanks"] == 2 and plan["signatures"] == 3 and plan["verified"]
    sigs = ctx.plans.signatures(plan["book_id"])
    assert [s["sheet_count"] for s in sigs] == [4, 4, 2]
    sheets = ctx.plans.sheets(plan["book_id"], [1])
    first = sheets[0]
    assert (first["side"], first["left_page"], first["right_page"]) == ("front", 16, 1)
    units = ctx.controller.book_units(sheets)
    assert len(units) == 8
    jid = ctx.controller.submit_units(did, units, bs, VIRTUAL_PRINTER, duplex="short", mode="book", book_id=plan["book_id"])
    assert wait_for(qapp, lambda: ctx.db.one("SELECT status FROM print_jobs WHERE id=?", (jid,))["status"] == "completed")
    c = ctx.tracker.counts(did)
    assert c["unverified"] == 16 and c["printed"] == 0
    assert ctx.plans.signatures(plan["book_id"])[0]["status"] == "unverified"
    # manual page edit propagates to sheets/signatures
    ctx.tracker.set_status(did, range(1, 17), "printed", source="user")
    ctx.plans.refresh_from_pages(plan["book_id"])
    assert ctx.plans.signatures(plan["book_id"])[0]["status"] == "printed"
    # imposed output page 1 is [16 | 1] on a landscape A4 sheet
    pdf = next((ctx.data_dir / "exports").glob("*.pdf"))
    d = fitz.open(pdf)
    assert d.page_count == 8 and d[0].rect.width > d[0].rect.height
    # layout engine (vector): front of sheet 1 must show page 16 on the left and page 1 on the right
    from motionprint.layout import render_side
    src, out = fitz.open(str(tmp_path / "b.pdf")), fitz.open()
    pg = render_side(out, src, [16, 1], bs)
    xs = {w[4]: w[0] for w in pg.get_text("words")}
    # words are "PAGE", "16" / "PAGE", "1" -> compare the numeric words' x positions
    nums = sorted((w[0], w[4]) for w in pg.get_text("words") if w[4].isdigit())
    assert [n for _, n in nums] == ["16", "1"] and nums[0][0] < pg.rect.width / 2 < nums[1][0]


def test_manual_duplex_fronts_then_backs(ctx, qapp, tmp_path):
    did, _ = ctx.docs.import_pdf(make_pdf(tmp_path / "m.pdf", 16))
    bs = BookSettings(paper="A4")
    plan = ctx.plans.create_plan(did, bs)
    sheets = ctx.plans.sheets(plan["book_id"])
    fronts = ctx.controller.book_units(sheets, side="front")
    backs = ctx.controller.book_units(sheets, side="back", reverse=True, rotate_back=True)
    assert [u.side for u in fronts] == ["front"] * 4 and [u.side for u in backs] == ["back"] * 4
    assert backs[0].sheet_id == sheets[-1]["id"] and backs[0].rotate180
    j1 = ctx.controller.submit_units(did, fronts, bs, VIRTUAL_PRINTER, mode="book", book_id=plan["book_id"])
    assert wait_for(qapp, lambda: ctx.db.one("SELECT status FROM print_jobs WHERE id=?", (j1,))["status"] == "completed")
    # fronts hold only their own pages; backs are still pending
    c = ctx.tracker.counts(did)
    assert c["unverified"] == 8 and c["pending"] == 8


def test_crash_recovery(ctx, tmp_path):
    from motionprint.recovery import RecoveryManager
    did, _ = ctx.docs.import_pdf(make_pdf(tmp_path / "r.pdf", 20))
    ctx.tracker.set_status(did, range(1, 6), "printed", source="user")
    ctx.recovery.start_session()
    cur = ctx.db.execute("INSERT INTO print_jobs(token,doc_id,doc_name,status,total_pages,created_at) VALUES('t1',?,?,?,?,?)",
                         (did, "r.pdf", "submitted", 10, "2026-01-01T00:00:00"))
    jid = cur.lastrowid
    ctx.db.conn.executemany("INSERT INTO job_pages VALUES(?,?,?)", [(jid, i, 6 + i) for i in range(10)])
    ctx.tracker.set_status(did, range(6, 11), "submitted", source="engine")
    ctx.tracker.set_status(did, [11, 12], "printing", source="engine")
    # --- app dies here (no end_session) ---
    rec2 = RecoveryManager(ctx.db, ctx.tracker)
    rep = rec2.start_session()
    assert rep and rep.job_ids == [jid]
    d = rep.docs[0]
    assert d.printed == "1\u20135" and d.unverified == "6\u201312" and d.pending == "13\u201315"
    c = ctx.tracker.counts(did)
    assert c["printed"] == 5 and c["unverified"] == 7 and c["submitted"] == 0 and c["printing"] == 0
    assert ctx.db.one("SELECT status FROM print_jobs WHERE id=?", (jid,))["status"] == "interrupted"
    rec2.end_session()
    assert rec2.start_session() is None                               # clean restart: nothing to recover


def test_reports_and_exports(ctx, qapp, tmp_path):
    did, _ = ctx.docs.import_pdf(make_pdf(tmp_path / "x.pdf", 12))
    jid = ctx.controller.submit_normal(did, list(range(1, 7)), LayoutSettings(paper="A5"), VIRTUAL_PRINTER)
    assert wait_for(qapp, lambda: ctx.db.one("SELECT status FROM print_jobs WHERE id=?", (jid,))["status"] == "completed")
    ctx.controller.confirm_job(jid)
    for kind in ("daily", "weekly", "monthly", "document"):
        title, headers, rows = ctx.reports.build(kind, "2000-01-01", "2100-01-01")
        assert rows and len(rows[0]) == len(headers)
    ctx.reports.to_csv(tmp_path / "r.csv", headers, rows)
    ctx.reports.to_xlsx(tmp_path / "r.xlsx", title, headers, rows)
    ctx.reports.to_pdf(tmp_path / "r.pdf", title, headers, rows)
    assert fitz.open(tmp_path / "r.pdf").page_count == 1 and (tmp_path / "r.xlsx").stat().st_size > 1000


def test_backup_and_integrity(ctx):
    assert ctx.db.integrity_ok()
    b = ctx.db.backup("test")
    assert b.exists() and ctx.db.list_backups()


def test_spine_and_cover(tmp_path):
    from motionprint.covers import spine_width_mm, sheets_for_pages, make_cover_spread
    assert spine_width_mm(100, 0.1) == 10.0 and spine_width_mm(25, 0.1, folded=True) == 5.0
    assert sheets_for_pages(200, False) == 100 and sheets_for_pages(200, True) == 50
    pdf = make_pdf(tmp_path / "c.pdf", 4)
    make_cover_spread(pdf, str(tmp_path / "cover.pdf"), 1, 4, 8.0, 148, 210)
    d = fitz.open(tmp_path / "cover.pdf")
    assert round(d[0].rect.width / 72 * 25.4) == 148 * 2 + 8 + 6
