import pymupdf as fitz
from conftest import make_pdf, wait_for
from motionprint.config import VIRTUAL_PRINTER


def test_ui_smoke(ctx, qapp, tmp_path):
    from motionprint.ui.main_window import MainWindow, NAV
    did, _ = ctx.docs.import_pdf(make_pdf(tmp_path / "ui.pdf", 60))
    win = MainWindow(ctx, None)
    win.show()
    win.go("reload_docs")
    for k, _ in NAV:                                   # every screen renders without errors
        win.go(k); qapp.processEvents(); win.refresh_current()
    # normal print through the UI widgets -> PDF "printer"
    nv = win.views["normal"]
    nv.printer.setCurrentText(VIRTUAL_PRINTER); nv.doc.select(did); nv.spec.setText("1-12"); nv.paper.setCurrentText("A5")
    nv.update_summary()
    assert "12" in nv.summary.text()
    ls, pr, copies, dup = nv.settings()
    jid = ctx.controller.submit_normal(did, nv.selected_pages(), ls, pr, copies, dup, silent=True)
    assert wait_for(qapp, lambda: ctx.db.one("SELECT status FROM print_jobs WHERE id=?", (jid,))["status"] == "completed")
    # book plan via the UI
    bv = win.views["book"]
    bv.doc.select(did); bv.sig.setCurrentIndex(bv.sig.findData(8)); bv.generate()
    assert bv.book_id and bv.sigs.rowCount() == 8
    bv.pv_sheet.setValue(2); bv.pv_side.setCurrentIndex(1); bv.render_preview()
    assert bv.preview.img is not None and "Right: PDF page" in bv.cap.text()
    # tracker grid
    tv = win.views["tracker"]; tv.doc.select(did); tv.refresh()
    tv.grid.select_range(1, 5); assert tv.grid.selected_pages() == [1, 2, 3, 4, 5]
    tv.grid.grab()                                      # paint
    win.views["reports"].generate()
    win.views["history"].refresh()
    assert win.views["history"].table.rowCount() == 1
    win.timer.stop()
