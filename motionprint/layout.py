"""Turns an imposed side into a real PDF page (used for preview, printing and export - one code path)."""
from __future__ import annotations
import pymupdf as fitz

from .models import LayoutSettings

MM = 72.0 / 25.4


def sheet_size_pt(ls: LayoutSettings):
    w, h = ls.sheet_size_mm()
    return w * MM, h * MM


def grid_for(n: int, landscape: bool):
    table = {1: (1, 1), 2: (2, 1), 4: (2, 2), 8: (4, 2)}
    cols, rows = table.get(n, (1, 1))
    return (cols, rows) if landscape else (rows, cols)


def slot_rects(ls: LayoutSettings):
    W, H = sheet_size_pt(ls)
    t, b, o, i = ls.top_mm * MM, ls.bottom_mm * MM, ls.outer_mm * MM, ls.inner_mm * MM
    if ls.kind == "book":
        mid = W / 2
        return [fitz.Rect(o, t, mid - i, H - b), fitz.Rect(mid + i, t, W - o, H - b)]
    cols, rows = grid_for(ls.pages_per_side, W > H)
    cw = (W - 2 * o - i * (cols - 1)) / cols
    ch = (H - t - b - i * (rows - 1)) / rows
    return [fitz.Rect(o + c * (cw + i), t + r * (ch + i), o + c * (cw + i) + cw, t + r * (ch + i) + ch)
            for r in range(rows) for c in range(cols)]


def target_rect(cell: fitz.Rect, pw: float, ph: float, ls: LayoutSettings) -> fitz.Rect:
    fit = min(cell.width / pw, cell.height / ph)
    if ls.scale_mode == "actual":
        f = min(1.0, fit)
    elif ls.scale_mode == "custom":
        f = min(max(ls.scale_pct, 1.0) / 100.0, fit)
    else:
        f = fit
    w, h = pw * f, ph * f
    cx, cy = (cell.x0 + cell.x1) / 2, (cell.y0 + cell.y1) / 2
    return fitz.Rect(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def render_side(out: fitz.Document, src: fitz.Document, slots, ls: LayoutSettings, rotate180: bool = False):
    W, H = sheet_size_pt(ls)
    page = out.new_page(width=W, height=H)
    for rect, pn in zip(slot_rects(ls), slots):
        if pn is None:
            continue
        r = src[pn - 1].rect
        page.show_pdf_page(target_rect(rect, r.width, r.height, ls), src, pn - 1)
    if rotate180:
        page.set_rotation(180)
    return page


def export_imposed_pdf(src_path: str, units, ls: LayoutSettings, out_path: str, progress=None):
    """units: iterable of objects with .slots (and optional .rotate180)."""
    src = fitz.open(src_path)
    out = fitz.open()
    units = list(units)
    for i, u in enumerate(units):
        render_side(out, src, u.slots, ls, getattr(u, "rotate180", False))
        if progress and i % 25 == 0:
            progress(i + 1, len(units))
    out.save(out_path, garbage=3, deflate=True)
    out.close()
    src.close()
