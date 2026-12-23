"""Find sites' screens and ranking (`gisele.core.screen`), on a small synthetic table."""

from __future__ import annotations

import math

import numpy as np
import pytest

from gisele.core import batch
from gisele.core import screen as sc
from gisele.core.compare import percentile

NAN = math.nan


def table() -> dict[str, np.ndarray]:
    """Six settlements: a passes everything, b is lit, c is near an MV line and dark, d is
    too small, e has no MV distance, f is in a protected area."""
    rows = {
        "geohash": ["a", "b", "c", "d", "e", "f"],
        "num_buildings": [400, 500, 300, 50, 250, 600],
        "density": [120, 200, 80, 60, 90, 150],
        "radiance": [0.0, 3.2, 0.0, 0.0, NAN, 0.0],
        "radiance_year": [2025] * 6,
        "lit_share": [0.0, 0.8, 0.1, 0.0, NAN, 0.0],
        "served_share": [0.0, 0.5, 0.0, 0.0, NAN, 0.0],
        "mv_km": [12.0, 20.0, 1.5, 30.0, NAN, 9.0],
        "mv_source": ["gridfinder", "osm", "osm", "gridfinder", None, "gridfinder"],
        "hv_km": [40.0, 50.0, 30.0, 60.0, 45.0, 35.0],
        "hv_source": ["osm"] * 6,
        "substation_km": [30.0, 20.0, 25.0, 40.0, 50.0, 33.0],
        "substation_source": ["osm"] * 6,
        "protected_share": [0.0, 0.0, 0.0, 0.0, 0.0, 0.4],
        "flood_share": [0.1, 0.0, 0.0, 0.0, 0.0, 0.0],
        "road_km": [0.5, 3.0, 0.2, 1.0, 4.0, 0.1],
        "cropland_near_water": [0.3, 0.0, 0.5, 0.1, 0.0, 0.2],
        "tt_50k_h": [2.0, 1.0, 3.0, 4.0, 5.0, 1.5],
        "econ_mass_25km": [10.0, 30.0, 5.0, 1.0, 2.0, 20.0],
        "tt_town_h": [1.0, 0.5, 2.0, 3.0, 4.0, 0.8],
        "health_n": [1, 2, 0, 0, 0, 3],
        "school_n": [2, 3, 1, 0, 1, 4],
        "growth_pp": [0.5, 0.2, 0.0, 0.0, 0.1, 1.0],
        "rwi": [-0.5, 0.3, -0.2, -0.8, NAN, 0.1],
    }
    return {
        k: np.array(v, dtype=object if k in ("geohash", "mv_source") else float)
        if k not in ("hv_source", "substation_source")
        else np.array(v, dtype=object)
        for k, v in rows.items()
    }


def test_defaults_carry_the_batch_numbers() -> None:
    s = sc.defaults()
    assert s.screens["buildings"].value == batch.PARAMS["min_buildings"].value
    assert s.screens["buildings"].value2 == batch.PARAMS["max_buildings"].value
    assert s.screens["mv"].value == batch.PARAMS["min_grid_km"].value
    assert "wealth" not in s.weights
    assert not s.screens["road"].on and not s.screens["cropland"].on


def test_every_default_is_sourced_or_tagged_placeholder() -> None:
    for key, p in sc.PARAMS.items():
        assert p.sources or "placeholder (d)" in p.basis.lower(), key
        # the bases are shown on the page: plain words, no reference marks
        assert "#" not in p.basis, key


def test_screens_and_why_each_row_fails() -> None:
    cols = table()
    region = np.ones(6, dtype=bool)
    r = sc.screen(cols, region, sc.defaults())
    passed = [cols["geohash"][i] for i in r.order]
    assert passed == ["a"]
    # b is lit, c near a line, d small, e has no distance, f is protected
    assert r.failed["unserved"] == 1
    assert r.failed["mv"] == 2  # c is near, e has no reading
    assert r.failed["buildings"] == 1
    assert r.failed["protected"] == 1
    # c is dark but within 5 km of an MV line
    assert r.near_line == 1


def test_a_missing_light_reading_counts_as_dark_but_a_missing_distance_never_passes() -> None:
    cols = table()
    s = sc.defaults()
    m = sc.passes(cols, s)
    assert m["unserved"][4]
    assert not m["mv"][4]


def test_region_limits_the_rows_and_the_reference() -> None:
    cols = table()
    region = np.array([True, True, True, False, False, False])
    r = sc.screen(cols, region, sc.defaults())
    assert r.region_n == 3
    assert np.isnan(r.score[3:]).all()


def test_midrank_matches_the_ranks_percentile() -> None:
    v = np.array([3.0, 1.0, 1.0, NAN, 7.0, 3.0])
    got = sc.midrank(v)
    ref = v[np.isfinite(v)]
    for x, g in zip(v, got, strict=True):
        if np.isfinite(x):
            assert g == percentile(float(x), ref)
        else:
            assert np.isnan(g)


def test_wealth_is_a_column_never_a_weight() -> None:
    cols = table()
    region = np.array([True, True, True, True, True, False])
    s = sc.settings_from({"weights": {"wealth": 5}})
    assert "wealth" not in s.weights
    r = sc.screen(cols, region, s)
    np.testing.assert_array_equal(r.score, sc.screen(cols, region, sc.defaults()).score)
    # its percentile among the region's settlements with a value, for the column
    assert r.wealth_pct[1] == percentile(0.3, np.array([-0.5, 0.3, -0.2, -0.8]))
    assert np.isnan(r.wealth_pct[4]) and np.isnan(r.wealth_pct[5])
    # the wealth index moves no score: change it and the order stays
    cols2 = dict(cols, rwi=-cols["rwi"])
    np.testing.assert_array_equal(sc.screen(cols2, region, s).order, r.order)


def test_presets_only_set_visible_settings() -> None:
    for p in sc.PRESETS:
        s = sc.preset(p.key)
        assert set(s.screens) == set(sc.SCREEN_BY_KEY)
        for k in p.screens:
            assert s.screens[k].on
    prog = sc.preset("programme")
    assert prog.screens["buildings"].value == 100
    assert sc.DARES_PIM in sc.PARAMS["dares_min_connections"].sources
    assert any("no published site rule" in n for n in sc.PRESET_BY_KEY["programme"].notes)


def test_productive_weight_moves_the_order() -> None:
    cols = table()
    region = np.ones(6, dtype=bool)
    loose = sc.settings_from(
        {"screens": {k: {"on": False} for k in sc.SCREEN_BY_KEY}, "weights": {"productive": 0}}
    )
    prod = sc.settings_from(
        {
            "screens": {k: {"on": False} for k in sc.SCREEN_BY_KEY},
            "weights": {"productive": 10, "access": 0, "services": 0, "growth": 0},
        }
    )
    r = sc.screen(cols, region, prod)
    # with only the productive term weighted, the order is that term's own
    np.testing.assert_array_equal(r.score, np.round(r.terms["productive"], 1))
    assert int(r.order[0]) == int(np.nanargmax(r.terms["productive"]))
    # f: cropland near water, second-nearest a town of 50,000, second-most economic activity
    assert cols["geohash"][r.order[0]] == "f"
    assert len(sc.screen(cols, region, loose).order) == 6


def test_reasons_name_value_source_and_threshold() -> None:
    cols = table()
    row = {k: v[0] for k, v in cols.items()}
    lines = sc.reasons(row, sc.defaults())
    mv = next(line for line in lines if line.startswith("Distance from the nearest medium"))
    assert "12.0 km" in mv and "gridfinder, predicted" in mv and "at least 5.0 km" in mv
    un = next(line for line in lines if line.startswith("Likely unserved"))
    assert "dark at night in 2025" in un
    assert "none of buildings lit" in un


def test_unknown_settings_are_ignored() -> None:
    s = sc.settings_from({"screens": {"nope": {"on": True}}, "weights": {"nope": 3, "growth": -1}})
    assert "nope" not in s.screens and "nope" not in s.weights
    assert s.weights["growth"] == 1.0


def test_range_with_no_upper_bound() -> None:
    cols = table()
    s = sc.settings_from({"screens": {"buildings": {"on": True, "value": 300, "value2": None}}})
    m = sc.passes(cols, s)["buildings"]
    assert m.tolist() == [True, True, True, False, False, True]


@pytest.mark.parametrize("key", [p.key for p in sc.PRESETS])
def test_describe_lists_each_preset(key: str) -> None:
    d = sc.describe()
    assert key in {p["key"] for p in d["presets"]}
    assert "CC BY-NC 4.0" in d["wealth"]["note"]
    assert d["wealth"]["tension"].startswith("Filtering for wealthier")
    assert "wealth" not in {t["key"] for t in d["terms"]}


def test_an_exclusion_without_a_reading_passes_and_says_so() -> None:
    cols = table()
    cols["flood_share"] = np.array([np.nan, 0.0, 0.9, np.nan, 0.0, 0.0])
    m = sc.passes(cols, sc.defaults())["flood"]
    assert m.tolist() == [True, True, False, True, True, True]
    row = {k: v[0] for k, v in cols.items()}
    assert "Outside flood zones: no reading" in sc.reasons(row, sc.defaults())
    # a distance without a reading still never passes
    assert not sc.passes(cols, sc.defaults())["mv"][4]


def test_the_substation_screen_is_off_by_default_and_access_first_keeps_it() -> None:
    """The standard set leaves the substation distance off, since the map's substations are
    incomplete; the preset that names it keeps it on."""
    assert not sc.defaults().screens["substation"].on
    assert sc.preset("access").screens["substation"].on
    described = {s["key"]: s for s in sc.describe()["screens"]}
    assert described["substation"]["on"] is False and described["substation"]["value"] == 15.0
