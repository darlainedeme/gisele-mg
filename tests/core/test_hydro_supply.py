"""Hydro's costs (its first part): The desk bill against its own known answers and Naubise's, the
layout and access scopes and the admissibility rules, the cost model's range, the
pipe rule, the NPC by line and the hourly profile. Block 6's hydro sizing reads it
(`test_hydro_sizing.py`)."""

from __future__ import annotations

import ast
import itertools
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from gisele.core.block6 import hydro_supply as hs
from gisele.core.block6.supply import annuity, replacement_factor

ROOT = Path(__file__).resolve().parents[2]
P = {k: v.value for k, v in hs.PARAMS.items()}
# a design flow whose bore at 2.5 m/s is exactly 150 mm: the reference class, priced at its
# 150 a metre at 10 bar or less
REFERENCE_Q = math.pi * 0.15**2 / 4 * 2.5


def _q(rating_kw: float, **kw: Any) -> hs.Quantities:
    base: dict[str, Any] = {
        "rating_kw": rating_kw,
        "penstock_m": 40.0,
        "design_flow_m3s": REFERENCE_Q,
        "gross_head_m": 50.0,
    }
    base.update(kw)
    return hs.Quantities(**base)


def test_10_kw_case_is_51_274_40_installed_and_635_54_a_year() -> None:
    # 10 kW, 100 m of reference canal, 40 m of reference pipe, 50 m of new track, ordinary ground,
    # 12% labour, no tie: a supplied layout with a new spur
    q = _q(10.0, canal_m=100.0, track_m=50.0, layout="supplied", access="spur")
    b = hs.component_bill(q, P)
    assert b.evaluated and not b.priced_subtotal and not b.conditional
    by = {x.item: x for x in b.lines}
    assert by["powerhouse"].quantity == 12.0  # the house rule's floor
    assert by["penstock"].rate_usd == pytest.approx(150.0)
    assert b.installed_usd == pytest.approx(51_274.40, abs=0.005)
    assert b.om_usd_year == pytest.approx(635.54, abs=0.005)
    # the labour is added once, to the three items priced before labour
    assert {x.item for x in b.lines if x.labour_usd} == {"powerhouse", "turbine", "board"}
    assert sum(x.labour_usd for x in b.lines) == pytest.approx(0.12 * 23_500)
    # The half-bill of the same case: 25,637.20 and 317.77 a year
    half = hs.component_bill(q, {**P, "hydro_bill_factor": 0.5})
    assert half.installed_usd == pytest.approx(25_637.20, abs=0.005)
    assert half.om_usd_year == pytest.approx(317.77, abs=0.005)


def test_accounting_fixture_is_usd_300() -> None:
    # invented tiny rates that test accounting only: intake 10, canal 10 m at 2, house 3 m2 at
    # 10, machinery 10 kW at 3, penstock 40 m at 4, and an installed tie of 50 outside the bill
    p = {
        **P,
        "hydro_intake_usd": 10.0,
        "hydro_canal_usd_m": 2.0,
        "hydro_powerhouse_usd_m2": 10.0,
        "hydro_powerhouse_min_m2": 3.0,
        "hydro_powerhouse_m2_kw": 0.0,
        "hydro_turbine_usd_kw": 3.0,
        "hydro_pipe_usd_m": 4.0,
        "hydro_board_usd": 0.0,
        "hydro_labour_share": 0.0,
    }
    b = hs.component_bill(_q(10.0, canal_m=10.0, layout="supplied", access="covered"), p)
    assert b.installed_usd + 50.0 == pytest.approx(300.0)


def _naubise(**kw: Any) -> hs.Quantities:
    # Naubise's 39 kW, a published plant: 886 m of masonry canal, 481 m of HDPE gravity headrace
    # and 216 m of reference pressure pipe, access covered
    base: dict[str, Any] = {
        "canal_m": 886.0,
        "headrace_m": 481.0,
        "penstock_m": 216.0,
        "layout": "supplied",
        "access": "covered",
    }
    base.update(kw)
    return _q(39.0, **base)


def test_naubise_is_222_380_with_its_headrace_unpriced_and_its_counterfactual_251_380() -> None:
    # the original incomplete scope: the headrace's rate set to 0
    p0 = {**P, "hydro_headrace_usd_m": 0.0}
    b = hs.component_bill(_naubise(), p0)
    assert b.installed_usd == pytest.approx(222_380.0, abs=0.005)
    # with no rate the total is a priced subtotal and says so
    assert b.priced_subtotal and any("481 m gravity headrace" in u for u in b.unpriced)
    half = hs.component_bill(_naubise(), {**p0, "hydro_bill_factor": 0.5})
    assert half.installed_usd == pytest.approx(111_190.0, abs=0.005)
    # the D all-pressure-pipe scenario on the same scheme: 1 km of pipe, no canal or headrace
    apl = _naubise(canal_m=0.0, headrace_m=0.0, penstock_m=1000.0, layout="all_pressure_pipe")
    c = hs.component_bill(apl, p0)
    assert c.installed_usd == pytest.approx(hs.component_bill(apl, P).installed_usd)
    assert c.installed_usd == pytest.approx(251_380.0, abs=0.005)
    assert c.conditional and "layout unconfirmed" in c.conditional[0]
    c_half = hs.component_bill(apl, {**P, "hydro_bill_factor": 0.5})
    assert c_half.installed_usd == pytest.approx(125_690.0, abs=0.005)


def test_naubise_with_its_headrace_at_the_reference_class_adds_36_075() -> None:
    # The arithmetic: 481 m at 75 a metre installed, the rest as before
    b = hs.component_bill(_naubise(), P)
    head = next(x for x in b.lines if x.item == "headrace")
    assert head.installed_usd == pytest.approx(36_075.0, abs=0.005)
    assert b.installed_usd == pytest.approx(222_380.0 + 36_075.0, abs=0.005)
    # a complete bill with access covered, the headrace's reference class a labelled scenario
    assert not b.priced_subtotal
    assert any("481 m gravity headrace priced at the D reference class" in c for c in b.conditional)
    half = hs.component_bill(_naubise(), {**P, "hydro_bill_factor": 0.5})
    assert half.installed_usd == pytest.approx((222_380.0 + 36_075.0) / 2, abs=0.005)


def test_the_headrace_is_its_own_asset_at_75_a_metre_installed() -> None:
    q = _q(10.0, headrace_m=100.0, layout="supplied", access="covered")
    b = hs.component_bill(q, P)
    head = next(x for x in b.lines if x.item == "headrace")
    assert (head.quantity, head.unit, head.rate_usd) == (100.0, "m", 75.0)
    assert head.installed_usd == pytest.approx(7_500.0) and head.om_usd_year == pytest.approx(75.0)
    # installed: no second installation share; 25 years; block 6's soft costs as the pipe's
    assert head.labour_usd == 0.0 and head.life_years == 25.0 and head.markup_eligible
    # apart from the canal and the pressure pipe, which keep their own lengths
    by = {x.item: x for x in b.lines}
    assert by["canal"].quantity == 0.0 and by["penstock"].quantity == 40.0
    half = hs.component_bill(q, {**P, "hydro_bill_factor": 0.5})
    assert next(x for x in half.lines if x.item == "headrace").installed_usd == pytest.approx(
        3_750.0
    )
    # a rate the user set is a matched override for the supplied scope, never the reference class
    own = hs.component_bill(q, {**P, "hydro_headrace_usd_m": 120.0})
    assert not own.conditional
    assert any(
        "user's own USD 120 a metre" in x and "not the D reference class" in x for x in own.proxies
    )
    assert next(x for x in own.lines if x.item == "headrace").installed_usd == pytest.approx(
        12_000.0
    )
    # with no headrace the line is there at nothing, and nothing is conditional on it
    none = hs.component_bill(_q(10.0, layout="supplied", access="covered"), P)
    assert next(x for x in none.lines if x.item == "headrace").installed_usd == 0.0
    assert not none.conditional


def test_a_canal_never_sits_beside_the_full_stretch_of_pipe() -> None:
    both = hs.component_bill(
        _q(39.0, canal_m=886.0, layout="all_pressure_pipe", access="covered"), P
    )
    assert not both.evaluated and "supplied layout" in (both.reason or "")
    no_pipe = hs.component_bill(_q(39.0, penstock_m=0.0, canal_m=886.0, layout="supplied"), P)
    assert not no_pipe.evaluated and "pressure pipe's length" in (no_pipe.reason or "")


def test_access_is_a_spur_covered_or_not_priced() -> None:
    spur = hs.component_bill(_q(10.0, track_m=500.0, access="spur"), P)
    track = next(x for x in spur.lines if x.item == "track")
    assert track.installed_usd == pytest.approx(0.5 * 19_088.0)
    assert not track.markup_eligible and "incremental new spur" in (track.note or "")
    assert not any("access" in u for u in spur.unpriced)
    covered = hs.component_bill(_q(10.0, access="covered"), P)
    assert next(x for x in covered.lines if x.item == "track").installed_usd == 0.0
    assert not covered.priced_subtotal
    unrouted = hs.component_bill(_q(10.0), P)  # the default: access not priced
    assert unrouted.priced_subtotal
    assert any("hydro access not priced" in u for u in unrouted.unpriced)
    # a length without a spur, or a spur without a length, is refused
    assert not hs.component_bill(_q(10.0, track_m=500.0, access="covered"), P).evaluated
    assert not hs.component_bill(_q(10.0, access="spur"), P).evaluated


@pytest.mark.parametrize(
    ("kw", "why"),
    [
        ({"design_flow_m3s": 0.0}, "design_flow_m3s"),
        ({"gross_head_m": 0.0}, "gross_head_m"),
        ({"design_flow_m3s": float("nan")}, "design_flow_m3s"),
        ({"penstock_m": -40.0}, "penstock_m"),
        ({"canal_m": -10.0, "layout": "supplied"}, "canal_m"),
        ({"track_m": -50.0, "access": "spur"}, "track_m"),
        ({"layout": "canal_only"}, "layout"),
    ],
)
def test_non_physical_quantities_are_refused_before_any_arithmetic(
    kw: dict[str, Any], why: str
) -> None:
    b = hs.component_bill(_q(10.0, **kw), P)
    assert not b.evaluated and why in (b.reason or "") and b.lines == ()
    assert b.installed_usd == 0.0


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("hydro_pipe_usd_m", -150.0),
        ("hydro_turbine_usd_kw", float("inf")),
        ("hydro_bill_factor", 0.0),
    ],
)
def test_non_finite_or_negative_prices_are_refused(key: str, value: float) -> None:
    b = hs.component_bill(_q(10.0), {**P, key: value})
    assert not b.evaluated and key in (b.reason or "")


def test_a_refused_bill_has_no_npc() -> None:
    refused = hs.component_bill(_q(1500.0), P)
    assert not refused.evaluated and "1 to 1000 kWe" in (refused.reason or "")
    with pytest.raises(ValueError, match="refused bill"):
        hs.npc(refused, 0.08, 25, 1.21, replacement_factor, annuity)


def test_outside_the_range_or_the_pipe_rule_the_bill_is_not_evaluated() -> None:
    assert "1 to 1000 kWe" in (hs.component_bill(_q(0.5), P).reason or "")
    big = hs.component_bill(_q(500.0, design_flow_m3s=6.0, gross_head_m=30.0), P)  # 1,748 mm
    assert not big.evaluated and "pipe rule" in (big.reason or "")
    high = hs.component_bill(_q(500.0, design_flow_m3s=0.1, gross_head_m=250.0), P)  # 24.5 bar
    assert not high.evaluated and "bar" in (high.reason or "")


def test_the_20_bar_guard_reads_the_design_pressure_with_its_surge_allowance() -> None:
    assert hs.PARAMS["hydro_surge_allowance"].value == 0.25
    edge = hs.component_bill(_q(100.0, design_flow_m3s=0.1, gross_head_m=163.2), P)
    assert edge.evaluated and edge.pressure_bar == pytest.approx(20.0)
    q = _q(100.0, design_flow_m3s=0.1, gross_head_m=170.0)
    surged = hs.component_bill(q, P)
    assert not surged.evaluated and "design pressure of 20.8 bar" in (surged.reason or "")
    # the gross head stands in for the pipe's own static head, and says so
    assert any(
        "with a 25% surge allowance" in x and "greatest static head" in x for x in edge.proxies
    )
    # with the allowance set to 0, 170 m is the static 16.7 bar, priced, and says so
    static = hs.component_bill(q, {**P, "hydro_surge_allowance": 0.0})
    assert static.evaluated and static.pressure_bar == pytest.approx(16.67, abs=0.01)
    assert any("alone, with no surge allowance" in x for x in static.proxies)


def test_a_small_pipe_is_a_labelled_proxy_and_pressure_scales_above_10_bar() -> None:
    small = hs.component_bill(
        _q(5.0, design_flow_m3s=0.005, gross_head_m=30.0), P
    )  # 50 mm, 3.7 bar
    pen = next(x for x in small.lines if x.item == "penstock")
    assert small.diameter_mm is not None and small.diameter_mm < 150
    assert pen.rate_usd == pytest.approx(150.0)
    assert any("D cost proxy below the pipe rule" in x for x in small.proxies)
    assert not any("cost proxy" in x for x in hs.component_bill(_q(10.0), P).proxies)
    # 2.2 m3/s at 36.3 m: a 1,059 mm bore at 4.4 bar
    maj = hs.component_bill(_q(595.0, penstock_m=300.0, design_flow_m3s=2.2, gross_head_m=36.3), P)
    assert maj.diameter_mm is not None
    assert maj.diameter_mm == pytest.approx(1058.5, abs=0.5)
    assert next(x for x in maj.lines if x.item == "penstock").rate_usd == pytest.approx(
        150.0 * (maj.diameter_mm / 150.0) ** 2
    )
    # 153 m with the 25% allowance is 18.75 bar: the pipe at 1.875 times its 10 bar rate
    hi = hs.component_bill(_q(100.0, penstock_m=100.0, design_flow_m3s=0.04, gross_head_m=153.0), P)
    assert hi.pressure_bar == pytest.approx(18.75)
    assert next(x for x in hi.lines if x.item == "penstock").rate_usd == pytest.approx(
        150.0 * 1.875
    )


def test_the_npc_buys_each_item_again_at_its_life_with_the_markup_by_line() -> None:
    b = hs.component_bill(_q(20.0, track_m=400.0, access="spur"), P)
    r, n, m = 0.08, 25, 1.21
    want = sum(
        x.installed_usd * (1.0 if x.item == "track" else m) * replacement_factor(x.life_years, n, r)
        + x.om_usd_year * annuity(r, n)
        for x in b.lines
    )
    assert hs.npc(b, r, n, m, replacement_factor, annuity) == pytest.approx(want)
    # the installed track takes no markup: a larger markup moves every line but the track
    grow = hs.npc(b, r, n, m + 0.1, replacement_factor, annuity) - hs.npc(
        b, r, n, m, replacement_factor, annuity
    )
    rest = sum(
        x.installed_usd * 0.1 * replacement_factor(x.life_years, n, r)
        for x in b.lines
        if x.item != "track"
    )
    assert grow == pytest.approx(rest)
    # the board's 10-year life is bought three times in 25 years, less salvage; a structure's
    # 35 years once, with salvage
    assert replacement_factor(10.0, n, r) > replacement_factor(35.0, n, r)


def test_the_hourly_profile_holds_each_day_over_its_hours_and_never_tops_the_rating() -> None:
    days = [100.0] * 180 + [50.0] * 185
    prof = hs.hourly_profile(days, 100.0)
    assert prof.shape == (8760,)
    assert prof[:24].tolist() == [1.0] * 24 and prof[-1] == 0.5
    assert prof.max() <= 1.0
    flat = hs.hourly_profile([125.35] * 365, 125.35)
    assert set(np.round(flat, 12)) == {1.0}
    # a float's rounding on the bound is read as on it
    edge = hs.hourly_profile([100.0 * (1 + 1e-12)] * 365, 100.0)
    assert edge.max() == 1.0


@pytest.mark.parametrize(
    ("days", "rating", "why"),
    [
        ([2.0], 2.0, "holds 1 values, not the case's 365 days"),  # one day is never tiled
        ([], 2.0, "holds 0 values"),  # empty is never no generation
        ([2.0] * 364, 2.0, "holds 364 values"),
        ([2.0] * 366, 2.0, "holds 366 values"),
        ([2.0] * 364 + [float("nan")], 2.0, "not finite"),
        ([2.0] * 364 + [float("inf")], 2.0, "not finite"),
        ([2.0] * 364 + [2.5], 2.0, "outside 0 to the rating"),  # never clipped to it
        ([2.0] * 364 + [-0.1], 2.0, "outside 0 to the rating"),
        ([2.0] * 365, 0.0, "has no profile"),
        ([2.0] * 365, float("nan"), "has no profile"),
    ],
)
def test_malformed_daily_availability_is_refused_never_mended(
    days: list[float], rating: float, why: str
) -> None:
    # A malformed scheme is not evaluated by its caller
    with pytest.raises(ValueError, match=why):
        hs.hourly_profile(days, rating)


def test_the_case_clock_sets_the_days_expected() -> None:
    assert hs.hourly_profile([1.0] * 2, 1.0, hours=48).shape == (48,)
    with pytest.raises(ValueError, match="not whole days"):
        hs.hourly_profile([1.0] * 365, 1.0, hours=8761)


def test_only_block_6_and_the_runner_read_the_module_and_it_imports_no_adapter() -> None:
    readers = {
        path.name
        for pkg in ("api", "core")
        for path in (ROOT / "packages" / pkg / "src").rglob("*.py")
        if path.name != "hydro_supply.py" and "hydro_supply" in path.read_text(encoding="utf-8")
    }
    # block 6, the run's runner, and MicroGridsPy's runner, which reads the held scheme's hourly
    # profile; MicroGridsPy's bridge in core never does. The compare view and the report read one
    # sentence, the provisional-cost line (step 5's overstated line before it), and nothing that
    # computes
    assert readers == {"supply.py", "runner.py", "mgpy_run.py", "compare.py", "report.py"}
    for name in ("compare.py", "report.py"):
        src = (ROOT / "packages/api/src/gisele/api" / name).read_text(encoding="utf-8")
        found = {
            a.name
            for node in ast.walk(ast.parse(src))
            if isinstance(node, ast.ImportFrom) and node.module == "gisele.core.block6.hydro_supply"
            for a in node.names
        }
        assert found == {"PROVISIONAL"}, (name, found)
    tree = ast.parse((ROOT / "packages/core/src/gisele/core/block6/hydro_supply.py").read_text())
    mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not any(m.startswith(("gisele.data", "gisele.api")) for m in mods)


def test_the_provisional_line_is_the_pages_word_for_word_with_the_misfit_and_tested_range() -> None:
    """B1: the line the report, the comparison and the pages print is Supply's own, word for word,
    says the cost is provisional and gives the curve's misfit to the class rates and the method's
    tested range. It replaces "likely overstated"."""
    page = (ROOT / "packages/web/src/pages/hydroSizing.tsx").read_text(encoding="utf-8")
    assert f'"{hs.PROVISIONAL}"' in page
    assert "provisional: method under test against independent bills" in hs.PROVISIONAL
    assert "0.60 to 2.16 times" in hs.PROVISIONAL and "0.38 to 2.32 times" in hs.PROVISIONAL
    assert "overstated" not in hs.PROVISIONAL and not hasattr(hs, "OVERSTATED")


# ------------------------------------------------------------------ B1, the curve


def test_the_curve_is_fitted_in_code_from_g1s_four_class_points() -> None:
    a, b, r2 = hs.fit_curve()
    assert a == pytest.approx(6026.2, abs=0.05)
    assert b == pytest.approx(1.0026, abs=5e-5)
    assert r2 == pytest.approx(0.88, abs=0.005)
    assert (hs.PARAMS["hydro_curve_a"].value, hs.PARAMS["hydro_curve_b"].value) == (a, b)
    for k in ("hydro_curve_a", "hydro_curve_b"):
        assert "placeholder (D)" in hs.PARAMS[k].basis
        assert "capacity-only rates" in hs.PARAMS[k].basis
    # the curve against each class's total: 0.60, 1.08, 2.16 and 0.71 times
    ratios = [a * k**b / (k * rate) for _, k, rate, _ in hs.G1_CLASSES]
    assert [round(x, 2) for x in ratios] == [0.60, 1.08, 2.16, 0.71]
    assert (pytest.approx(min(ratios)), pytest.approx(max(ratios))) == hs.CURVE_MISFIT
    # the arithmetic midpoints (10, 15, 60, 550 kWe) stay within 1% between the classes'
    # midpoints, and within 2% at the model's ends (1.7% at 1 kW, 1.5% at 1,000 kW)
    arith = [
        (n, m, r, s)
        for (n, _, r, s), m in zip(hs.G1_CLASSES, (10.0, 15.0, 60.0, 550.0), strict=True)
    ]
    a2, b2, _ = hs.fit_curve(arith)
    assert (a2, b2) == (pytest.approx(6130.7, abs=0.05), pytest.approx(0.9979, abs=5e-5))
    for kw in (10.0, 14.14, 44.72, 84.61, 125.35, 316.2):
        assert a2 * kw**b2 / (a * kw**b) == pytest.approx(1.0, abs=0.01)
    for kw in (1.0, 594.8, 1000.0):
        assert a2 * kw**b2 / (a * kw**b) == pytest.approx(1.0, abs=0.02)


def test_84_61_kw_is_515_695_installed_6_095_a_kw() -> None:
    """The capacity the run sizes is the one priced: 84.61 kW, on a supplied layout with access
    covered, costs USD 515,695 installed, USD 6,095/kW."""
    q = _q(
        84.61,
        design_flow_m3s=0.44,
        gross_head_m=36.3,
        penstock_m=500.0,
        layout="supplied",
        access="covered",
    )
    b = hs.bill(q, P)
    assert b.evaluated and b.curve_kw == 84.61
    assert b.installed_usd == pytest.approx(515_695.0, abs=1.0)
    assert b.installed_usd / 84.61 == pytest.approx(6_095.0, abs=0.5)
    # its lines are the component lines scaled by one factor, lives kept, O&M scaled
    comp = hs.component_bill(q, P)
    k = b.installed_usd / comp.installed_usd
    assert b.component_usd == pytest.approx(comp.installed_usd)
    for x, y in zip(b.lines, comp.lines, strict=True):
        # a scaled line keeps the component line's markup flag: The class rates hold no design,
        # feasibility or supervision cost, so block 6's soft-cost markup stays on them
        assert (x.item, x.quantity, x.life_years, x.markup_eligible) == (
            y.item,
            y.quantity,
            y.life_years,
            y.markup_eligible,
        )
        assert x.installed_usd == pytest.approx(y.installed_usd * k)
        assert x.om_usd_year == pytest.approx(y.om_usd_year * k)
        assert x.labour_usd == pytest.approx(y.labour_usd * k)
    assert any(x.markup_eligible for x in b.lines)
    # so block 6's markup reaches the curve's total in the NPC
    npc = hs.npc(b, 0.08, 25, 1.0, replacement_factor, annuity)
    assert hs.npc(b, 0.08, 25, 1.1895, replacement_factor, annuity) > npc * 1.1


def test_a_user_spur_keeps_its_own_price_beside_the_curve() -> None:
    # the track is outside the curve's scope: neither scaled nor marked up, as before
    q = _q(20.0, track_m=400.0, access="spur", layout="supplied")
    b, comp = hs.bill(q, P), hs.component_bill(q, P)
    track = next(x for x in b.lines if x.item == "track")
    assert track == next(x for x in comp.lines if x.item == "track")
    assert not track.markup_eligible and track.installed_usd > 0
    scaled = sum(x.installed_usd for x in b.lines if x.item != "track")
    assert scaled == pytest.approx(b.curve_usd)


def test_the_total_rises_with_size_and_never_steps() -> None:
    """No larger scheme costs less in total than a smaller one. On the curve the class edges are no
    step: 10 to 11 kWe and 100 to 101 kWe rise by about 10% and 1%, where the class table fell from
    100,830 to 61,545 and tripled."""
    totals = [hs.bill(_q(kw), P).installed_usd for kw in np.linspace(1.0, 1000.0, 400)]
    assert all(b > a for a, b in itertools.pairwise(totals))
    t = {kw: hs.bill(_q(kw), P).installed_usd for kw in (10.0, 11.0, 100.0, 101.0)}
    assert t[11.0] / t[10.0] == pytest.approx(1.1, abs=0.001)
    assert t[101.0] / t[100.0] == pytest.approx(1.01, abs=0.0005)


def test_the_track_and_the_refusals_stay_as_they_were() -> None:
    """The user's incremental spur is outside the curve's scope (intake to terminals) and
    stays as priced; a bill the component model refuses is refused for the same reason; the
    half-bill case halves the curve's total."""
    spur = _q(20.0, track_m=400.0, access="spur")
    b, comp = hs.bill(spur, P), hs.component_bill(spur, P)
    track = next(x for x in b.lines if x.item == "track")
    assert track == next(x for x in comp.lines if x.item == "track")
    assert b.installed_usd == pytest.approx(
        P["hydro_curve_a"] * 20.0 ** P["hydro_curve_b"] + track.installed_usd
    )
    out = _q(1200.0)
    assert not hs.bill(out, P).evaluated
    assert hs.bill(out, P).reason == hs.component_bill(out, P).reason
    half = hs.bill(_q(20.0), {**P, "hydro_bill_factor": 0.5})
    assert half.installed_usd == pytest.approx(hs.bill(_q(20.0), P).installed_usd / 2)
    # a non-positive coefficient is refused before any arithmetic
    assert not hs.bill(_q(20.0), {**P, "hydro_curve_b": 0.0}).evaluated


def test_the_record_prints_the_curve_and_the_label() -> None:
    b = hs.bill(_q(84.61), P)
    rec = hs.bill_record(b, 1.19, 1.0)
    c = rec["curve"]
    assert c["kw_priced"] == 84.61 and c["installed_usd"] == pytest.approx(515_694.67, abs=0.01)
    assert c["usd_per_kw"] == pytest.approx(6_094.96, abs=0.01)
    assert c["misfit"] == [0.6, 2.16] and c["tested"] == [0.38, 2.32]
    assert rec["label"] == hs.PROVISIONAL
