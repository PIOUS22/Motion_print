from __future__ import annotations
import re


def _num(tok: str, max_page: int) -> int:
    return max_page if tok in ("end", "last") else int(tok)


def parse_spec(spec: str, max_page: int) -> list[int]:
    """Parse '1-500, 650-1000, 1500-end' into an ordered page list.
    Descending ranges ('10-7') and repeats are allowed (custom page sequence)."""
    s = (spec or "").strip().lower()
    if s in ("", "all", "*"):
        return list(range(1, max_page + 1))
    s = re.sub(r"\s*([-\u2013\u2014:])\s*", "-", s)
    out: list[int] = []
    for tok in re.split(r"[,;\s]+", s):
        if not tok:
            continue
        m = re.fullmatch(r"(\d+|end|last)?-(\d+|end|last)?", tok)
        if m and (m.group(1) or m.group(2)):
            a = _num(m.group(1) or "1", max_page)
            b = _num(m.group(2) or "end", max_page)
            for v in (a, b):
                if not 1 <= v <= max_page:
                    raise ValueError(f"Page {v} is outside 1-{max_page} (in '{tok}').")
            out.extend(range(a, b + 1) if a <= b else range(a, b - 1, -1))
        elif re.fullmatch(r"\d+|end|last", tok):
            v = _num(tok, max_page)
            if not 1 <= v <= max_page:
                raise ValueError(f"Page {v} is outside 1-{max_page}.")
            out.append(v)
        else:
            raise ValueError(f"Cannot understand '{tok}'. Use e.g. 1-500, 650-1000, 1500-end")
    return out


def apply_order(pages: list[int], mode: str) -> list[int]:
    """mode: all | odd | even | reverse | odd_reverse | even_reverse"""
    if "odd" in mode:
        pages = [p for p in pages if p % 2 == 1]
    elif "even" in mode:
        pages = [p for p in pages if p % 2 == 0]
    if "reverse" in mode:
        pages = pages[::-1]
    return pages


def compress(pages) -> list[tuple[int, int]]:
    ps = sorted(set(pages))
    out: list[tuple[int, int]] = []
    for p in ps:
        if out and p == out[-1][1] + 1:
            out[-1] = (out[-1][0], p)
        else:
            out.append((p, p))
    return out


def format_ranges(pages, dash: str = "\u2013", limit: int = 0) -> str:
    parts = [f"{a}" if a == b else f"{a}{dash}{b}" for a, b in compress(pages)]
    if limit and len(parts) > limit:
        parts = parts[:limit] + [f"\u2026(+{len(parts) - limit} more)"]
    return ", ".join(parts)
