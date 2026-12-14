import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import pytest
from motionprint.imposition import impose_booklet, verify, insert_blanks, summarize, impose_nup
from motionprint.ranges import parse_spec, format_ranges, apply_order


def sheet_view(sides):
    return [(s.sheet_no, s.side, s.left, s.right) for s in sides]


def test_eight_page_booklet_matches_spec():
    sides = impose_booklet(range(1, 9))
    assert sheet_view(sides) == [(1, "front", 8, 1), (1, "back", 2, 7), (2, "front", 6, 3), (2, "back", 4, 5)]


def test_right_binding_is_mirrored():
    sides = impose_booklet(range(1, 9), binding="right")
    assert sheet_view(sides)[0] == (1, "front", 1, 8) and sheet_view(sides)[1] == (1, "back", 7, 2)


@pytest.mark.parametrize("n", [1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 17, 101, 1000, 5001])
@pytest.mark.parametrize("sig", [0, 4, 8, 16, 32])
@pytest.mark.parametrize("binding", ["left", "right"])
def test_verify_all_sizes(n, sig, binding):
    pages = list(range(1, n + 1))
    sides = impose_booklet(pages, sig, binding)
    assert verify(sides, pages) == []
    assert len(sides) % 2 == 0 and len(sides) // 2 * 4 >= n


def test_blank_padding_and_summary():
    sides = impose_booklet(range(1, 6))               # 5 pages -> 8 positions, 3 blanks
    s = summarize(sides, 5)
    assert (s["positions"], s["blanks"], s["sheets"]) == (8, 3, 2)
    assert sheet_view(sides)[0] == (1, "front", None, 1)


def test_signatures_split():
    sides = impose_booklet(range(1, 41), 16)          # 16 + 16 + 8
    assert sorted({s.signature for s in sides}) == [1, 2, 3]
    assert sum(1 for s in sides if s.signature == 3) == 4
    assert verify(sides, list(range(1, 41))) == []


def test_bad_signature_size():
    with pytest.raises(ValueError):
        impose_booklet(range(1, 9), 6)


def test_insert_blank_after_page():
    assert insert_blanks([1, 2, 3], [2]) == [1, 2, None, 3]
    assert insert_blanks([1, 2], [0]) == [None, 1, 2]


def test_nup_duplex():
    u = impose_nup(range(1, 6), 2, duplex=True)
    assert [x.slots for x in u] == [[1, 2], [3, 4], [5, None]]
    assert [(x.sheet_no, x.side) for x in u] == [(1, "front"), (1, "back"), (2, "front")]


def test_spec_parsing():
    assert parse_spec("1-3, 7, 10-8", 20) == [1, 2, 3, 7, 10, 9, 8]
    assert parse_spec("18-end", 20) == [18, 19, 20]
    assert len(parse_spec("", 5000)) == 5000
    assert format_ranges([1, 2, 3, 5, 9, 10]) == "1\u20133, 5, 9\u201310"
    assert apply_order([1, 2, 3, 4], "odd_reverse") == [3, 1]
    with pytest.raises(ValueError):
        parse_spec("1-99", 20)
    with pytest.raises(ValueError):
        parse_spec("abc", 20)
