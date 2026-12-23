"""The placings: a percentile among the site's district, province
and country, a rank below 20 members, the set named with its size, the small distribution
with the site's bar, and a level the site lacks left out."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from gisele.core import ranks as cr

VILLAGE = Path(__file__).parents[1] / "fixtures" / "ranks_cells.json"

POP = next(i for i in cr.INDICATORS if i.key == "population")
RWI = next(i for i in cr.INDICATORS if i.key == "rwi")


def _table() -> tuple[dict[str, np.ndarray], list[str | None], list[str | None]]:
    # a district of 30 settlements (populations 10 to 300), a second district of 5 in the
    # same province, and a province of 10 elsewhere; one settlement with no district
    pop = np.concatenate(
        [np.arange(1, 31) * 10.0, [50.0, 60.0, 70.0, 80.0, 90.0], np.full(10, 1000.0), [5.0]]
    )
    a1 = ["Niassa"] * 35 + ["Maputo"] * 10 + [None]
    a2 = ["Mecula"] * 30 + ["Marrupa"] * 5 + ["Boane"] * 10 + [None]
    return {"population": pop, "mean_rwi": np.linspace(-1, 1, len(pop))}, a1, a2


def test_a_percentile_in_each_level_and_a_rank_in_a_small_set() -> None:
    table, a1, a2 = _table()
    got = cr.placings({"population": 150.0}, table, a1, a2, "Niassa", "Mecula")["population"]
    levels = {lv["level"]: lv for lv in got["levels"]}
    assert list(levels) == ["admin2", "admin1", "country"]
    d = levels["admin2"]
    # 14 of 30 below 150 and one equal: mid-rank (14 + 0.5) / 30
    assert d["n"] == 30 and d["shows"] == "percentile" and d["percentile"] == pytest.approx(48.3)
    assert (
        d["set"] == "settlements in Mecula" and d["words"] == "above 48% of settlements in Mecula"
    )
    assert d["tied"] == pytest.approx(3.3)
    assert levels["admin1"]["n"] == 35 and levels["country"]["n"] == 46
    small = cr.placings({"population": 70.0}, table, a1, a2, "Niassa", "Marrupa")["population"]
    m = small["levels"][0]
    assert (m["n"], m["shows"], m["rank"], m["percentile"]) == (5, "rank", 3, None)
    assert m["words"] == "3rd highest of 5 settlements in Marrupa"


def test_names_match_without_accents_case_or_distrito_de() -> None:
    table, a1, a2 = _table()
    got = cr.placings({"population": 150.0}, table, a1, a2, "NIASSA", "Distrito de Mécula")
    assert got["population"]["levels"][0]["n"] == 30


def test_a_level_the_site_lacks_is_absent_and_a_missing_value_says_so() -> None:
    table, a1, a2 = _table()
    got = cr.placings({"population": 150.0}, table, a1, a2, None, None)["population"]
    assert [lv["level"] for lv in got["levels"]] == ["country"]
    none = cr.placings({"population": None}, table, a1, a2, "Niassa", "Mecula")["population"]
    assert all(
        lv["percentile"] is None and lv["words"] == "no value to place" for lv in none["levels"]
    )
    # a column the table lacks gives no entry for its indicator
    assert "lit_share" not in got and "population" in cr.placings({}, table, a1, a2, None, None)


def test_the_bars_hold_every_member_and_the_site_falls_in_one() -> None:
    v = np.array([1.0, 2.0, 5.0, 10.0, 100.0, 1000.0])
    bars = cr.bins(v, 12, log=True)
    assert len(bars) == 12 and sum(b["count"] for b in bars) == len(v)
    assert bars[0]["from"] == 1.0 and bars[-1]["to"] == 1000.0
    assert cr.site_bin(1000.0, bars) == 11 and cr.site_bin(1.0, bars) == 0
    linear = cr.bins(np.array([-1.0, 0.0, 1.0]), 4, log=False)
    assert [b["count"] for b in linear] == [1, 0, 1, 1]
    assert cr.bins(np.array([3.0, 3.0]), 12, log=True) == [{"from": 3.0, "to": 3.0, "count": 2}]
    assert cr.site_bin(None, bars) is None


def test_a_size_with_members_at_0_gives_them_a_bar_and_the_rest_a_log_scale() -> None:
    """B8: with `zero_bar`, one member at 0 no longer puts a size on a linear scale. The zeros get
    the first bar, from 0 to 0, and the members above 0 the other 11. Without it (the settlement
    figures), the set stays linear as before."""
    v = np.array([0.0, 0.0, 1.0, 10.0, 100.0, 1000.0, 10000.0])
    assert cr.bins(v, 12, log=True) == cr.bins(v, 12, log=False)
    bars = cr.bins(v, 12, log=True, zero_bar=True)
    assert len(bars) == 12 and sum(b["count"] for b in bars) == len(v)
    assert bars[0] == {"from": 0.0, "to": 0.0, "count": 2}
    assert bars[1]["from"] == 1.0 and bars[-1]["to"] == 10000.0
    assert cr.site_bin(0.0, bars) == 0 and cr.site_bin(1.0, bars) == 1
    assert cr.site_bin(10000.0, bars) == 11
    # four decades over 11 bars: 100, two decades up, is in the zero bar's 1 + 5
    assert cr.site_bin(100.0, bars) == 6
    # a site between 0 and the set's least value above 0 takes the first bar above 0
    assert cr.site_bin(0.5, bars) == 1
    # every member above 0 at one value: the zero bar and one bar
    assert cr.bins(np.array([0.0, 5.0, 5.0]), 12, log=True, zero_bar=True) == [
        {"from": 0.0, "to": 0.0, "count": 1},
        {"from": 5.0, "to": 5.0, "count": 2},
    ]
    # a set with a value below 0 stays linear
    signed = np.array([-1.0, 0.0, 1.0])
    assert cr.bins(signed, 4, log=True, zero_bar=True) == cr.bins(signed, 4, log=False)
    # the cell sizes take the zero bar; no settlement figure does
    assert {i.key for i in cr.CELL_INDICATORS if i.zero_bar} == {
        "population_density",
        "building_density",
        "growth",
        "radiance",
    }
    assert not any(i.zero_bar for i in cr.INDICATORS)


def _median_bar(bars: list[dict[str, float | int]]) -> int:
    half, seen = sum(int(b["count"]) for b in bars) / 2, 0
    for i, b in enumerate(bars):
        seen += int(b["count"])
        if seen >= half:
            return i
    return len(bars) - 1


def test_the_villages_bar_and_its_words_agree() -> None:
    """Where the words place the site above 60% of its set, its dark bar stands right of the bar
    holding the set's median, and above 90% in the right half of the 12. On the linear scale the
    cell ranks fell back to, population density read "above 99%" from the first bar."""
    fx = json.loads(VILLAGE.read_text())
    for key, ind in fx["indicators"].items():
        indicator = next(i for i in cr.CELL_INDICATORS if i.key == key)
        assert indicator.log and indicator.zero_bar, key
        linear_failed = False
        for level, s in ind["levels"].items():
            v = np.array([*s["quantiles"], s["least_above_0"]])
            got = cr.placing(indicator, ind["value"], v, level, None, "cells")
            # the compressed set gives production's percentile within a point
            assert got["percentile"] == pytest.approx(s["percentile"], abs=1.0), (key, level)
            bars, at = got["bins"], got["site_bin"]
            assert len(bars) == 12 and at is not None
            if s["zeros"]:
                # the set's cells at 0 have their own bar, and the log bars start above it
                assert bars[0] == {"from": 0.0, "to": 0.0, "count": int((v == 0).sum())}
                assert bars[1]["from"] == round(s["least_above_0"], 4)
            assert got["tied"] < 50
            pct = s["percentile"]
            if pct > 60:
                assert at > _median_bar(bars), (key, level, at, bars)
            if pct > 90:
                assert at >= 6, (key, level, at, s["words"])
            linear_failed |= (pct > 90 and s["linear_bin"] < 6) or (
                pct > 60 and s["linear_bin"] == 0
            )
        # the fixture holds the defect it guards against: the linear bars contradicted the words
        assert linear_failed, key


def test_the_place_is_marked_in_the_bar_that_counts_it() -> None:
    """A value on a bar's bound is marked in the bar np.histogram counts it in, read from the exact
    bounds, never the four-decimal ones the answer gives."""
    v = np.array([-0.7, -0.2, 0.3])
    bars = cr.bins(v, 12, log=False)
    assert bars[5]["count"] == 1 and bars[6]["count"] == 0 and bars[6]["from"] == -0.2
    # read from the rounded bounds, the place fell in the empty bar
    assert cr.site_bin(-0.2, bars) == 6
    assert cr.bin_of(-0.2, v, 12, log=False) == 5
    # the ends, a value outside the set, one value, the zero bar and no value
    assert cr.bin_of(-0.7, v, 12, log=False) == 0 and cr.bin_of(0.3, v, 12, log=False) == 11
    assert cr.bin_of(9.0, v, 12, log=False) == 11 and cr.bin_of(-9.0, v, 12, log=False) == 0
    assert cr.bin_of(3.0, np.array([3.0, 3.0]), 12, log=True) == 0
    sizes = np.array([0.0, 0.0, 1.0, 10.0, 100.0, 1000.0, 10000.0])
    assert cr.bin_of(0.0, sizes, 12, log=True, zero_bar=True) == 0
    assert cr.bin_of(100.0, sizes, 12, log=True, zero_bar=True) == 6
    assert cr.bin_of(None, v, 12, log=False) is None
    # placing marks the bar that counts the place, so the dark bar never reads 0
    got = cr.placing(RWI, -0.2, v, "admin3", "Chigubo", "cells")
    assert got["site_bin"] == 5 and got["bins"][got["site_bin"]]["count"] == 1


def test_ranks_count_from_the_top_with_ties_sharing_a_place() -> None:
    assert cr.rank(5.0, np.array([1.0, 5.0, 5.0, 9.0])) == 2
    assert cr.rank(9.0, np.array([1.0, 5.0, 9.0, np.nan])) == 1
    assert cr._ordinal(1) == "1st" and cr._ordinal(12) == "12th" and cr._ordinal(23) == "23rd"


def test_the_floor_is_the_twenty() -> None:
    assert cr.PARAMS["rank_below"].value == 20
    assert [i.key for i in cr.INDICATORS][:7] == [
        "population",
        "buildings",
        "lit_share",
        "grid_km",
        "rwi",
        "demand_kwh_day",
        "connections",
    ]


def test_admin3_comes_first_by_its_unit_id_where_given() -> None:
    table, a1, a2 = _table()
    a3 = ["S1"] * 12 + ["S2"] * 18 + [None] * 16
    got = cr.placings(
        {"population": 150.0},
        table,
        a1,
        a2,
        "Niassa",
        "Mecula",
        "settlements",
        a3,
        ("S2", "Post 2"),
    )["population"]
    levels = [lv["level"] for lv in got["levels"]]
    assert levels == ["admin3", "admin2", "admin1", "country"]
    post = got["levels"][0]
    # Post 2 holds the 18 settlements of 130 to 300: 150 is the 3rd of them from the bottom
    assert post["n"] == 18 and post["name"] == "Post 2" and post["shows"] == "rank"
    assert post["rank"] == 1 + sum(v > 150.0 for v in table["population"][12:30])
    # without a unit for the site, admin 3 is absent, not null
    none = cr.placings(
        {"population": 150.0}, table, a1, a2, "Niassa", "Mecula", "settlements", a3, None
    )
    assert [lv["level"] for lv in none["population"]["levels"]] == ["admin2", "admin1", "country"]
