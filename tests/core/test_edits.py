"""The checks on the map's edits: pure, so a block can run the same one on a stored edit in 9.2."""

from __future__ import annotations

from typing import Any

import shapely

from gisele.core import edits
from gisele.core.geometry import utm_epsg

LON, LAT = 33.0, -20.0
SITE = shapely.box(LON - 0.01, LAT - 0.01, LON + 0.01, LAT + 0.01)
CRS = f"EPSG:{utm_epsg(LON, LAT)}"


def _sq(lon: float, lat: float, d: float = 0.0001) -> dict[str, Any]:
    return shapely.geometry.mapping(shapely.box(lon - d, lat - d, lon + d, lat + d))


def _check(kind: str, geometry: Any, properties: Any = None, who: Any = "ana", ids: Any = None):
    return edits.check(kind, geometry, properties, who, SITE, CRS, ids)


def _fields(problems: list[edits.Problem]) -> list[str]:
    return [p.field for p in problems]


def test_every_kind_has_its_geometry_and_properties() -> None:
    assert set(edits.KINDS) == set(edits.PROPERTIES)
    assert edits.LAND_CLASSES == ("no_go_grid", "no_go_pv", "trees", "water", "mountain")


def test_a_valid_edit_comes_back_as_stored() -> None:
    out, problems = _check("land_class", _sq(LON, LAT), {"land_class": "trees"}, "  ana ")
    assert problems == []
    assert out["kind"] == "land_class" and out["who"] == "ana"
    assert out["properties"] == {"land_class": "trees"}
    assert shapely.geometry.shape(out["geometry"]).equals(shapely.geometry.shape(_sq(LON, LAT)))


def test_the_reach_is_one_kilometre_outside_the_polygon() -> None:
    # 0.009 degrees of longitude at 20 S is about 940 m, 0.0105 about 1.1 km
    assert _check("pv_area", _sq(LON + 0.01 + 0.0089, LAT, 0.00005))[1] == []
    assert _fields(_check("pv_area", _sq(LON + 0.01 + 0.0105, LAT, 0.00005))[1]) == ["geometry"]
    # a road that starts inside and runs out past the reach
    far_road = shapely.geometry.mapping(shapely.LineString([(LON, LAT), (LON + 0.03, LAT)]))
    assert _fields(_check("road", far_road, {"road_class": "track"})[1]) == ["geometry"]


def test_geometry_types_and_validity() -> None:
    pt = {"type": "Point", "coordinates": [LON, LAT]}
    for kind in edits.KINDS:
        if "Point" in edits.GEOMETRY[kind]:  # a moved pole (9.4a) is the one point kind
            continue
        assert "geometry" in _fields(_check(kind, pt)[1])
    bow = {
        "type": "Polygon",
        "coordinates": [
            [
                [LON, LAT],
                [LON + 0.001, LAT + 0.001],
                [LON + 0.001, LAT],
                [LON, LAT + 0.001],
                [LON, LAT],
            ]
        ],
    }
    p = _check("pv_area", bow)[1]
    assert _fields(p) == ["geometry"] and "not valid" in p[0].message
    assert _fields(_check("pv_area", None)[1]) == ["geometry"]
    assert _fields(_check("pv_area", {"type": "Polygon", "coordinates": "x"})[1]) == ["geometry"]


def test_building_added_defaults_and_choices() -> None:
    out, p = _check("building_added", _sq(LON, LAT))
    assert p == [] and out["properties"] == {"class": "residential", "subtype": "house"}
    out, p = _check("building_added", _sq(LON, LAT), {"class": "public", "households": 0})
    assert p == [] and out["properties"] == {
        "class": "public",
        "subtype": "school",
        "households": 0,
    }
    assert _fields(_check("building_added", _sq(LON, LAT), {"class": "castle"})[1]) == [
        "properties.class"
    ]
    assert _fields(
        _check("building_added", _sq(LON, LAT), {"class": "public", "subtype": "house"})[1]
    ) == ["properties.subtype"]
    for hh in (-1, 101, 2.5, True, "3"):
        assert _fields(_check("building_added", _sq(LON, LAT), {"households": hh})[1]) == [
            "properties.households"
        ]


def test_building_removed_names_a_building_of_the_site() -> None:
    ids = {"b1", "b2"}
    assert _check("building_removed", _sq(LON, LAT), {"building_id": "b1"}, ids=ids)[1] == []
    p = _check("building_removed", _sq(LON, LAT), {"building_id": "b9"}, ids=ids)[1]
    assert _fields(p) == ["properties.building_id"] and "b9" in p[0].message
    p = _check("building_removed", _sq(LON, LAT), {"building_id": "b1"}, ids=None)[1]
    assert _fields(p) == ["properties.building_id"] and "no run" in p[0].message
    assert _fields(_check("building_removed", _sq(LON, LAT), {}, ids=ids)[1]) == [
        "properties.building_id"
    ]


def test_road_and_land_class_vocabularies() -> None:
    line = shapely.geometry.mapping(shapely.LineString([(LON, LAT), (LON + 0.001, LAT)]))
    assert _check("road", line, {"road_class": "track"})[1] == []
    assert _fields(_check("road", line, {"road_class": "footway"})[1]) == ["properties.road_class"]
    assert _fields(_check("land_class", _sq(LON, LAT), {"land_class": "lava"})[1]) == [
        "properties.land_class"
    ]


def test_who_and_unknown_keys_and_kinds() -> None:
    assert _fields(_check("pv_area", _sq(LON, LAT), who=None)[1]) == ["who"]
    assert _fields(_check("pv_area", _sq(LON, LAT), who="   ")[1]) == ["who"]
    assert _fields(_check("pv_area", _sq(LON, LAT), who="x" * 65)[1]) == ["who"]
    assert _check("pv_area", _sq(LON, LAT), who="x" * 64)[1] == []
    assert _fields(_check("pv_area", _sq(LON, LAT), {"colour": "red"})[1]) == ["properties.colour"]
    assert _fields(_check("volcano", _sq(LON, LAT))[1]) == ["kind"]
