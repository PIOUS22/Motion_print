"""`motionprint --selftest` : verifies an installation on the machine it runs on (any distro / Windows).
Use it after installing a package; paste the report when asking for support. It never touches your real data."""
from __future__ import annotations
import json
import os
import platform
import shutil
import sqlite3
import sys
import tempfile
import time

from . import config


def _os_name():
    if sys.platform.startswith("linux"):
        try:
            d = dict(l.strip().split("=", 1) for l in open("/etc/os-release") if "=" in l)
            return d.get("PRETTY_NAME", "").strip('"') or "Linux"
        except OSError:
            return "Linux"
    return f"{platform.system()} {platform.release()} ({platform.version()})"


def run(print_test: str | None = None, as_json: bool = False, output: str | None = None) -> int:
    global _OUT
    _OUT = output
    results: list[tuple[str, str, str]] = []

    def rec(name, status, detail=""):
        results.append((name, status, detail))

    tmp = tempfile.mkdtemp(prefix="motionprint_selftest_")
    os.environ["MOTIONPRINT_HOME"] = tmp
    try:
        import pymupdf, PySide6
        from PySide6 import QtCore
        rec("system", "INFO", f"{_os_name()} | {platform.machine()} | Python {platform.python_version()} | frozen={config.is_frozen()}")
        rec("libraries", "INFO", f"Motion Print {config.APP_VERSION} | PySide6 {PySide6.__version__} (Qt {QtCore.qVersion()}) | "
                                 f"PyMuPDF {pymupdf.VersionBind} | SQLite {sqlite3.sqlite_version}")
        if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            rec("display", "INFO", "No display found: using Qt 'offscreen' (normal on servers / containers)")
        else:
            rec("display", "INFO", os.environ.get("XDG_SESSION_TYPE", "desktop session"))
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance() or QApplication([])
        rec("qt-gui", "PASS", f"Qt platform plugin: {app.platformName()}")
    except Exception as e:
        rec("qt-gui", "FAIL", f"{type(e).__name__}: {e}")
        return _report(results, as_json, tmp)

    try:
        d = config.data_dir()
        probe = d / ".write_test"; probe.write_text("ok"); probe.unlink()
        rec("data-dir", "PASS", f"{config.user_data_root()} (writable; real user data is not touched by this test)")
    except Exception as e:
        rec("data-dir", "FAIL", str(e))

    try:
        from .context import AppContext
        ctx = AppContext(tmp)
        ctx.init_qt()
        ok = ctx.db.integrity_ok() and ctx.db.scalar("PRAGMA user_version") >= 2
        bk = ctx.db.backup("selftest")
        rec("database", "PASS" if ok and bk.exists() else "FAIL", f"schema v{ctx.db.scalar('PRAGMA user_version')}, integrity ok, backup ok")
    except Exception as e:
        rec("database", "FAIL", f"{type(e).__name__}: {e}")
        return _report(results, as_json, tmp)

    try:
        from .imposition import impose_booklet, verify
        bad = 0
        for n in (1, 5, 8, 101, 5000):
            for sig in (0, 16):
                for b in ("left", "right"):
                    pg = list(range(1, n + 1))
                    bad += len(verify(impose_booklet(pg, sig, b), pg))
        eight = [(s.left, s.right) for s in impose_booklet(range(1, 9))]
        rec("imposition", "PASS" if bad == 0 and eight == [(8, 1), (2, 7), (6, 3), (4, 5)] else "FAIL", "8-page booklet = 8|1, 2|7, 6|3, 4|5; 20 verification runs")
    except Exception as e:
        rec("imposition", "FAIL", str(e))

    pdf = os.path.join(tmp, "selftest.pdf")
    try:
        doc = pymupdf.open()
        for i in range(1, 17):
            doc.new_page(width=420, height=595).insert_text((60, 300), f"PAGE {i}", fontsize=40)
        doc.save(pdf); doc.close()
        did, _ = ctx.docs.import_pdf(pdf)
        from .models import BookSettings
        from .layout import render_side
        plan = ctx.plans.create_plan(did, BookSettings())
        src, out = pymupdf.open(pdf), pymupdf.open()
        pix = render_side(out, src, [16, 1], BookSettings()).get_pixmap(dpi=50)
        rec("pdf-booklet", "PASS", f"{plan['sheets']} sheets planned & verified, imposed page rendered ({pix.width}x{pix.height})")
    except Exception as e:
        rec("pdf-booklet", "FAIL", f"{type(e).__name__}: {e}")
        return _report(results, as_json, tmp)

    be = ctx.backend
    try:
        if be.available:
            printers = be.list_printers()
            rec("print-backend", "PASS", f"{be.name} ({be.platform}); printers: " + (", ".join(f"{p['name']}[{p['level']}]" for p in printers) or "none installed"))
            if not printers:
                rec("printers", "WARN", "The print system works but no printer is installed")
        else:
            rec("print-backend", "WARN", f"{be.name}: {be.unavailable_reason}")
    except Exception as e:
        rec("print-backend", "FAIL", f"{type(e).__name__}: {e}")

    def job_test(label, printer, wait):
        from .models import LayoutSettings
        t0 = time.time()
        jid = ctx.controller.submit_normal(did, [1, 2], LayoutSettings(paper="A5"), printer, 1, "none", silent=True, label="selftest")
        states = []
        while time.time() - t0 < wait:
            app.processEvents()
            s = ctx.db.scalar("SELECT status FROM print_jobs WHERE id=?", (jid,))
            if not states or states[-1] != s:
                states.append(s)
            if s in ("completed", "failed", "cancelled"):
                break
            time.sleep(0.1)
        cnt = ctx.tracker.counts(did)
        safe = cnt["printed"] == 0
        done = states and states[-1] == "completed"
        rec(label, ("PASS" if done and safe else "WARN" if safe else "FAIL"),
            f"job states: {' -> '.join(states)}; pages unverified={cnt['unverified']} confirmed-printed={cnt['printed']} (must be 0)")
        ctx.tracker.set_status(did, [1, 2], "pending", source="user")

    try:
        from .config import VIRTUAL_PRINTER
        job_test("pdf-file-job", VIRTUAL_PRINTER, 30)
        if print_test:
            job_test(f"print-test:{print_test}", print_test, 120)
            rec("print-test-note", "INFO", "A 2-page job was sent to the printer. Check the paper, then judge whether the output is right.")
        else:
            rec("print-test", "INFO", "Run with --print-test \"PRINTER NAME\" to send a real 2-page test job and watch its states")
    except Exception as e:
        rec("print-job", "FAIL", f"{type(e).__name__}: {e}")
    try:
        ctx.shutdown()
    except Exception:
        pass
    return _report(results, as_json, tmp)


_OUT = None


def _emit(text):
    try:
        print(text)
    except Exception:
        pass                                  # windowed exe: no console
    if _OUT:
        with open(_OUT, "a", encoding="utf-8") as f:
            f.write(text + "\n")


def _report(results, as_json, tmp):
    shutil.rmtree(tmp, ignore_errors=True)
    if as_json:
        _emit(json.dumps([{"check": n, "status": s, "detail": d} for n, s, d in results], indent=2))
    else:
        _emit(f"\nMotion Print {config.APP_VERSION} self-test\n" + "=" * 60)
        for n, s, d in results:
            _emit(f"[{s:4}] {n:16} {d}")
        fails = sum(1 for _, s, _ in results if s == "FAIL")
        _emit("=" * 60 + f"\n{'ALL CHECKS PASSED' if not fails else str(fails) + ' CHECK(S) FAILED'}"
              + (f"   ({sum(1 for _, s, _ in results if s == 'WARN')} warning(s))" if any(s == 'WARN' for _, s, _ in results) else ""))
    return 1 if any(s == "FAIL" for _, s, _ in results) else 0
