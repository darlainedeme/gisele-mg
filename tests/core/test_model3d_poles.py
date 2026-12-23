"""10.2.2: bill counts remain exact, even with too few candidate nodes."""

from collections import Counter

import pytest
from shapely.geometry import LineString, Point

from gisele.core.model3d_poles import place_poles


@pytest.mark.parametrize(
    "coords",
    [
        [[(0, 0), (100, 0)]],
        [[(0, 0), (50, 0), (100, 0)], [(50, 0), (50, 70)]],
        [[(0, 0), (17, 0)], [(17, 0), (17, 43)], [(17, 43), (100, 43)]],
    ],
)
def test_bill_and_distance(coords):
    lines = [(i, LineString(c)) for i, c in enumerate(coords)]
    counts = {"terminal": 2, "junction": 3, "angle": 1, "drop": 2, "intermediate": 7}
    bill = {f"poles_{k}": v for k, v in counts.items()} | {"poles_total": 15, "mv_poles": 3.7}
    mv = LineString([(0, 0), (0, 200)])
    result = place_poles(bill, lines, [LineString([(50, 0), (50, -10)])], mv, 20)
    assert Counter(k for _, _, k in result["points"] if k != "mv") == counts
    assert sum(k == "mv" for _, _, k in result["points"]) == 4
    for x, y, k in result["points"]:
        assert (
            min(
                Point(x, y).distance(line_part)
                for line_part in ([mv] if k == "mv" else [v for _, v in lines])
            )
            < 1
        )
    assert (
        place_poles(bill, lines, [], mv, 20, mode="underground")["note"]
        == "an underground network has no poles"
    )
