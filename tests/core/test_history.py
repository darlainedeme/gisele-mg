"""How this place has changed: the core computations on synthetic windows."""

from __future__ import annotations

import numpy as np
import pytest
import shapely

from gisele.core import history as h
from gisele.core.geometry import site_hash
from gisele.core.types import Tag
from gisele.data.mirror.history import quantile_map, snapped_grid

RES = 0.01
T = (RES, 0.0, 34.0, 0.0, -RES, -24.0)  # 10 x 10 pixels from (34, -24) southwards


def stack(bands: list[np.ndarray], labels: list[str], nodata: float | None = None) -> h.Stack:
    return h.Stack(np.stack(bands), T, tuple(labels), nodata)


def test_cover_fractions_sum_to_the_polygon_area_in_pixels() -> None:
    poly = shapely.box(34.015, -24.075, 34.055, -24.025)  # 4 x 5 pixels, half-pixel offsets
    w = h.cover_fractions(T, (10, 10), poly)
    assert w.sum() == pytest.approx(20.0, rel=1e-9)
    assert w.max() == pytest.approx(1.0)
    assert w.min() == 0.0


def test_zonal_sums_means_and_lit_share() -> None:
    poly = shapely.box(34.0, -24.02, 34.04, -24.0)  # 4 x 2 whole pixels
    a = np.zeros((10, 10))
    a[0, 0:2] = 10.0  # two of eight pixels lit
    out = h.zonal(stack([a], ["2020"]), poly, lit_at=7)
    assert out["2020"]["sum"] == pytest.approx(20.0)
    assert out["2020"]["mean"] == pytest.approx(2.5)
    assert out["2020"]["lit_share"] == pytest.approx(0.25)


def test_zonal_skips_nodata() -> None:
    poly = shapely.box(34.0, -24.01, 34.02, -24.0)
    a = np.full((10, 10), 5.0)
    a[0, 1] = -1.0
    out = h.zonal(stack([a], ["y"], nodata=-1.0), poly)
    assert out["y"]["sum"] == pytest.approx(5.0)
    assert out["y"]["cover"] == pytest.approx(1.0)


def test_quantile_map_is_monotone_and_puts_dark_radiance_at_zero() -> None:
    rng = np.random.default_rng(0)
    li = np.zeros(10_000)
    li[:300] = rng.integers(7, 63, 300)
    rad = rng.uniform(0.0, 0.4, 10_000)
    rad[:300] = li[:300] / 3 + rng.uniform(0, 0.1, 300)
    qmap = quantile_map(li, rad)
    assert np.all(np.diff(qmap["radiance"]) >= 0)
    assert np.all(np.diff(qmap["dn"]) >= 0)
    dn = h.to_dn(np.array([0.1, np.nan, 25.0]), qmap)
    assert dn[0] == 0.0
    assert np.isnan(dn[1])
    assert dn[2] > 50


def test_first_lit_year_needs_some_light_the_year_after() -> None:
    years = [2010, 2011, 2012, 2013, 2014]
    # a flash in 2011 followed by darkness is not light; 2013 dims in 2014 and counts
    assert h.first_lit_year(years, [0.0, 0.6, 0.0, 0.7, 0.3], 0.5) == 2013
    assert h.first_lit_year(years, [0.0, 0.0, 0.0, 0.0, 0.9], 0.5) == 2014
    assert h.first_lit_year(years, [0.0, None, 0.1, 0.2, 0.3], 0.5) is None


def test_night_lights_join_carries_black_marble_after_the_join_year() -> None:
    poly = shapely.box(34.0, -24.02, 34.02, -24.0)
    dark = np.zeros((10, 10))
    lit = np.full((10, 10), 20.0)
    li = stack([dark, dark, lit], ["2016", "2017", "2018"])
    # Black Marble on a grid of the same size here, radiance 5 where lit
    bm = stack([np.full((10, 10), 0.1), np.full((10, 10), 5.0), np.full((10, 10), 5.0)],
               ["2017", "2018", "2019"])  # fmt: skip
    qmap = {"radiance": [0.0, 0.2, 5.0, 10.0], "dn": [0.0, 0.0, 20.0, 40.0]}
    join = {"maps": {"2018": qmap}}
    p = h.site_params({"history.ntl_join_year": 2018})
    out = h.night_lights(li, bm, join, poly, p)
    assert out["join_year"] == 2018
    assert [r["year"] for r in out["joined"]] == [2016, 2017, 2018, 2019]
    assert [r["source"] for r in out["joined"]] == ["li", "li", "li", "black_marble"]
    assert out["joined"][-1]["mean_dn"] == pytest.approx(20.0)
    assert out["first_lit_year"] == 2018
    # the overlap: converted Black Marble tracks Li in 2018 exactly, and 2017 is dark
    assert out["overlap_years"] == [2017, 2018]
    assert out["overlap_mean_abs_gap_dn"] == pytest.approx(0.0)


def test_buildings_lit_share_and_first_lit_year() -> None:
    lon = np.array([34.001, 34.005, 34.015])
    lat = np.array([-24.001, -24.005, -24.015])
    scores = [np.array([0.1, 0.2, np.nan]), np.array([0.6, 0.2, 0.1]), np.array([0.7, 0.9, 0.2])]
    out = h.buildings_lit(lon, lat, ["a", "b", "c"], [2018, 2019, 2020], scores, 0.5)
    assert [r["lit_share"] for r in out["series"]] == [
        0.0,
        pytest.approx(1 / 3),
        pytest.approx(2 / 3),
    ]
    assert out["series"][0]["sampled"] == 2
    assert out["first_lit"]["year"] == [2019, 2020, None]
    assert out["never_lit"] == 1
    assert out["not_covered"] == 0
    # a building HREA never covers is unknown, not dark
    none = h.buildings_lit(lon[:1], lat[:1], ["a"], [2020], [np.array([np.nan])], 0.5)
    assert (none["never_lit"], none["not_covered"]) == (0, 1)


def _agesex() -> h.Stack:
    labels = [f"{s}_{a:02d}" for s in ("f", "m") for a in h.AGE_GROUPS]
    bands = []
    for lab in labels:
        age = int(lab[2:])
        v = 10.0 if age < 15 else (8.0 if age < 65 else 2.0)
        bands.append(np.full((10, 10), v * (1.1 if lab[0] == "m" else 1.0)))
    return stack(bands, labels)


def test_pyramid_scales_to_the_total_with_sex_and_dependency_ratios() -> None:
    poly = shapely.box(34.0, -24.02, 34.02, -24.0)
    out = h.pyramid(_agesex(), poly, 1234.0)
    assert out is not None
    assert out["total"] == pytest.approx(1234.0, rel=0.01)
    assert out["sex_ratio"] == pytest.approx(110.0)
    # per sex: 4 groups under 15 at 10, 10 groups 15 to 64 at 8, 6 groups 65 on at 2
    assert out["dependency_ratio"] == pytest.approx(100 * (40 + 12) / 80)
    assert [g["age"] for g in out["groups"]][:3] == ["0", "1-4", "5-9"]
    assert out["groups"][-1]["age"] == "90+"


def test_projection_grows_worldpop_2025_at_the_national_rate() -> None:
    wpp = {y: 1000.0 * 1.03 ** (y - 2025) for y in range(2015, 2036)}
    p = h.site_params()
    worldpop = [{"year": y, "people": 400.0 + y - 2015} for y in range(2015, 2031)]
    out = h.projections(worldpop, wpp, p)
    assert out is not None
    assert out["tag"] == "proxy"
    assert out["anchor_year"] == 2025
    assert out["central"][0] == {"year": 2025, "people": 410.0}
    assert out["central"][-1]["people"] == pytest.approx(410 * 1.03**10)
    assert out["national_growth"] == pytest.approx(0.03)
    # a named sensitivity adds its points from the year after arrival
    s = out["sensitivities"]["migration_illustrative_1_0"]["series"]
    assert s[-1]["people"] > out["central"][-1]["people"]
    # without a rural or urban rate the national rate is the central line, not a sensitivity
    assert "national_rate" not in out["sensitivities"]


def test_ghsl_modelled_population_never_anchors_the_projection() -> None:
    poly = shapely.box(34.0, -24.01, 34.01, -24.0)
    years = list(range(2015, 2031))
    wp = stack([np.full((10, 10), 100.0) for _ in years], [str(y) for y in years])
    ghs = stack([np.full((10, 10), v) for v in (300.0, 200.0, 100.0)], ["2020", "2025", "2030"])
    wpp = dict.fromkeys(range(2015, 2036), 1000.0)
    out = h.population(wp, poly, ghs, wpp, h.site_params(), None)
    assert out["projection"]["central"][0]["people"] == pytest.approx(100.0)
    assert [r["people"] for r in out["ghsl"]] == [
        pytest.approx(300),
        pytest.approx(200),
        pytest.approx(100),
    ]


def test_migration_default_is_zero_and_tagged_default() -> None:
    p = h.PARAMS["grid_arrival_migration"]
    assert p.value == 0.0
    assert p.tag == "default"
    assert "mixed" in h.EVIDENCE_NOTE


def test_population_growth_and_peak() -> None:
    poly = shapely.box(34.0, -24.01, 34.01, -24.0)
    years = list(range(2015, 2031))
    bands = [np.full((10, 10), 100.0 * 1.02 ** (y - 2015)) for y in years]
    out = h.population(stack(bands, [str(y) for y in years]), poly, None, {}, h.site_params(), 42.0)
    assert out["growth_rate"] == pytest.approx(0.02)
    assert out["peak_year"] == 2030
    assert out["peak_is_last"] is True
    assert out["buildings_estimate"] == 42.0
    assert out["projection"] is None


def test_count_in_keeps_only_the_given_region() -> None:
    values = np.full((4, 4), 0.25)  # 4 m pixels, native 0.5 m: each sums 64 native pixels
    t = (4.0, 0.0, 0.0, 0.0, -4.0, 16.0)
    poly = shapely.box(0, 0, 16, 16)
    whole = h.count_in(values, t, poly, poly)
    half = h.count_in(values, t, poly, shapely.box(0, 0, 8, 16))
    assert whole == pytest.approx(16 * 0.25 * 64)
    assert half == pytest.approx(whole / 2)


def test_site_hash_ignores_ring_start_and_winding() -> None:
    ring = [(34.7, -23.1), (34.8, -23.1), (34.8, -23.0), (34.7, -23.0)]
    a = shapely.Polygon(ring)
    b = shapely.Polygon(ring[2:] + ring[:2])
    c = shapely.Polygon(ring[::-1])
    d = shapely.Polygon([(x + 1e-8, y) for x, y in ring])  # below six decimals
    assert site_hash(a) == site_hash(b) == site_hash(c) == site_hash(d)
    assert site_hash(a) != site_hash(shapely.Polygon([(x + 1e-5, y) for x, y in ring]))


def test_snapped_grid_keeps_the_source_lattice() -> None:
    t, w, hgt = snapped_grid((30.05, -27.0, 31.0, -26.0), 0.5, -180.0, 90.0)
    assert t[2] == 30.0
    assert t[5] == -26.0
    assert (w, hgt) == (2, 2)


STEADY_HREA = [0.9526, 0.9716, 0.9826, 0.9507, 0.9507, 0.9155, 0.9404, 0.9214]


def test_rolling_steadiness_is_a_floor_on_the_rolling_mean() -> None:
    # a stable-grid site keeps the 3-year rolling mean at or above 90% every year
    assert h.rolling_steady([0.95, 0.95, 0.95, 0.80, 0.95, 0.95])["steady"] is True
    assert h.rolling_steady([0.92, 0.90, 0.88, 0.86, 0.84])["steady"] is False
    out = h.rolling_steady([0.9, 0.9, 0.9])
    assert out["rolling_mean"] == [pytest.approx(0.9)]
    assert out["steady"] is True
    assert h.rolling_steady([])["steady"] is False


def test_a_steady_hrea_is_steady_on_the_grid() -> None:
    """HREA on a settlement with a stable grid. The rolling mean slides 4.3 points from 2015 to 2020
    (96.89% to 92.58%), with a 2.24 point fall from 2017 to 2018: that is HREA's own drift, reported
    on the page and not tested; the floor holds."""
    out = h.rolling_steady(STEADY_HREA)
    assert out["steady"] is True
    assert out["lowest"] == pytest.approx(0.9258, abs=5e-4)
    assert out["largest_drop"] == pytest.approx(0.0224, abs=5e-4)


def test_projection_factor_grows_the_twin_alike() -> None:
    wpp = {y: 1000.0 * 1.03 ** (y - 2025) for y in range(2015, 2036)}
    worldpop = [{"year": y, "people": 500.0} for y in range(2015, 2031)]
    proj = h.with_twin(h.projections(worldpop, wpp, h.site_params()), 1300.0)
    assert proj is not None
    assert proj["factor"] == pytest.approx(1.03**10)
    assert proj["twin"][0] == {"year": 2025, "people": 1300.0}
    assert proj["twin"][-1]["people"] == pytest.approx(1300 * 1.03**10)
    burk = proj["sensitivities"]["migration_illustrative_1_0"]
    assert burk["factor"] > proj["factor"]
    assert burk["twin"][-1]["people"] == pytest.approx(1300 * burk["factor"])
    assert h.with_twin(h.projections(worldpop, wpp, h.site_params()), None)["twin"] is None


def test_black_marble_first_light_precedes_the_lit_share_rule() -> None:
    poly = shapely.box(34.0, -24.02, 34.02, -24.0)
    dark = np.zeros((10, 10))
    li = stack([dark, dark, np.full((10, 10), 20.0)], ["2022", "2023", "2024"])
    faint = np.zeros((10, 10))
    faint[0, 0] = 0.6  # one pixel over Black Marble's floor
    bm = stack([dark, faint, np.full((10, 10), 5.0)], ["2022", "2023", "2024"])
    qmap = {"radiance": [0.0, 0.2, 5.0, 10.0], "dn": [0.0, 0.0, 20.0, 40.0]}
    out = h.night_lights(li, bm, {"maps": {"2024": qmap}}, poly, h.site_params())
    assert out["black_marble_first_light"] == 2023
    assert out["first_lit_year"] == 2024


MOZ_2025 = {"rural": 0.0162031759865276, "urban": 0.0494999178673791, "total": 0.0284630186701375}


def test_rural_site_grows_at_the_rural_rate_held_constant() -> None:
    wpp = {y: 1000.0 * 1.0268 ** (y - 2025) for y in range(2015, 2036)}
    worldpop = [{"year": y, "people": 514.0} for y in range(2015, 2031)]
    out = h.with_twin(h.projections(worldpop, wpp, h.site_params(), MOZ_2025, 12), 1307.0)
    assert out is not None
    assert out["growth_class"] == "rural"
    assert out["rate_held_constant"] is True
    assert out["rate"] == pytest.approx(0.0162, abs=1e-4)
    # Mozambique's 2025 rural rate over ten years: about x1.17, against x1.30 nationally
    assert out["factor"] == pytest.approx(1.0162031759865276**10)
    assert round(out["factor"], 2) == 1.17
    nat = out["sensitivities"]["national_rate"]
    assert nat["factor"] == pytest.approx(1.0268**10)
    assert out["twin"][-1]["people"] == pytest.approx(1307 * out["factor"])
    assert "held constant" in out["method"]


def test_urban_centres_towns_and_other_classes() -> None:
    """23) at the national rate, with the urban rate as a sensitivity."""
    wpp = {y: 1000.0 * 1.0268 ** (y - 2025) for y in range(2015, 2036)}
    worldpop = [{"year": y, "people": 100.0} for y in range(2015, 2031)]
    centre = h.projections(worldpop, wpp, h.site_params(), MOZ_2025, 30)
    assert centre["growth_class"] == "urban"
    assert centre["central"][-1]["people"] == pytest.approx(100 * 1.0494999178673791**10)
    assert "reclassification" in centre["method"]
    assert "class_rate" not in centre["sensitivities"]
    town = h.projections(worldpop, wpp, h.site_params(), MOZ_2025, 23, 0.0283)
    assert town["growth_class"] == "national"
    assert town["central"][-1]["people"] == pytest.approx(100 * 1.0268**10)
    assert "reclassification" in town["method"]
    assert "national_rate" not in town["sensitivities"]
    urban = town["sensitivities"]["class_rate"]["series"]
    assert urban[-1]["people"] == pytest.approx(100 * 1.0494999178673791**10)
    trend = town["sensitivities"]["site_trend"]["series"]
    assert trend[-1]["people"] == pytest.approx(100 * 1.0283**10)
    water = h.projections(worldpop, wpp, h.site_params(), MOZ_2025, 10)
    assert water["growth_class"] == "national"
    assert "neither rural nor urban" in water["method"]
    assert "class_rate" not in water["sensitivities"]


def test_migration_default_is_sourced_and_the_others_are_illustrative() -> None:
    p = h.PARAMS["grid_arrival_migration"]
    assert p.value == 0.0
    assert "Lee, K., Miguel, E., Wolfram" in p.sources[0]
    for s in h.MIGRATION_SENSITIVITIES.values():
        assert "no published magnitude" in s["label"]
    # no number carries a study's name
    assert not any(
        name in s["label"]
        for s in h.MIGRATION_SENSITIVITIES.values()
        for name in ("Fried", "Lagakos", "Schmidt", "Moradi", "Lee", "Ethiopia", "Burkina", "Kenya")
    )
    studies = [f["study"] for f in h.MIGRATION_FINDINGS]
    assert any("Fried and Lagakos" in x for x in studies)
    assert any("Schmidt and Moradi" in x for x in studies)


def test_the_trend_word_s_band_is_a_history_parameter() -> None:
    """The Night lights tab reads its trend word's band from the history: a tenth, tagged D, a
    display threshold."""
    band = h.site_params()["ntl_trend_band"]
    assert (band.value, band.unit, band.tag) == (0.1, "share", Tag.DEFAULT)
    assert band.basis.startswith("display threshold for the night-lights trend word, not measured")
    assert h.site_params({"history.ntl_trend_band": 0.2})["ntl_trend_band"].value == 0.2
    assert h.CODE_VERSION == "history/8"
