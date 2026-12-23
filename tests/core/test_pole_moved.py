"""A moved pole is stored and snapshotted (9.4a), and block 7 alone reads it (9.4b)."""

from __future__ import annotations

from typing import Any

import shapely

from gisele.core import edits
from gisele.core.features import Feature, content, for_block
from gisele.core.geometry import utm_epsg

LON, LAT = 33.0, -20.0
SITE = shapely.box(LON - 0.01, LAT - 0.01, LON + 0.01, LAT + 0.01)
CRS = f"EPSG:{utm_epsg(LON, LAT)}"
TO = {"type": "Point", "coordinates": [LON + 0.0002, LAT]}


def _check(geometry: Any = TO, properties: Any = None) -> Any:
    props = {"from": [LON, LAT]} if properties is None else properties
    return edits.check("pole_moved", geometry, props, "ana", SITE, CRS)


def _fields(problems: list[edits.Problem]) -> list[str]:
    return [p.field for p in problems]


def test_a_moved_pole_is_a_point_with_where_it_came_from() -> None:
    out, problems = _check()
    assert problems == []
    assert out["kind"] == "pole_moved"
    assert out["geometry"]["type"] == "Point"
    assert out["properties"] == {"from": [LON, LAT]}


def test_the_new_place_is_a_point_within_reach() -> None:
    line = shapely.geometry.mapping(shapely.LineString([(LON, LAT), (LON + 0.001, LAT)]))
    assert _fields(_check(line)[1]) == ["geometry"]
    far = {"type": "Point", "coordinates": [LON + 0.03, LAT]}
    assert _fields(_check(far)[1]) == ["geometry"]


def test_where_it_came_from_is_required_valid_within_reach_and_not_the_same_place() -> None:
    for bad in ({}, {"from": "here"}, {"from": [LON]}, {"from": [LON, "x"]}, {"from": [True, LAT]}):
        assert _fields(_check(properties=bad)[1]) == ["properties.from"], bad
    assert _fields(_check(properties={"from": [LON + 0.03, LAT]})[1]) == ["properties.from"]
    same = _check(properties={"from": TO["coordinates"]})[1]
    assert _fields(same) == ["properties.from"] and "same place" in same[0].message
    assert _fields(_check(properties={"from": [LON, LAT], "pole": 3})[1]) == ["properties.pole"]


def test_block7_alone_reads_a_moved_pole() -> None:
    f = Feature(id="p1", kind="pole_moved", geometry=TO, properties={"from": [LON, LAT]})
    for block in ("block2", "block5"):
        assert for_block([f], block) == ()
    assert for_block([f], "block7") == (f,)
    # it is in the run's snapshot content, like every stored edit
    assert content([f]) != content([])
