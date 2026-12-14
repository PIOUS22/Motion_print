"""Booklet / signature / n-up imposition (pure Python, no PDF library needed)."""
from __future__ import annotations
from collections import Counter
from dataclasses import dataclass, field


@dataclass
class Side:
    """One printed side of a physical sheet."""
    seq: int                 # print order (1-based)
    sheet_no: int            # physical sheet number (1-based, across the whole book)
    side: str                # 'front' | 'back'
    signature: int           # signature number (1-based)
    sig_sheet: int           # sheet number inside the signature
    slots: list = field(default_factory=list)      # original PDF page numbers (None = blank), in slot order
    book_pos: list = field(default_factory=list)   # position in the imposed book sequence (1-based)

    @property
    def left(self):
        return self.slots[0]

    @property
    def right(self):
        return self.slots[1] if len(self.slots) > 1 else None

    @property
    def pages(self):
        return [p for p in self.slots if p is not None]


def pad4(n: int) -> int:
    return (n + 3) // 4 * 4


def booklet_sheet_pairs(n: int, binding: str = "left"):
    """n = pages in the signature (multiple of 4). Returns, per sheet, ((front_L, front_R), (back_L, back_R))
    with 1-based local page numbers. n=8 left binding -> (8,1)/(2,7) and (6,3)/(4,5)."""
    if n % 4:
        raise ValueError("Signature size must be a multiple of 4")
    out = []
    for i in range(n // 4):
        front = (n - 2 * i, 2 * i + 1)
        back = (2 * i + 2, n - 2 * i - 1)
        if binding == "right":                      # right-to-left books: mirror both sides
            front, back = front[::-1], back[::-1]
        out.append((front, back))
    return out


def insert_blanks(pages, after) -> list:
    """Insert a blank (None) after each original page number in `after` (0 = before the first page)."""
    after = set(after or [])
    out = [None] if 0 in after else []
    for p in pages:
        out.append(p)
        if p in after:
            out.append(None)
    return out


def impose_booklet(pages, signature_size: int = 0, binding: str = "left", pad_signature: bool = False) -> list[Side]:
    pages = list(pages)
    if signature_size and (signature_size < 4 or signature_size % 4):
        raise ValueError("Signature size must be 4 or a larger multiple of 4")
    if not pages:
        return []
    chunks = ([pages[i:i + signature_size] for i in range(0, len(pages), signature_size)]
              if signature_size else [pages])
    sides: list[Side] = []
    seq = sheet_no = offset = 0
    for sig, chunk in enumerate(chunks, 1):
        n = signature_size if (pad_signature and signature_size) else pad4(len(chunk))
        local = chunk + [None] * (n - len(chunk))
        for sh, (front, back) in enumerate(booklet_sheet_pairs(n, binding), 1):
            sheet_no += 1
            for name, (l, r) in (("front", front), ("back", back)):
                seq += 1
                sides.append(Side(seq, sheet_no, name, sig, sh, [local[l - 1], local[r - 1]],
                                  [offset + l, offset + r]))
        offset += n
    return sides


def impose_nup(pages, per_side: int = 1, duplex: bool = False) -> list[Side]:
    pages = list(pages)
    out: list[Side] = []
    for i in range(0, len(pages), per_side):
        grp = pages[i:i + per_side]
        grp += [None] * (per_side - len(grp))
        idx = len(out)
        side = ("front" if idx % 2 == 0 else "back") if duplex else "front"
        sheet = idx // 2 + 1 if duplex else idx + 1
        out.append(Side(idx + 1, sheet, side, 1, sheet, grp, list(range(i + 1, i + per_side + 1))))
    return out


def verify(sides: list[Side], pages) -> list[str]:
    """Check an imposed booklet. Returns a list of problems (empty = OK)."""
    problems: list[str] = []
    expected = Counter(p for p in pages if p is not None)
    got = Counter(p for s in sides for p in s.slots if p is not None)
    for p in sorted(set(expected) | set(got)):
        if expected[p] != got[p]:
            problems.append(f"Page {p}: expected {expected[p]}x, imposed {got[p]}x")
    by_sheet: dict[int, dict[str, Side]] = {}
    for s in sides:
        by_sheet.setdefault(s.sheet_no, {})[s.side] = s
    for no, d in by_sheet.items():
        if set(d) != {"front", "back"}:
            problems.append(f"Sheet {no} is missing a side")
            continue
        f, b = d["front"], d["back"]
        if f.signature != b.signature:
            problems.append(f"Sheet {no}: front/back belong to different signatures")
        if sum(f.book_pos) != sum(b.book_pos):
            problems.append(f"Sheet {no}: front/back position sums differ")
        pos = sorted(f.book_pos + b.book_pos)
        if pos[1] - pos[0] != 1 or pos[3] - pos[2] != 1:
            problems.append(f"Sheet {no}: pages are not two facing leaves")
    return problems


def summarize(sides: list[Side], real_pages: int) -> dict:
    positions = sum(len(s.slots) for s in sides)
    return {
        "pages": real_pages, "positions": positions, "blanks": positions - real_pages,
        "sheets": len({s.sheet_no for s in sides}), "sides": len(sides),
        "signatures": len({s.signature for s in sides}),
    }
