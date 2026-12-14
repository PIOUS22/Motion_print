from __future__ import annotations
import math
import pymupdf as fitz
from .layout import MM


def spine_width_mm(sheet_count: int, paper_thickness_mm: float, cover_thickness_mm: float = 0.0,
                   folded: bool = False) -> float:
    """Spine = sheets x paper thickness (+ both covers). For folded signatures every sheet is two leaves thick."""
    width = sheet_count * paper_thickness_mm * (2 if folded else 1) + 2 * cover_thickness_mm
    return round(width, 2)


def sheets_for_pages(page_count: int, folded: bool) -> int:
    return math.ceil(page_count / (4 if folded else 2))


def make_cover_spread(src_path: str, out_path: str, front_page: int, back_page: int, spine_mm: float,
                      trim_w_mm: float, trim_h_mm: float, bleed_mm: float = 3.0, binding: str = "left"):
    src = fitz.open(src_path)
    W = (2 * trim_w_mm + spine_mm + 2 * bleed_mm) * MM
    H = (trim_h_mm + 2 * bleed_mm) * MM
    doc = fitz.open()
    page = doc.new_page(width=W, height=H)
    b, tw, sp = bleed_mm * MM, trim_w_mm * MM, spine_mm * MM
    left = fitz.Rect(0, 0, b + tw, H)
    right = fitz.Rect(b + tw + sp, 0, W, H)
    if binding == "right":
        left, right = right, left
    for rect, pno in ((left, back_page), (right, front_page)):
        if pno:
            page.show_pdf_page(rect, src, pno - 1)
    for x in (b + tw, b + tw + sp):           # spine fold guides
        page.draw_line((x, 0), (x, 8), color=(0, 0, 0), width=0.4)
        page.draw_line((x, H - 8), (x, H), color=(0, 0, 0), width=0.4)
    doc.save(out_path)
    doc.close()
    src.close()
