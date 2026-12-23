"""Served today read per lit area: lit buildings within the gap of one
another form one area, each area takes one reading, and the counts add up."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core import lit_areas as la
from gisele.core.block1.served import TIER_GRIDFINDER, TIER_OSM

CRS = "EPSG:32736"
LON0, LAT0 = 34.73, -23.06
M = 1 / 111_320  # about one metre of latitude, in degrees


def _at(dx_m: float, dy_m: float) -> tuple[float, float]:
    return LON0 + dx_m * M / np.cos(np.radians(LAT0)), LAT0 + dy_m * M


def _site() -> dict[str, np.ndarray]:
    # a cluster of four lit buildings 40 m apart, two with a mapped line in reach; a lit pair
    # 500 m east with a predicted line in reach of both; a lone lit building with none; and
    # a dark building beside the cluster, never counted
    pts = [
        (_at(0, 0), True, TIER_OSM),
        (_at(40, 0), True, TIER_OSM),
        (_at(80, 0), True, None),
        (_at(120, 0), True, None),
        (_at(500, 0), True, TIER_GRIDFINDER),
        (_at(530, 0), True, TIER_GRIDFINDER),
        (_at(0, 900), True, None),
        (_at(20, 20), False, None),
    ]
    return {
        "lon": np.array([p[0][0] for p in pts]),
        "lat": np.array([p[0][1] for p in pts]),
        "lit": np.array([p[1] for p in pts]),
        "served_by": np.array([p[2] for p in pts], dtype=object),
    }


def test_one_reading_per_lit_area_and_the_counts_add_up() -> None:
    s = _site()
    areas = la.lit_areas(s["lon"], s["lat"], s["lit"], s["served_by"], CRS)
    got = [(a["area"], a["lit_buildings"], a["with_evidence"], a["reading"]) for a in areas]
    # largest first, then west to east
    assert got == [(1, 4, 2, "partly"), (2, 2, 2, "evidence"), (3, 1, 0, "none")]
    assert areas[0]["share"] == 0.5 and areas[0]["strongest"] == TIER_OSM
    # the dark building 28 m from the first lies inside the first area's outline
    assert [a["dark_buildings_inside"] for a in areas] == [1, 0, 0]
    assert areas[1]["strongest"] == TIER_GRIDFINDER and areas[2]["strongest"] is None
    assert sum(a["lit_buildings"] for a in areas) == int(s["lit"].sum())
    assert sum(a["with_evidence"] for a in areas) == sum(t is not None for t in s["served_by"])
    # every lit building lies in its area's outline
    import shapely

    for a, idx in zip(areas, ([0, 1, 2, 3], [4, 5], [6]), strict=True):
        pts = shapely.points(s["lon"][idx], s["lat"][idx])
        assert shapely.contains(a["geometry"], pts).all()


def test_the_gap_decides_what_is_one_area() -> None:
    s = _site()
    wide = la.lit_areas(s["lon"], s["lat"], s["lit"], s["served_by"], CRS, gap_m=600.0)
    assert [(a["lit_buildings"], a["reading"]) for a in wide] == [(6, "partly"), (1, "none")]
    tight = la.lit_areas(s["lon"], s["lat"], s["lit"], s["served_by"], CRS, gap_m=30.0)
    assert len(tight) == 7  # 40 m apart is beyond a 30 m gap: every lit building alone


def test_no_lit_building_gives_no_area_and_ids_never_leave() -> None:
    s = _site()
    assert la.lit_areas(s["lon"], s["lat"], np.zeros(8, bool), s["served_by"], CRS) == []
    fc = la.feature_collection(la.lit_areas(s["lon"], s["lat"], s["lit"], s["served_by"], CRS))
    assert fc["type"] == "FeatureCollection" and len(fc["features"]) == 3
    assert set(fc["features"][0]["properties"]) == {
        "area",
        "lit_buildings",
        "dark_buildings_inside",
        "with_evidence",
        "share",
        "reading",
        "strongest",
    }


def test_the_gap_is_a_tagged_placeholder() -> None:
    p = la.PARAMS["lit_area_gap_m"]
    assert p.value == pytest.approx(100.0) and p.unit == "m"
    assert "placeholder" in p.as_value().note
