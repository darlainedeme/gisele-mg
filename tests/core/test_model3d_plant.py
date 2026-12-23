"""10.2.3: dimensioned drawing conventions, in metres."""

import pytest
from shapely.geometry import Point, box, shape

from gisele.core.model3d_plant import draw_plant


@pytest.mark.parametrize(("battery", "count"), [(0, 0), (400, 1), (600, 2)])
@pytest.mark.parametrize(
    ("generator", "dimensions"), [(0, None), (80, (4, 3, 3)), (81, (6, 4, 3.5))]
)
def test_dimensions(battery, count, generator, dimensions):
    plot = box(-200, -200, 200, 200)
    p = draw_plant(100, 7, 1.5, battery, generator, plot, Point(0, 0))
    field = shape(p["field"])
    assert field.area == pytest.approx(1050, rel=0.01)
    assert plot.covers(field)
    assert sum(b["kind"] == "battery" for b in p["boxes"]) == count
    houses = [b for b in p["boxes"] if b["kind"] == "generator"]
    assert len(houses) == (0 if dimensions is None else 1)
    if dimensions:
        assert shape(houses[0]["polygon"]).area == pytest.approx(dimensions[0] * dimensions[1])
        assert houses[0]["height_m"] == dimensions[2]
    for row in p["rows"]:
        c = row["coordinates"]
        assert c[0][1] == c[1][1] and c[0][0] < c[1][0]


def test_small_and_manual_plot():
    p = draw_plant(100, 7, 1.5, 0, 0, box(-5, -5, 5, 5), Point(0, 0))
    assert shape(p["field"]).area < 1050 and "shrunk" in p["note"]
    assert draw_plant(1, 7, 1.5, 0, 0, None, Point(0, 0))["available"]
