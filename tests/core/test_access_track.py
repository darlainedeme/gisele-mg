"""The plot's distance to the nearest mapped road is an access track, priced in block 8's capital
(distance times the catalogue's per-km row, an installed total), carried into block 7's comparison
of plots, and read by block 10, where no mapped road within the 5 km search is a high access
risk."""

from __future__ import annotations

import dataclasses

import pytest

from gisele.core.block7.network import lifetime, rank_plots, search_plots
from gisele.core.block8 import costing as c8
from gisele.core.block8.costing import run_costs
from gisele.core.block10 import register as rg
from gisele.core.costs import DEFAULT_CATALOGUE_MODE, apply_mode, parse_catalogue
from gisele.data.adapters import COST_CATALOGUE, COST_CATALOGUE_06
from tests.core.test_block7 import NO_CAP, _street_and_plots
from tests.core.test_block8 import CATALOGUE, QUANTITIES, RAW, _inputs, _line
from tests.core.test_block10 import inputs, rows
from tests.fixtures import network as vf

V9 = parse_catalogue(COST_CATALOGUE.package_text())
RUN = apply_mode(V9, DEFAULT_CATALOGUE_MODE, COST_CATALOGUE_06.package_text())
# the fixture catalogue with the track's row, so the other lines keep their hand values
WITH_TRACK = {**CATALOGUE, "access_track": V9["access_track"]}
# These tests are about the access track, not ageing, so block 8 runs with ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}


def test_the_catalogue_row_and_civil_works_counted_once() -> None:
    row = V9["access_track"]
    assert (row.low, row.central, row.high) == (10907.0, 19088.0, 27268.0)
    assert row.unit == "USD/km" and row.status == "placeholder" and row.category == "site"
    assert "Lebo and Schelling 2001" in row.source and "price year assumed 2001" in row.notes
    # civil works are the works on the plot; the track is its own row
    assert V9["civil_works"].item == "Civil works on the plot"
    assert (V9["civil_works"].low, V9["civil_works"].central, V9["civil_works"].high) == (
        3000.0,
        8000.0,
        15000.0,
    )
    # the run's default mode reads the row as it is: 06 has not sourced it yet
    assert RUN["access_track"].central == row.central
    assert COST_CATALOGUE.version == "v9" and COST_CATALOGUE.supersedes == "v8"


def test_the_track_is_its_length_times_the_row_and_takes_no_share() -> None:
    """An installed total: no installation, transport, design, development, spares or
    contingency share on it, and no other line moves but VAT, which a local civil work
    pays as the works on the plot do."""
    base = run_costs(_inputs(catalogue=WITH_TRACK, assumptions=RAW, asset_ageing=NO_AGEING))
    q = dataclasses.replace(QUANTITIES, access_road_m=1500.0)
    on = run_costs(
        _inputs(catalogue=WITH_TRACK, quantities=q, assumptions=RAW, asset_ageing=NO_AGEING)
    )
    assert not any(x.line == "access_track" for x in base.capex_lines)
    line = next(x for x in on.capex_lines if x.line == "access_track")
    assert line.quantity == pytest.approx(1.5) and line.unit == "km" and line.group == "site"
    assert line.bought == "local"
    track = 1.5 * 19088.0
    assert _line(on, "access_track") == pytest.approx(track)
    vat = float(_inputs().taxes.vat.value)  # type: ignore[arg-type]
    assert vat > 0
    for other in base.capex_lines:
        want = _line(base, other.line) + (vat * track if other.line == "vat" else 0.0)
        assert _line(on, other.line) == pytest.approx(want, abs=0.02), other.line
    total = float(on.capex["total"].value) - float(base.capex["total"].value)  # type: ignore[arg-type]
    assert total == pytest.approx(track * (1.0 + vat), abs=0.02)


def test_a_track_not_priced_adds_nothing_and_says_why() -> None:
    note = "no mapped road within 5 km: access not priced"
    q = dataclasses.replace(QUANTITIES, access_road_m=None, access_note=note)
    r = run_costs(
        _inputs(catalogue=WITH_TRACK, quantities=q, assumptions=RAW, asset_ageing=NO_AGEING)
    )
    assert not any(x.line == "access_track" for x in r.capex_lines)
    assert f"access track not priced: {note}" in r.notes
    assert r.code_version == "block8/29"
    assert c8.access_km(q) == 0.0
    assert c8.access_km(dataclasses.replace(QUANTITIES, access_road_m=812.4)) == pytest.approx(
        0.8124
    )
    assert c8.CODE_VERSION == "block8/37" and c8.HELD_OUTPUT_VERSION == "block8/27"
    assert c8.BIOMASS_HELD_OUTPUT_VERSION == "block8/26" and c8.TIE_OUTPUT_VERSION == "block8/25"


def _ranking() -> tuple[dict[str, object], object]:
    r, plots = _street_and_plots(300.0, (-60.0, 360.0))
    cu = vf.village_customers(r, 0.5)
    inp = vf.village_inputs(r, cu, NO_CAP, plot_routes=plots, plots_record={"status": "routed"})
    return search_plots(inp, r, 1000.0), lifetime(inp)


def test_each_plot_pays_for_its_track_in_block_7s_ranking() -> None:
    found, life = _ranking()
    base = rank_plots(found, life, 1.0e6, 0.02)
    assert [p["rank"] for p in base["plots"]] == [3, 2]
    assert base["recommended_plot"]["rank"] == 3
    assert "kept_access_usd" not in base and all("access_usd" not in p for p in base["plots"])
    cost = {int(p["rank"]): float(p["lifetime_usd"]) for p in base["plots"]}
    # no track anywhere: the same ranking and costs
    none = rank_plots(found, life, 1.0e6, 0.02, access_usd={}, kept_access_usd=0.0)
    assert [p["lifetime_usd"] for p in none["plots"]] == [p["lifetime_usd"] for p in base["plots"]]
    assert none["kept_lifetime_usd"] == 1.0e6 and none["kept_access_usd"] == 0.0
    # plot 3's track makes it dearer than plot 2 by a dollar: plot 2 goes first
    track = cost[2] - cost[3] + 1.0
    far = rank_plots(found, life, 1.0e6, 0.02, access_usd={3: track, 2: 0.0}, kept_access_usd=2e4)
    assert [p["rank"] for p in far["plots"]] == [2, 3]
    by = {int(p["rank"]): p for p in far["plots"]}
    assert by[3]["lifetime_usd"] == pytest.approx(cost[3] + track, abs=0.01)
    assert by[3]["access_usd"] == round(track, 2) and by[2]["access_usd"] == 0.0
    # the kept plot carries its own track
    assert far["kept_lifetime_usd"] == pytest.approx(1.0e6 + 2e4)
    assert far["kept_access_usd"] == 2e4
    best = far["recommended_plot"]
    assert best["rank"] == 2
    assert best["saves_usd"] == pytest.approx(1.0e6 + 2e4 - cost[2], abs=0.01)


def test_a_kept_plot_far_from_a_road_can_be_left_for_one_nearer() -> None:
    """A move needs more than the threshold's saving: the kept plot's track counts in it."""
    found, life = _ranking()
    cheapest = min(float(p["lifetime_usd"]) for p in rank_plots(found, life, 1.0e6, 0.02)["plots"])
    held = rank_plots(found, life, cheapest, 0.02, access_usd={3: 0.0, 2: 0.0})
    assert held["recommended_plot"] is None
    moved = rank_plots(
        found, life, cheapest, 0.02, access_usd={3: 0.0, 2: 0.0}, kept_access_usd=0.1 * cheapest
    )
    assert moved["recommended_plot"] is not None and moved["recommended_plot"]["rank"] == 3


def test_block_10_reads_no_mapped_road_within_5_km_as_a_high_access_risk() -> None:
    note = "no mapped road within 5 km: access not priced"
    far = rows(rg.build_register(inputs(plot_road_m=None, plot_access_note=note)))["slope_access"]
    assert far.level == "high"
    assert far.evidence == f"plot slope 1.0%, {note}"
    assert "no mapped road within 5 km high" in (far.threshold or "")
    # a measured distance keeps the rule it had: beyond road_far_m medium
    near = rows(rg.build_register(inputs(plot_road_m=20.0)))["slope_access"]
    assert near.level == "low" and "20 m to the nearest mapped road (block 5)" in near.evidence
    medium = rows(rg.build_register(inputs(plot_road_m=2500.0)))["slope_access"]
    assert medium.level == "medium"
    # no plot at all (the power house elsewhere): not read as high
    unknown = rows(rg.build_register(inputs(plot_road_m=None)))["slope_access"]
    assert unknown.level != "high" and unknown.evidence.endswith("road distance n/a")
    assert rg.CODE_VERSION == "block10/8"  # 8: missing data not read as safe
