def overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    # Half-open route segments [start, end)
    return a_start < b_end and b_start < a_end

def test_adjacent_segments_do_not_overlap():
    assert not overlaps(1, 4, 4, 7)

def test_intersecting_segments_overlap():
    assert overlaps(1, 5, 3, 7)

def test_disjoint_segments_do_not_overlap():
    assert not overlaps(1, 2, 4, 6)
