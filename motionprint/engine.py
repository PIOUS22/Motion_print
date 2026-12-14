"""Print Engine worker: renders imposed sides and sends them to a Qt printer (Windows spooler / PDF file)."""
from __future__ import annotations
import os
import tempfile
import threading
from dataclasses import dataclass, field
from typing import Optional

import pymupdf as fitz
from PySide6.QtCore import QThread, Signal, QSizeF
from PySide6.QtGui import QImage, QPainter, QPageSize, QPageLayout
from PySide6.QtPrintSupport import QPrinter

from .layout import render_side
from .models import LayoutSettings


@dataclass
class UnitSpec:
    seq: int
    slots: list
    sheet_id: Optional[int] = None
    side: Optional[str] = None
    rotate180: bool = False

    @property
    def pages(self):
        return [p for p in self.slots if p is not None]


@dataclass
class JobSpec:
    job_id: int
    token: str
    doc_path: str
    units: list
    layout: LayoutSettings
    printer: str
    copies: int = 1
    duplex: str = "none"          # none | long | short
    dpi: int = 300
    output_file: Optional[str] = None
    backend: object = None            # PrintBackend; supports_file_submit -> vector-PDF route, else Qt route
    fit: bool = True


def make_printer(spec: JobSpec) -> QPrinter:
    pr = QPrinter(QPrinter.PrinterMode.HighResolution)
    if spec.output_file:
        pr.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        pr.setOutputFileName(spec.output_file)
    else:
        pr.setPrinterName(spec.printer)
    w, h = sorted(spec.layout.sheet_size_mm())
    pr.setPageSize(QPageSize(QSizeF(w, h), QPageSize.Unit.Millimeter))
    pr.setPageOrientation(QPageLayout.Orientation.Landscape if spec.layout.orientation == "landscape"
                          else QPageLayout.Orientation.Portrait)
    pr.setFullPage(True)
    pr.setDuplex({"long": QPrinter.DuplexMode.DuplexLongSide, "short": QPrinter.DuplexMode.DuplexShortSide}
                 .get(spec.duplex, QPrinter.DuplexMode.DuplexNone))
    pr.setCopyCount(max(1, spec.copies))
    pr.setCollateCopies(True)
    pr.setDocName(spec.token)
    return pr


class PrintWorker(QThread):
    progress = Signal(int, int, int)        # job_id, units rendered/sent, total
    finished_ok = Signal(int, int)          # job_id, spooler job id (0 = unknown). Whole job handed over (NOT physically printed)
    failed = Signal(int, str, int)          # job_id, message, failing unit index (-1 = unknown)
    cancelled = Signal(int)

    def __init__(self, spec: JobSpec):
        super().__init__()
        self.spec = spec
        self._go = threading.Event()
        self._go.set()
        self._cancel = False

    def pause(self):
        self._go.clear()

    def resume(self):
        self._go.set()

    def cancel(self):
        self._cancel = True
        self._go.set()

    @property
    def paused(self):
        return not self._go.is_set()

    def run(self):
        s = self.spec
        if s.output_file or (s.backend is not None and s.backend.supports_file_submit):
            self._run_pdf()
        else:
            self._run_qt()

    # ---- route 1: imposed vector PDF -> file (virtual printer) or CUPS
    def _run_pdf(self):
        s = self.spec
        idx, tmp = -1, None
        try:
            src = fitz.open(s.doc_path)
        except Exception as e:
            self.failed.emit(s.job_id, f"Cannot open the PDF: {e}", -1)
            return
        try:
            out = fitz.open()
            total = len(s.units)
            for idx, u in enumerate(s.units):
                self._go.wait()
                if self._cancel:
                    self.cancelled.emit(s.job_id)
                    return
                render_side(out, src, u.slots, s.layout, u.rotate180)
                self.progress.emit(s.job_id, idx + 1, total)
            self._go.wait()
            if self._cancel:
                self.cancelled.emit(s.job_id)
                return
            if s.output_file:
                out.save(s.output_file, garbage=3, deflate=True)
                self.finished_ok.emit(s.job_id, 0)
                return
            fd, tmp = tempfile.mkstemp(prefix="motionprint_", suffix=".pdf")
            os.close(fd)
            out.save(tmp, garbage=3, deflate=True)
            w, h = s.layout.sheet_size_mm()
            sid = s.backend.submit_file(s.printer, tmp, s.token, s.copies, s.duplex, w, h, s.fit)
            self.finished_ok.emit(s.job_id, int(sid or 0))
        except Exception as e:
            self.failed.emit(s.job_id, str(e) if e.__class__.__name__ == "BackendError" else f"{type(e).__name__}: {e}", -1 if idx < 0 or idx + 1 >= len(s.units) else idx)
        finally:
            src.close()
            if tmp and os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass

    # ---- route 2: Qt raster printing (Windows GDI spooler)
    def _run_qt(self):
        s = self.spec
        idx = -1
        printer = painter = None
        try:
            src = fitz.open(s.doc_path)
        except Exception as e:
            self.failed.emit(s.job_id, f"Cannot open the PDF: {e}", -1)
            return
        try:
            printer = make_printer(s)
            painter = QPainter()
            if not painter.begin(printer):
                self.failed.emit(s.job_id, "The printer refused the job. Is it online and installed correctly?", -1)
                return
            scratch = fitz.open()
            total = len(s.units)
            for idx, u in enumerate(s.units):
                self._go.wait()
                if self._cancel:
                    printer.abort()
                    painter.end()
                    self.cancelled.emit(s.job_id)
                    return
                if idx:
                    if not printer.newPage():
                        raise RuntimeError("The printer stopped accepting pages")
                page = render_side(scratch, src, u.slots, s.layout, u.rotate180)
                pix = page.get_pixmap(dpi=s.dpi, alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
                painter.drawImage(printer.paperRect(QPrinter.Unit.DevicePixel), img)
                scratch.delete_page(-1)
                self.progress.emit(s.job_id, idx + 1, total)
            painter.end()
            self.finished_ok.emit(s.job_id, 0)
        except Exception as e:
            try:
                if printer is not None:
                    printer.abort()
                if painter is not None and painter.isActive():
                    painter.end()
            except Exception:
                pass
            self.failed.emit(s.job_id, f"{type(e).__name__}: {e}", idx)
        finally:
            src.close()
