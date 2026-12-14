from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict, fields

PAPERS_MM = {"A3": (297, 420), "A4": (210, 297), "A5": (148, 210), "A6": (105, 148),
             "Letter": (215.9, 279.4), "Legal": (215.9, 355.6), "Tabloid": (279.4, 431.8)}
# a book of this trim size is printed 2-up on a sheet of this size (landscape)
BOOK_TO_SHEET = {"A6": "A5", "A5": "A4", "A4": "A3", "Letter": "Tabloid"}
BOOK_SIZES = ["A4", "A5", "A6", "Letter", "Custom"]


class _Json:
    def to_json(self) -> str:
        return json.dumps(asdict(self))

    @classmethod
    def from_json(cls, s):
        d = json.loads(s) if isinstance(s, str) else dict(s)
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})


@dataclass
class LayoutSettings(_Json):
    kind: str = "normal"          # normal | book
    paper: str = "A4"             # name in PAPERS_MM or "Custom"
    paper_w_mm: float = 210.0     # portrait dimensions used when paper == "Custom"
    paper_h_mm: float = 297.0
    orientation: str = "portrait"
    pages_per_side: int = 1       # normal mode n-up: 1 / 2 / 4 / 8 (booklet is always 2 per side)
    inner_mm: float = 0.0         # gutter (booklet: next to spine; n-up: gap between cells)
    outer_mm: float = 0.0
    top_mm: float = 0.0
    bottom_mm: float = 0.0
    scale_mode: str = "fit"       # fit | actual | custom
    scale_pct: float = 100.0
    rotate_back_180: bool = False

    def sheet_size_mm(self) -> tuple[float, float]:
        w, h = PAPERS_MM.get(self.paper, (self.paper_w_mm, self.paper_h_mm))
        w, h = min(w, h), max(w, h)
        return (h, w) if self.orientation == "landscape" else (w, h)


@dataclass
class BookSettings(LayoutSettings):
    kind: str = "book"
    orientation: str = "landscape"
    outer_mm: float = 5.0
    top_mm: float = 5.0
    bottom_mm: float = 5.0
    book_size: str = "A5"
    binding: str = "left"         # left | right
    signature_size: int = 0       # 0 = one single stack; else 4/8/16/24/32/custom (multiple of 4)
    pad_to_signature: bool = False
    flip_edge: str = "short"      # duplex flip edge as the printer driver names it
    duplex_mode: str = "auto"     # auto | manual
    cover_front: int = 0          # leading PDF pages that are cover pages (printed separately)
    cover_back: int = 0
    blank_after: list = field(default_factory=list)   # insert a blank after these original pages (0 = before page 1)
    copies: int = 1
