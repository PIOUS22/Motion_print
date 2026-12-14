from __future__ import annotations
import csv
import datetime as dt
import json

import pymupdf as fitz

from .config import APP_NAME, resource_path

JOB_SQL = """
SELECT j.id, j.doc_id, j.doc_name, j.printer_name, j.mode, j.label, j.status, j.copies, j.duplex_mode, j.attempts,
       j.total_pages, j.total_units, j.created_at, j.started_at, j.finished_at, j.selection_spec, j.batch_id, j.book_id,
       j.confidence, j.error,
       SUM(CASE WHEN ps.status='printed' THEN 1 ELSE 0 END) n_printed,
       SUM(CASE WHEN ps.status='failed' THEN 1 ELSE 0 END) n_failed,
       SUM(CASE WHEN ps.status='cancelled' THEN 1 ELSE 0 END) n_cancelled,
       SUM(CASE WHEN ps.status='unverified' THEN 1 ELSE 0 END) n_unverified,
       SUM(CASE WHEN ps.status IN ('printing','submitted') THEN 1 ELSE 0 END) n_inflight
FROM print_jobs j
LEFT JOIN job_pages jp ON jp.job_id=j.id
LEFT JOIN page_status ps ON ps.doc_id=j.doc_id AND ps.page_no=jp.page_no
{where} GROUP BY j.id ORDER BY j.id DESC"""


def job_rows(db, where="", params=()):
    return db.query(JOB_SQL.format(where=("WHERE " + where) if where else ""), params)


class ReportGenerator:
    def __init__(self, db):
        self.db = db

    def build(self, kind: str, d_from: str, d_to: str):
        """kind: daily | weekly | monthly | document. Dates are ISO yyyy-mm-dd (inclusive)."""
        rows = job_rows(self.db, "date(j.created_at) BETWEEN ? AND ?", (d_from, d_to))
        if kind == "document":
            return self._by_doc(d_from, d_to, rows)
        keyf = {"daily": lambda d: d[:10],
                "weekly": lambda d: "%d-W%02d" % dt.date.fromisoformat(d[:10]).isocalendar()[:2],
                "monthly": lambda d: d[:7]}[kind]
        agg: dict[str, list] = {}
        for r in rows:
            a = agg.setdefault(keyf(r["created_at"]), [0, 0, 0, 0, 0, 0])
            a[0] += 1
            a[1] += r["total_pages"] or 0
            a[2] += r["n_printed"] or 0
            a[3] += r["n_unverified"] or 0
            a[4] += r["n_failed"] or 0
            a[5] += r["n_cancelled"] or 0
        headers = [kind.capitalize() if kind != "daily" else "Day", "Jobs", "Pages submitted", "Confirmed printed",
                   "Unverified", "Failed", "Cancelled"]
        body = [[k, *v] for k, v in sorted(agg.items())]
        return f"{kind.capitalize()} print report ({d_from} to {d_to})", headers, body

    def _by_doc(self, d_from, d_to, rows):
        headers = ["Document", "Doc pages", "Jobs", "Pages submitted", "Confirmed printed", "Unverified", "Failed",
                   "Cancelled", "Pending (now)", "Last job"]
        agg: dict = {}
        for r in rows:
            a = agg.setdefault(r["doc_id"], [r["doc_name"], 0, 0, 0, 0, 0, 0, r["created_at"]])
            a[1] += 1
            a[2] += r["total_pages"] or 0
            a[3] += r["n_printed"] or 0
            a[4] += r["n_unverified"] or 0
            a[5] += r["n_failed"] or 0
            a[6] += r["n_cancelled"] or 0
            a[7] = max(a[7], r["created_at"])
        body = []
        for did, a in agg.items():
            d = self.db.one("SELECT page_count FROM documents WHERE id=?", (did,))
            pend = self.db.scalar("SELECT COUNT(*) FROM page_status WHERE doc_id=? AND status='pending'", (did,), 0)
            body.append([a[0], d["page_count"] if d else "", a[1], a[2], a[3], a[4], a[5], a[6], pend, a[7]])
        return f"Document-wise print report ({d_from} to {d_to})", headers, body

    # ---- exports ----
    @staticmethod
    def to_csv(path, headers, rows):
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(headers)
            w.writerows(rows)

    @staticmethod
    def to_xlsx(path, title, headers, rows):
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill, Alignment
        wb = Workbook()
        ws = wb.active
        ws.title = "Report"
        ws.append([f"{APP_NAME} - {title}"])
        ws["A1"].font = Font(bold=True, size=14, color="0B1F4D")
        ws.append([])
        ws.append(headers)
        for c in ws[3]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="0A5BD6")
            c.alignment = Alignment(horizontal="center")
        for r in rows:
            ws.append(list(r))
        for i, col in enumerate(ws.columns, 1):
            ws.column_dimensions[col[0].column_letter].width = min(48, max(12, max(len(str(c.value or "")) for c in col) + 2))
        wb.save(path)

    @staticmethod
    def to_pdf(path, title, headers, rows):
        doc = fitz.open()
        W, H, M = 842, 595, 36                      # A4 landscape
        n = len(headers)
        colw = (W - 2 * M) / n
        font = "helv"

        def fit(text, width, size):
            text = str(text)
            while text and fitz.get_text_length(text, font, size) > width - 4:
                text = text[:-2]
            return text

        def new_page():
            p = doc.new_page(width=W, height=H)
            try:
                p.insert_image(fitz.Rect(M, 20, M + 90, 20 + 60), filename=str(resource_path("assets/logo.png")))
            except Exception:
                pass
            p.insert_text((M + 100, 42), f"{APP_NAME} - {title}", fontsize=14, fontname="hebo", color=(0.04, 0.12, 0.3))
            p.insert_text((M + 100, 58), f"Generated {dt.datetime.now():%Y-%m-%d %H:%M}", fontsize=8, fontname=font, color=(.4, .4, .4))
            y = 96
            p.draw_rect(fitz.Rect(M, y - 12, W - M, y + 4), color=None, fill=(0.04, 0.36, 0.84))
            for i, h in enumerate(headers):
                p.insert_text((M + i * colw + 3, y), fit(h, colw, 8), fontsize=8, fontname="hebo", color=(1, 1, 1))
            return p, y + 18

        page, y = new_page()
        for ri, r in enumerate(rows):
            if y > H - M:
                page, y = new_page()
            if ri % 2:
                page.draw_rect(fitz.Rect(M, y - 9, W - M, y + 4), color=None, fill=(0.95, 0.96, 0.98))
            for i, v in enumerate(r):
                page.insert_text((M + i * colw + 3, y), fit(v, colw, 8), fontsize=8, fontname=font)
            y += 14
        if not rows:
            page.insert_text((M, y), "No data for this period.", fontsize=10, fontname=font)
        doc.save(path)
        doc.close()
