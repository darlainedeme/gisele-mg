"""Tests of compare."""

from __future__ import annotations

import numpy as np

from gisele.core import compare as cc


def test_percentile_is_mid_rank_and_ignores_missing() -> None:
    ref = np.array([1.0, 2.0, 2.0, 3.0, np.nan])
    assert cc.percentile(2.0, ref) == 50.0  # 1 below, 2 equal: (1 + 1) / 4
    assert cc.percentile(0.5, ref) == 0.0
    assert cc.percentile(9.0, ref) == 100.0
    assert cc.percentile(None, ref) is None
    assert cc.percentile(1.0, np.array([np.nan])) is None
    assert cc.tied(2.0, ref) == 50.0 and cc.tied(9.0, ref) == 0.0 and cc.tied(None, ref) is None


def test_indicators_measure_and_say_none_without_buildings() -> None:
    got = cc.indicators(
        area_km2=0.5,
        building_area_m2=np.array([10.0, 30.0, 20.0, 40.0]),
        lightscore=np.array([0.9, 0.1, np.nan, 0.5]),
        rwi=np.array([-0.2, np.nan, 0.0, -0.4]),
        grid_km=12.34567,
    )
    assert got["building_density"] == 8.0
    assert got["median_building_m2"] == 25.0
    assert got["lit_share"] == round(100 * 2 / 3, 3)  # 0.5 counts as lit, nan is unknown
    assert got["rwi"] == -0.2
    assert got["grid_km"] == 12.346
    empty = cc.indicators(0.5, np.zeros(0), np.zeros(0), np.zeros(0), None)
    assert empty["building_density"] == 0.0
    assert all(empty[k] is None for k in ("median_building_m2", "lit_share", "rwi", "grid_km"))


def test_lit_threshold_is_block2s() -> None:
    from gisele.core.block2 import attributes as battr

    assert cc.PARAMS["lit_threshold"] is battr.PARAMS["hrea_threshold"]


def test_placings_by_district_province_and_country() -> None:
    n = 12
    admin1 = ["A"] * 8 + ["B"] * 4
    admin2 = ["a1"] * 6 + ["a2"] * 2 + ["b1"] * 4
    ref = {k: np.arange(n, dtype=float) for k, _l, _u in cc.INDICATORS}
    site = dict.fromkeys(ref, 3.0)
    got = cc.placings(site, ref, admin1, admin2, district="a1", province="A")
    rows = {p.scope: p for p in got["building_density"]}
    assert rows["district"].percentile == cc.percentile(3.0, np.arange(6.0))
    assert rows["province"].percentile == cc.percentile(3.0, np.arange(8.0))
    assert rows["country"].percentile == cc.percentile(3.0, np.arange(12.0))
    assert rows["country"].tied == round(100 / 12, 1)
    # a district with fewer settlements than the floor gives no percentile, and says why
    small = cc.placings(site, ref, admin1, admin2, district="a2", province="A")
    d = small["rwi"][0]
    assert d.scope == "district" and d.percentile is None and d.n == 2 and d.note
    # a district of the same name in another province is not the site's district
    other = cc.placings(site, ref, admin1, admin2, district="b1", province="A")
    assert other["rwi"][0].n == 0
    # names match with accents and case ignored
    accented = cc.placings(site, ref, admin1, admin2, district="Á1", province="a")
    assert accented["rwi"][0].n == 6 and accented["rwi"][1].n == 8
    unknown = cc.placings(site, ref, admin1, admin2, district=None, province=None)
    assert [p.percentile is None for p in unknown["rwi"]] == [True, True, False]
