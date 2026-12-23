"""Tests of compare reference."""

from __future__ import annotations

import random

import numpy as np
import pyarrow as pa
import shapely

from gisele.core import compare as cc
from gisele.core import wealth as cw
from gisele.data import compare as dc


def _square(lon: float, lat: float, d: float) -> shapely.MultiPolygon:
    return shapely.MultiPolygon([shapely.box(lon - d, lat - d, lon + d, lat + d)])


def _settlements() -> pa.Table:
    hulls = [_square(35.000, -14.000, 0.004), _square(35.100, -14.050, 0.003)]
    hulls.append(_square(35.300, -14.100, 0.002))  # no building inside
    return pa.table(
        {
            "geohash": ["kz2", "kz1", "kz3"],
            "village_name": ["Two", "One", "Empty"],
            "admin_cgaz_1": ["Niassa", "Niassa", None],
            "admin_cgaz_2": ["Lago", "Lago", None],
            "lon": [35.0, 35.1, 35.3],
            "lat": [-14.0, -14.05, -14.1],
            "geometry": shapely.to_wkb(np.array(hulls, dtype=object)),
        }
    )


def _buildings(seed: int) -> list[pa.Table]:
    rng = np.random.default_rng(seed)
    parts = []
    for lon0, lat0 in ((35.0, -14.0), (35.1, -14.05), (35.2, -14.2)):
        n = 40
        parts.append(
            pa.table(
                {
                    "lon": lon0 + rng.uniform(-0.006, 0.006, n),
                    "lat": lat0 + rng.uniform(-0.006, 0.006, n),
                    "area_m2": rng.uniform(8.0, 90.0, n),
                    "hrea_lightscore": np.where(rng.random(n) < 0.2, np.nan, rng.random(n)),
                }
            )
        )
    return parts


def _layers() -> dc.Layers:
    x, y = cw.tile_xy(np.array([35.0]), np.array([-14.0]))
    key = int(cw.tile_key(x, y)[0])
    grid = np.array([shapely.LineString([(34.9, -13.9), (34.9, -14.2)])], dtype=object)
    return dc.Layers(rwi={key: -0.31}, grid=grid, versions={"test": "1"})


def _all(parts: list[pa.Table]) -> dict[str, np.ndarray]:
    t = pa.concat_tables(parts)
    return {k: t.column(k).to_numpy() for k in dc.BUILDING_COLUMNS}


def test_rows_equal_the_site_measure_of_each_outline() -> None:
    parts, layers, st = _buildings(1), _layers(), _settlements()
    table = dc.build_reference(st, iter(parts), layers, log=lambda _m: None)
    assert table.column("geohash").to_pylist() == ["kz1", "kz2", "kz3"]
    hulls = dict(
        zip(
            st.column("geohash").to_pylist(),
            shapely.from_wkb(st.column("geometry").to_numpy(zero_copy_only=False)),
            strict=True,
        )
    )
    every = _all(parts)
    for row in table.to_pylist():
        site = dc.measure_polygon(hulls[row["geohash"]], every, layers)
        for key, _label, _unit in cc.INDICATORS:
            assert row[key] == site[key], (row["geohash"], key)
    empty = table.to_pylist()[2]
    assert empty["buildings"] == 0 and empty["median_building_m2"] is None
    assert empty["grid_km"] is not None  # the grid distance needs no building


def test_build_is_deterministic_whatever_the_partition_order() -> None:
    parts, layers, st = _buildings(2), _layers(), _settlements()
    first = dc.build_reference(st, iter(parts), layers, log=lambda _m: None)
    shuffled = parts[:]
    random.Random(7).shuffle(shuffled)
    shuffled = [t.take(np.random.default_rng(3).permutation(t.num_rows)) for t in shuffled]
    second = dc.build_reference(st, iter(shuffled), layers, log=lambda _m: None)
    assert first.equals(second)


def test_rwi_lookup_takes_the_nearest_tile_within_two_in_block3s_order() -> None:
    x, y = cw.tile_xy(np.array([35.0]), np.array([-14.0]))
    tx, ty = int(x[0]), int(y[0])

    def key(dx: int, dy: int) -> int:
        return int(cw.tile_key(np.array([tx + dx]), np.array([ty + dy]))[0])

    # ring 1 has two candidates: block 3 takes the first in its dx, dy order
    lookup = {key(-1, 0): 0.1, key(1, 1): 0.2, key(2, 2): 0.9}
    got = dc.rwi_at(lookup, np.array([35.0]), np.array([-14.0]))
    assert got[0] == 0.1
    assert dc.rwi_at({key(2, -2): 0.7}, np.array([35.0]), np.array([-14.0]))[0] == 0.7
    assert np.isnan(dc.rwi_at({key(3, 0): 0.7}, np.array([35.0]), np.array([-14.0]))[0])
    assert dc.rwi_at({key(0, 0): -0.5}, np.array([35.0]), np.array([-14.0]))[0] == -0.5


def test_reference_key_is_private_and_versioned() -> None:
    from gisele.data import layout

    layers = _layers()
    v = dc.version(layers)
    assert v.startswith(cc.CODE_VERSION) and "test=1" in v
    key = dc.reference_key("moz", v)
    assert key.split("/", 1)[0] in layout.PRIVATE_PREFIXES
    assert "/MOZ/" in key and key != dc.reference_key("moz", v + ";x")
