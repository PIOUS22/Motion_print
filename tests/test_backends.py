import json, os, shutil, sqlite3, time
import pytest
from conftest import make_pdf, wait_for
from motionprint.config import VIRTUAL_PRINTER
from motionprint.controller import PrintError
from motionprint.models import LayoutSettings
from motionprint.printing import PrintBackend, BackendError, NullBackend, make_backend
from motionprint.printing import linux as L
from motionprint.printing.windows import job_state_from_flags, printer_level_from_status


# ------------------------------------------------------------------ pure decoding
def test_decode_job_states():
    assert L.decode_job({"job-id": 5, "job-state": 9})["state"] == "completed"
    assert L.decode_job({"job-state": 7})["state"] == "cancelled"
    assert L.decode_job({"job-state": 8})["state"] == "aborted"
    j = L.decode_job({"job-state": 5, "job-state-reasons": ["job-printing"], "job-impressions-completed": 12}, "P")
    assert j["state"] == "printing" and j["pages_printed"] == 12 and j["printer"] == "P"
    j = L.decode_job({"job-state": 3, "job-state-reasons": ["printer-stopped"]})
    assert j["state"] == "error" and "stopped" in j["status_text"].lower()
    assert L.decode_job({"job-state": 5, "job-state-reasons": ["media-empty-error"]})["state"] == "error"
    assert L.decode_job({"job-state": 4, "job-state-reasons": ["job-hold-until-specified"]})["state"] == "paused"
    assert "errors" in L.decode_job({"job-state": 9, "job-state-reasons": ["job-completed-with-errors"]})["status_text"].lower()
    assert L.decode_job({"job-state": 9, "job-state-reasons": ["processing-to-stop-point"]})["status_text"] == "Job completed"


def test_decode_printer():
    assert L.decode_printer({"printer-state": 3, "printer-state-reasons": ["none"]})[0] == "ok"
    lvl, txt = L.decode_printer({"printer-state": 5, "printer-state-reasons": ["media-empty-error"]})
    assert lvl == "error" and "paper" in txt.lower()
    assert L.decode_printer({"printer-state": 3, "printer-state-reasons": ["toner-low-warning"]})[0] == "warn"
    assert L.decode_printer({"printer-state": 5, "printer-state-reasons": ["paused"]})[0] == "error"
    assert L.decode_printer({"printer-state": 3, "printer-is-accepting-jobs": False})[0] == "error"
    assert L.decode_printer({"printer-state": 3, "printer-state-reasons": ["offline-report"]})[0] == "error"


def test_media_and_options():
    sup = ["iso_a3_297x420mm", "iso_a4_210x297mm", "na_letter_8.5x11in"]
    assert L.pick_media(sup, 297, 210) == "iso_a4_210x297mm"          # orientation-independent
    assert L.pick_media(sup, 215.9, 279.4) == "na_letter_8.5x11in"
    assert L.pick_media(sup, 100, 100) is None
    o = L.print_options(3, "short", "iso_a4_210x297mm", True)
    assert o == {"copies": "3", "sides": "two-sided-short-edge", "print-scaling": "fit", "media": "iso_a4_210x297mm"}
    assert L.print_options(1, "none", None, False)["sides"] == "one-sided"


def test_windows_flag_mapping():
    assert job_state_from_flags(0x10) == "printing" and job_state_from_flags(0x1) == "paused"
    assert job_state_from_flags(0x2) == "error" and job_state_from_flags(0x40) == "error" and job_state_from_flags(0x20) == "error"
    assert job_state_from_flags(0x4) == "deleting" and job_state_from_flags(0x80) == "completed"
    assert job_state_from_flags(0x8) == "spooling" and job_state_from_flags(0) == "queued"
    assert printer_level_from_status(0x10)[0] == "error" and printer_level_from_status(0x20000)[0] == "warn"
    assert printer_level_from_status(0)[0] == "ok" and printer_level_from_status(0x80)[0] == "error"


def test_factory_and_null():
    assert make_backend("none").name == "none" and not make_backend("none").available
    n = NullBackend("x", "linux"); assert not n.can_print
    n = NullBackend("x", "win32"); assert n.can_print
    assert "Unverified" in n.limitations


# ------------------------------------------------------------------ scripted fake backend through the full stack
class FakeBackend(PrintBackend):
    name, platform, supports_file_submit = "fake", "linux", True

    def __init__(self):
        self.jobs, self.submitted, self.up, self.n = {}, [], True, 100

    available = property(lambda s: s.up)
    unavailable_reason = property(lambda s: "FAKE: service down")

    def list_printers(self):
        return [{"name": "FAKE", "port": "usb", "driver": "x", "is_default": True, "duplex": True, "level": "ok", "status": "Ready", "jobs": 0}]

    def submit_file(self, printer, path, title, copies, duplex, w, h, fit=True):
        import pymupdf
        self.n += 1
        self.submitted.append(dict(printer=printer, title=title, copies=copies, duplex=duplex, wh=(w, h), pages=pymupdf.open(path).page_count))
        self.jobs[self.n] = {"job_id": self.n, "document": title, "state": "queued", "status_text": "queued", "pages_printed": 0,
                             "total_pages": 0, "user": "u", "printer": printer}
        return self.n

    def list_jobs(self, printer, job_ids=None):
        return [j for j in self.jobs.values() if not job_ids or j["job_id"] in job_ids]

    def set(self, state, pp=0, text=""):
        for j in self.jobs.values():
            j.update(state=state, pages_printed=pp, status_text=text or state)

    def control_job(self, printer, job_id, action):
        return True


@pytest.fixture()
def fctx(tmp_path, qapp):
    from motionprint.context import AppContext
    be = FakeBackend()
    c = AppContext(tmp_path / "d", backend=be)
    c.init_qt(); c.monitor.interval = 0.1
    c.fake = be
    did, _ = c.docs.import_pdf(make_pdf(tmp_path / "f.pdf", 20))
    c.did = did
    yield c
    c.shutdown()


def st(c, jid):
    return c.db.one("SELECT status FROM print_jobs WHERE id=?", (jid,))["status"]


def go(c, qapp, pages, **kw):
    ls = LayoutSettings(paper="A5")
    return c.controller.submit_normal(c.did, pages, ls, "FAKE", kw.pop("copies", 1), kw.pop("duplex", "none"), silent=True, **kw)


def test_fake_full_lifecycle_never_confirms(fctx, qapp):
    c = fctx
    jid = go(c, qapp, list(range(1, 11)), copies=1, duplex="short")
    assert wait_for(qapp, lambda: st(c, jid) == "submitted")
    assert c.fake.submitted[0]["duplex"] == "short" and c.fake.submitted[0]["copies"] == 1 and c.fake.submitted[0]["title"].startswith("MotionPrint-J")
    assert c.fake.submitted[0]["pages"] == 10                               # 1-up: one imposed side per page
    assert c.tracker.counts(c.did)["submitted"] == 10                       # "submitted" only
    c.fake.set("queued"); wait_for(qapp, lambda: st(c, jid) == "spooled")   # accepted by spooler
    assert st(c, jid) == "spooled" and c.tracker.counts(c.did)["printed"] == 0
    c.fake.set("printing", 4); wait_for(qapp, lambda: c.tracker.counts(c.did)["unverified"] == 4)
    cnt = c.tracker.counts(c.did)
    assert cnt["unverified"] == 4 and cnt["printing"] == 1 and cnt["submitted"] == 5 and cnt["printed"] == 0
    c.fake.set("completed", 10)
    assert wait_for(qapp, lambda: st(c, jid) == "completed")
    cnt = c.tracker.counts(c.did)
    assert cnt["unverified"] == 10 and cnt["printed"] == 0                  # completed job != physically confirmed
    assert c.db.one("SELECT spooler_job_id FROM print_jobs WHERE id=?", (jid,))[0] == 101
    c.controller.confirm_job(jid)
    assert c.tracker.counts(c.did)["printed"] == 10


def test_fake_error_then_recovery(fctx, qapp):
    c = fctx; alerts = []
    c.controller.alert.connect(lambda lvl, m: alerts.append(m))
    jid = go(c, qapp, [1, 2, 3])
    wait_for(qapp, lambda: st(c, jid) == "submitted")
    c.fake.set("error", 0, "Out of paper"); wait_for(qapp, lambda: any("Out of paper" in a for a in alerts))
    assert any("Out of paper" in a for a in alerts) and c.tracker.counts(c.did)["submitted"] == 3   # still just submitted
    c.fake.set("completed"); assert wait_for(qapp, lambda: st(c, jid) == "completed")


def test_fake_cancel_and_abort(fctx, qapp):
    c = fctx
    j1 = go(c, qapp, [1, 2, 3, 4]); wait_for(qapp, lambda: st(c, j1) == "submitted")
    c.fake.set("cancelled"); assert wait_for(qapp, lambda: st(c, j1) == "cancelled")
    assert c.tracker.counts(c.did)["cancelled"] == 4
    c.fake.jobs.clear()
    j2 = go(c, qapp, [5, 6]); wait_for(qapp, lambda: st(c, j2) == "submitted")
    c.fake.set("aborted", 0, "filter failed"); assert wait_for(qapp, lambda: st(c, j2) == "failed")
    assert c.tracker.counts(c.did)["failed"] == 2


def test_backend_down_and_virtual_still_works(fctx, qapp):
    c = fctx; c.fake.up = False
    with pytest.raises(PrintError) as e:
        go(c, qapp, [1])
    assert "service down" in str(e.value)
    jid = c.controller.submit_normal(c.did, [1, 2], LayoutSettings(paper="A5"), VIRTUAL_PRINTER, silent=True)
    assert wait_for(qapp, lambda: st(c, jid) == "completed")


def test_linux_flip_swap_setting(fctx, qapp):
    c = fctx; c.settings.set("linux_swap_flip", True)
    jid = go(c, qapp, [1, 2], duplex="short", copies=3); wait_for(qapp, lambda: st(c, jid) == "submitted")
    assert c.fake.submitted[-1]["duplex"] == "long" and c.fake.submitted[-1]["copies"] == 3


def test_reattach_after_restart(fctx, qapp, tmp_path):
    c = fctx
    jid = go(c, qapp, [1, 2, 3]); wait_for(qapp, lambda: st(c, jid) == "submitted")
    # simulate crash + restart with the spooler still holding the job
    from motionprint.recovery import RecoveryManager
    c.recovery.start_session()
    r2 = RecoveryManager(c.db, c.tracker); rep = r2.start_session()
    assert rep and jid in rep.job_ids and c.tracker.counts(c.did)["unverified"] == 3
    c.controller.jobs.clear()
    assert c.controller.reattach(rep.job_ids) == 1
    assert c.tracker.counts(c.did)["submitted"] == 3                        # watched again, still not confirmed
    c.fake.set("completed"); assert wait_for(qapp, lambda: st(c, jid) == "completed")
    assert c.tracker.counts(c.did)["unverified"] == 3 and c.tracker.counts(c.did)["printed"] == 0


# ------------------------------------------------------------------ real CUPS (skipped when no CUPS service)
def _cups():
    try:
        b = make_backend()
        return b if b.name == "cups" and b.available and b.list_printers() else None
    except Exception:
        return None


@pytest.mark.skipif(_cups() is None, reason="CUPS service with a queue not available")
def test_real_cups_end_to_end(tmp_path, qapp):
    from motionprint.context import AppContext
    be = _cups(); name = be.list_printers()[0]["name"]
    assert be.printer_status(name)[0] in ("ok", "warn")
    c = AppContext(tmp_path / "d", backend=be); c.init_qt(); c.monitor.interval = 0.3
    did, _ = c.docs.import_pdf(make_pdf(tmp_path / "c.pdf", 16))
    from motionprint.models import BookSettings
    plan = c.plans.create_plan(did, BookSettings(paper="A4", signature_size=8))
    rows = c.plans.sheets(plan["book_id"], [1])
    jid = c.controller.submit_units(did, c.controller.book_units(rows), c.plans.load_settings(plan["book_id"]), name, 1, "short", "book",
                                    book_id=plan["book_id"], silent=True)
    assert wait_for(qapp, lambda: st(c, jid) == "completed", 60)
    row = c.db.one("SELECT * FROM print_jobs WHERE id=?", (jid,))
    assert row["spooler_job_id"] and row["backend"] == "cups"
    cnt = c.tracker.counts(did)
    assert cnt["unverified"] == 8 and cnt["printed"] == 0
    jobs = be.list_jobs(name, [row["spooler_job_id"]])
    assert jobs and jobs[0]["state"] == "completed"      # matched by id: CUPS may not return job-name for finished jobs
    c.shutdown()


@pytest.mark.skipif(_cups() is None, reason="CUPS service not available")
def test_real_cups_cli_backend(tmp_path):
    cli = make_backend("cups-cli"); name = cli.list_printers()[0]["name"]
    pdf = make_pdf(tmp_path / "x.pdf", 2, with_toc=False)
    jid = cli.submit_file(name, pdf, "MotionPrint-Jtest", 1, "none", 210, 297, True)
    end = time.time() + 30
    while time.time() < end and not any(j["job_id"] == jid and j["state"] == "completed" for j in cli.list_jobs(name)):
        time.sleep(0.5)
    assert any(j["job_id"] == jid and j["state"] == "completed" for j in cli.list_jobs(name))


@pytest.mark.skipif(_cups() is None, reason="CUPS service not available")
def test_real_cups_pause_resume_cancel(tmp_path):
    be = _cups(); name = be.list_printers()[0]["name"]
    pdf = make_pdf(tmp_path / "y.pdf", 2, with_toc=False)
    os.system(f"cupsdisable {name}")
    try:
        jid = be.submit_file(name, pdf, "MotionPrint-Jpause", 1, "none", 210, 297, True)
        assert be.printer_status(name)[0] == "error"                       # disabled printer is reported as a problem
        assert be.control_job(name, jid, "pause")
        j = [x for x in be.list_jobs(name, [jid])][0]; assert j["state"] == "paused"
        assert be.control_job(name, jid, "delete")
        time.sleep(0.5)
        j = [x for x in be.list_jobs(name, [jid])][0]; assert j["state"] == "cancelled"
    finally:
        os.system(f"cupsenable {name}")


# ------------------------------------------------------------------ data dirs, migration, updates
def test_data_dirs(tmp_path, monkeypatch):
    """Per-OS user data folder. Runs the branch that matches the OS the tests run on (Windows CI / Linux)."""
    from motionprint import config
    for k in ("MOTIONPRINT_HOME", "MOTIONPRINT_PORTABLE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    if os.name == "nt":
        monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
        assert config.user_data_root() == tmp_path / "Roaming" / "MotionPrint"
        d = config.data_dir()
        assert d == tmp_path / "Roaming" / "MotionPrint"
    else:
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
        assert config.user_data_root() == tmp_path / "xdg" / "motionprint"
        monkeypatch.delenv("XDG_DATA_HOME")
        assert config.user_data_root() == tmp_path / ".local" / "share" / "motionprint"
        # legacy v1.0 folder is copied, not moved
        (tmp_path / ".motionprint").mkdir(); (tmp_path / ".motionprint" / "motionprint.db").write_text("x")
        d = config.data_dir()
        assert (d / "motionprint.db").read_text() == "x" and (tmp_path / ".motionprint" / "motionprint.db").exists()
    assert (d / "backups").is_dir() and (d / "exports").is_dir() and (d / "logs").is_dir()
    # these two work on every OS
    monkeypatch.setenv("MOTIONPRINT_PORTABLE", "1")
    assert config.user_data_root().name == "data"
    monkeypatch.setenv("MOTIONPRINT_HOME", str(tmp_path / "h"))
    assert config.user_data_root() == tmp_path / "h"


def test_db_migration_v1_to_v2(tmp_path):
    from motionprint.db import Database, SCHEMA
    p = tmp_path / "old" / "motionprint.db"; p.parent.mkdir()
    con = sqlite3.connect(p); con.executescript(SCHEMA)
    con.execute("INSERT INTO documents(uid,path,filename,page_count,imported_at) VALUES('u','/a.pdf','a.pdf',5,'2026-01-01')")
    con.execute("PRAGMA user_version=1"); con.commit(); con.close()
    db = Database(p)
    assert db.scalar("PRAGMA user_version") == 2
    assert db.scalar("SELECT filename FROM documents") == "a.pdf"
    cols = [r[1] for r in db.query("PRAGMA table_info(print_jobs)")]
    assert "backend" in cols and "spooler_state" in cols
    assert any("pre_migration_v1_to_v2" in b.name for b in db.list_backups())
    assert Database(p).scalar("PRAGMA user_version") == 2                   # idempotent
    con = sqlite3.connect(p); con.execute("PRAGMA user_version=99"); con.commit(); con.close()
    with pytest.raises(RuntimeError):
        Database(p)


