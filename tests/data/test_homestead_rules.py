"""The homestead rules (gisele.data.homestead_rules): the national test of 13 Dec 2026 and the
release's rule 2, with block 2's switch that reads its tables."""

from __future__ import annotations

import numpy as np
import shapely

from gisele.core.block2 import homesteads as hs
from gisele.data import homestead_rules as hr


def _squares(xy_m: np.ndarray, side: float = 6.0, lat0: float = -16.0) -> np.ndarray:
    """Square footprints in lon/lat at these metre offsets from (36, lat0)."""
    k = np.cos(np.radians(lat0))
    out = []
    for x, y in xy_m:
        lon = 36.0 + x / (hs.M_PER_DEG_LON * k)
        lat = lat0 + y / hs.M_PER_DEG_LAT
        dx = side / (hs.M_PER_DEG_LON * k)
        dy = side / hs.M_PER_DEG_LAT
        out.append(shapely.box(lon, lat, lon + dx, lat + dy))
    return np.array(out, dtype=object)


def _links(geoms: np.ndarray, reach: float = 50.0):
    gm = hs._metres(geoms, float(np.mean(shapely.get_y(shapely.centroid(geoms)))))
    a, b = shapely.STRtree(gm).query(gm, predicate="dwithin", distance=reach)
    keep = a < b
    a, b = a[keep].astype(np.int64), b[keep].astype(np.int64)
    d = np.asarray(shapely.distance(gm[a], gm[b]))
    keys = np.arange(1, len(geoms) + 1, dtype=np.uint64) * np.uint64(2654435761)
    w = hs.link_weights(d, keys[a], keys[b])
    return hs.spanning_links(len(geoms), a, b, w)


def test_limited_tree_with_todays_cap_is_todays_tree():
    rng = np.random.default_rng(20261213)
    xy = rng.uniform(0, 300, size=(120, 2))
    geoms = _squares(xy)
    sa, sb, sw = _links(geoms)
    box = np.asarray(shapely.bounds(geoms))
    today = hs.tree(len(geoms), sa, sb, sw, box, 8, float("inf"))
    lon, lat, lo, hi = hr.extents(geoms)
    nb = len(hr.EDGES) + 1
    width = np.full((1, nb), np.inf)
    cap = np.full((1, nb), 8, dtype=np.int64)
    area = np.full(len(geoms), 36.0)
    got = hr.tree_limited(
        len(geoms), sa, sb, sw, area, np.zeros(len(geoms), np.int64), lon, lat, lo, hi, width, cap
    )
    assert np.array_equal(got.parent, today.parent)
    assert np.array_equal(got.height, today.height)
    assert np.array_equal(got.ok, today.ok)


def test_the_width_limit_refuses_a_wide_merge():
    geoms = _squares(np.array([[0.0, 0.0], [20.0, 0.0], [40.0, 0.0]]))
    sa, sb, sw = _links(geoms)
    lon, lat, lo, hi = hr.extents(geoms)
    nb = len(hr.EDGES) + 1
    cap = np.full((1, nb), 8, dtype=np.int64)
    area = np.full(3, 36.0)
    prov = np.zeros(3, np.int64)
    # the three span 46 m across: a 30 m limit lets two join, never three; 50 m lets all three
    narrow = hr.tree_limited(
        3, sa, sb, sw, area, prov, lon, lat, lo, hi, np.full((1, nb), 30.0), cap
    )
    wide = hr.tree_limited(3, sa, sb, sw, area, prov, lon, lat, lo, hi, np.full((1, nb), 50.0), cap)
    assert list(narrow.ok[3:]) == [True, False]
    assert list(wide.ok[3:]) == [True, True]


def test_extents_read_the_width_within_two_percent():
    geoms = _squares(np.array([[0.0, 0.0]]), side=10.0)
    _, _, lo, hi = hr.extents(geoms)
    wide = float((hi - lo).max())
    assert 14.142 * 0.98 <= wide <= 14.143  # the square's diagonal


def test_a_road_between_two_houses_cuts_their_link_and_one_beside_does_not():
    a = np.array([shapely.box(0, 0, 6, 6)], dtype=object)
    b = np.array([shapely.box(20, 0, 26, 6)], dtype=object)
    between = np.array([shapely.LineString([(13, -20), (13, 30)])], dtype=object)
    beside = np.array([shapely.LineString([(-10, 20), (40, 20)])], dtype=object)
    assert hr.crossing(a, b, between).tolist() == [True]
    assert hr.crossing(a, b, beside).tolist() == [False]


def test_zambezia_limits_are_the_village_tests():
    width, cap90, src = hr.limits_for(["Zambézia"], 90)
    _, cap95, _ = hr.limits_for(["Zambézia"], 95)
    assert [round(x, 1) for x in width[0]] == [34.9, 34.9, 45.5, 52.9, 57.9, 63.2, 68.2, 89.6]
    assert cap90[0].tolist() == [4, 4, 5, 5, 5, 5, 6, 7]
    assert cap95[0].tolist() == [4, 4, 6, 7, 7, 7, 7, 8]
    assert src[0][0].endswith("(next bin)")


def test_the_cap_stays_at_8_above_50_m2():
    _, cap95, _ = hr.limits_for(["Mozambique"], 95)
    assert cap95[0].tolist()[4:] == [8, 8, 8, 8]


PROVINCES = [
    "Niassa",
    "Cabo Delgado",
    "Nampula",
    "Zambézia",
    "Tete",
    "Manica",
    "Sofala",
    "Inhambane",
    "Gaza",
    "Maputo",
    "Cidade de Maputo",
]


def test_rule_2_caps_never_fall_as_the_main_building_grows():
    _, raw, _ = hr.limits_for(PROVINCES, 95)
    _, cap, _ = hr.limits_for(PROVINCES, 95, monotone=True)
    assert np.all(np.diff(cap, axis=1) >= 0)
    assert np.all(cap >= raw)
    sofala = PROVINCES.index("Sofala")
    assert raw[sofala].tolist() == [8, 8, 11, 13, 8, 8, 8, 8]
    assert cap[sofala].tolist() == [8, 8, 11, 13, 13, 13, 13, 13]
    changed = [n for i, n in enumerate(PROVINCES) if (cap[i] != raw[i]).any()]
    assert changed == ["Tete", "Manica", "Sofala", "Inhambane", "Gaza", "Cidade de Maputo"]
    zambezia = PROVINCES.index("Zambézia")
    assert cap[zambezia].tolist() == raw[zambezia].tolist() == [4, 4, 6, 7, 7, 7, 7, 8]


def test_rule_2_s_record_lists_both_caps_per_province():
    rec = hr.caps_record(PROVINCES)
    assert rec["rule"] == "b95m" and hr.RULES["b95m"] == {
        "caps": 95,
        "barrier": None,
        "monotone": True,
    }
    assert rec["provinces"]["Tete"]["cap"][4:] == [12, 12, 12, 12]
    assert rec["provinces"]["Tete"]["cap_before_running_maximum"][4:] == [8, 8, 8, 8]


def test_a_run_reads_rule_2_s_tables_only_when_it_asks_and_today_s_are_listed(tmp_path):
    from gisele.data import homesteads as dhs
    from gisele.data import storage
    from gisele.data.adapters import DataContext
    from gisele.data.catalogue import Catalogue, CatalogueEntry
    from gisele.data.precompute import PRECOMPUTE_VERSION

    def ctx(version, iso3="MOZ"):
        entries = [
            CatalogueEntry(
                dataset_id=dhs.HOMESTEADS_ID,
                version=f"{version}-{PRECOMPUTE_VERSION}",
                iso3=iso3,
                mode="precompute",
                uri="local://x/calibration.json",
                format="parquet",
                licence="ODbL-1.0",
                attribution="GISEle-L",
            )
        ]
        return DataContext(public=storage.LocalStore(root=tmp_path), catalogue=Catalogue(entries))

    on_h2 = ctx("h2")
    assert dhs.tables_for(on_h2, "MOZ", True, True) == dhs.CAPS_FILL_VERSION == "h5"
    assert dhs.tables_for(on_h2, "MOZ", False, True) == dhs.CAPS_VERSION == "h4"
    assert dhs.tables_for(on_h2, "MOZ", True, False) == "h3"
    assert dhs.tables_for(on_h2, "MOZ", False, False) is None
    assert dhs.tables_for(ctx("h1"), "MOZ", True, True) is None
    assert dhs.tables_for(ctx("h2", "UGA"), "UGA", True, True) is None
    assert dhs.asked(True, True) == "h5" and dhs.asked(False, False) is None


def test_rule_2_is_on_by_default_and_keys_the_steps_that_count_households():
    from types import SimpleNamespace

    from gisele.api import graph_inputs as gi
    from gisele.api.runner import RunParams, homestead_caps

    on = RunParams()
    off = RunParams(assumptions={"block2.homestead_caps_by_size": False})
    both_off = RunParams(
        assumptions={
            "block2.homestead_caps_by_size": False,
            "block2.households_fill_census": False,
        }
    )
    assert homestead_caps(on) and not homestead_caps(off)
    assert gi._household_rule(SimpleNamespace(params=on)) == {"homesteads_tables": "h5"}
    assert gi._household_rule(SimpleNamespace(params=off))["homesteads_tables"] == "h3"
    assert "homesteads_tables" not in gi._household_rule(SimpleNamespace(params=both_off))
    assert gi._twin_edits(SimpleNamespace(params=on))["homesteads_tables"] == "h5"
