import os, sys, pathlib
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import pytest
import pymupdf as fitz


def make_pdf(path, pages, with_toc=True):
    doc = fitz.open()
    for i in range(1, pages + 1):
        p = doc.new_page(width=420, height=595)          # A5
        p.insert_text((60, 300), f"PAGE {i}", fontsize=40)
    if with_toc and pages >= 10:
        doc.set_toc([[1, "Chapter One", 1], [2, "Section 1.1", 3], [1, "Chapter Two", 6]])
    doc.save(str(path))
    doc.close()
    return str(path)


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def ctx(tmp_path, qapp):
    from motionprint.context import AppContext
    c = AppContext(tmp_path / "data")
    c.init_qt()
    yield c
    c.shutdown()


def wait_for(qapp, cond, timeout=30):
    import time
    t = time.time()
    while time.time() - t < timeout:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False
