"""Known answers from the wind and hybrid specs and the hybrid costs."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest

from gisele.core.block6 import supply as s6
from gisele.core.block6 import tie as tl
from gisele.core.block6 import wind_supply as ws
from gisele.core.block7.pricing import pole_unit, transformer_cost
from gisele.core.costs import parse_catalogue
from gisele.core.finance import discount_rate
from gisele.core.params import resolve, values
from gisele.core.types import Tag, Value

ROOT = Path(__file__).resolve().parents[2]
CATALOGUE = parse_catalogue(
    (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
)
FIXTURE = ROOT / "tests/fixtures/typical_year_supply.parquet"
DIESEL = Value(value=1.82, unit="USD/l", tag=Tag.PROXY)
HOURS = np.arange(8760)


def num(v: Value) -> float:
    """A stored Value as a number."""
    assert isinstance(v.value, (int, float))
    return float(v.value)


def _inputs(**kw: object) -> s6.SupplyInputs:
    t = pq.read_table(FIXTURE)
    base = {
        "resolution": "representative",
        "site_id": "village",
        "load_by_year": {6: t["load_kw"].to_numpy().astype(np.float64)},
        "pv_per_kwp": t["pv_kw_per_kwp"].to_numpy().astype(np.float64),
        "catalogue": CATALOGUE,
        "diesel_usd_l": DIESEL,
        "discount_rate": discount_rate("investor"),
    }
    base.update(kw)
    return s6.SupplyInputs(**base)


def _class(profile: np.ndarray, name: str = "20 kW", hub: float = 24.0) -> ws.WindClass:
    return ws.WindClass(
        name=name,
        rated_kw=float(name.split()[0]),
        hub_m=hub,
        hub_mean_ms=6.0,
        capacity_factor=float(profile.mean()),
        profile=profile,
    )


# windy at night, when the sun is down: a 35% factor
WINDY = np.clip(0.35 + 0.3 * np.cos(2 * np.pi * (HOURS % 24) / 24), 0.0, 1.0)
CALM = np.zeros(8760)


def _case(placement: str, profile: np.ndarray, distance: float = 0.0) -> ws.WindCase:
    return ws.WindCase(
        placement=placement,
        label="optimistic case" if placement == "windiest" else "at the plot",
        distance_m=distance,
        classes=(_class(profile),),
    )


@pytest.fixture(scope="module")
def off() -> s6.SupplyResult:
    return s6.run_supply(_inputs())


def test_off_writes_nothing_of_wind(off: s6.SupplyResult) -> None:
    dumped = off.model_dump(mode="json")
    assert "wind" not in dumped
    assert "wind_kw" not in dumped["sizes"]
    assert not set(ws.PARAM_KEYS) & set(dumped["parameters"])
    assert "npc_per_wind_kw" not in dumped["unit_costs"]
    assert off.code_version == s6.OFF_OUTPUT_VERSION == "block6/37"
    assert "wind_search_s" not in off.timings
    assert any("wind is not sized" in n for n in off.notes)


def test_a_wind_input_with_no_case_keeps_its_bytes_and_version() -> None:
    """Wind's reading is on by default."""
    r = s6.run_supply(_inputs(wind=ws.WindInputs(default=None, optimistic=None)))
    assert r.code_version == s6.WIND_OUTPUT_VERSION == "block6/37"
    assert s6.TIE_OUTPUT_VERSION == "block6/39" and s6.CODE_VERSION == "block6/50"


def test_a_calm_default_case_leaves_the_sizes_of_the_switch_off(off: s6.SupplyResult) -> None:
    on = s6.run_supply(_inputs(wind=ws.WindInputs(default=_case("plot", CALM), optimistic=None)))
    assert on.code_version == s6.TIE_OUTPUT_VERSION == "block6/39"
    assert num(on.sizes["wind_kw"]) == 0.0
    # none built holds no wind column, so the sizing is the switch-off's exactly (step 3)
    for k in ("pv_kwp", "battery_kwh_usable", "battery_inverter_kw", "genset_kw"):
        assert num(on.sizes[k]) == num(off.sizes[k])
    assert set(ws.PARAM_KEYS) <= set(on.parameters)
    assert on.wind["optimistic"]["status"] == "none"
    d = on.wind["default"]
    assert d["status"] == "none_built" and d["units"] == 0 and d["turbine_class"] is None
    assert d["note"] == ws.NONE_BUILT_PLOT
    srch = d["search"]
    # the relaxed LP leaves the class at zero, so every count is skipped on the bound:
    # the zero case and the relaxed solve, two solves in all
    assert srch["classes"][0]["relaxed_kw"] == 0.0
    assert {c["ground"] for c in srch["classes"][0]["candidates"]} == {"bound"}
    assert srch["solves"] == 2
    assert srch["chosen"]["status"] == "none_built"
    assert "wind_search_s" in on.timings


CHEAP = {"block6.wind_price_small_usd_kw": 1500.0}


@pytest.fixture(scope="module")
def windy() -> s6.SupplyResult:
    return s6.run_supply(
        _inputs(
            resolution="full",
            assumptions=CHEAP,
            wind=ws.WindInputs(default=_case("plot", WINDY), optimistic=None),
        )
    )


def test_a_windy_default_case_sizes_wind_and_balances_every_hour(windy: s6.SupplyResult) -> None:
    kw = num(windy.sizes["wind_kw"])
    assert 0 < kw <= 100.0 + 1e-6  # the D cap
    d = windy.dispatch
    served = (
        d["pv_used_kw"]
        + d["wind_used_kw"]
        + d["battery_discharge_kw"]
        - d["battery_charge_kw"]
        + d["genset_kw"]
        + d["unserved_kw"]
    )
    assert np.allclose(served, d["load_kw"], atol=1e-6)
    assert np.allclose(d["wind_used_kw"] + d["wind_curtailed_kw"], d["wind_available_kw"])
    assert (d["wind_curtailed_kw"] >= -1e-12).all() and (d["pv_curtailed_kw"] >= -1e-12).all()
    e = windy.energy_kwh
    assert num(e["wind_used"]) + num(e["wind_curtailed"]) == pytest.approx(
        num(e["wind_available"]), abs=0.01
    )
    rec = windy.wind["default"]
    assert rec["kw"] == pytest.approx(kw, abs=1e-9)
    # whole machines: an integer count of the 20 kW class
    assert rec["status"] == "built" and rec["turbine_class"] == "20 kW"
    assert rec["units"] >= 1 and rec["units"] * 20.0 == kw
    assert rec["classes"][0]["units"] == rec["classes"][0]["turbines_equivalent"] == rec["units"]
    assert rec["price_usd_kw"] == 1500.0
    assert num(windy.npc["wind"]) > 0
    assert "npc_per_wind_kw" in windy.unit_costs
    assert windy.unit_costs["wind_usd_kw"].value == 1500.0
    assert windy.unit_costs["wind_price_installed"].value is True


def test_wind_never_counts_toward_the_power_floor(windy: s6.SupplyResult) -> None:
    firm = windy.power_floor.get("firm_kw")
    firm = getattr(firm, "value", firm)
    if isinstance(firm, dict):
        firm = firm.get("value")
    if firm is not None:
        inv = num(windy.sizes["battery_inverter_kw"])
        gen = num(windy.sizes["genset_kw"])
        assert float(firm) == pytest.approx(inv + gen, abs=1e-3)
    assert windy.wind["firm"] == ws.FIRM


def _sides(inp: s6.SupplyInputs) -> dict[str, Any]:
    """The wind check's side cases on these inputs (block6/32): the run sized as the pages
    size it, then the optimistic case and the low-price sensitivity on it."""
    out = s6.run_supply(replace(inp, wind_sides_only=True))
    assert out.wind is not None
    assert set(out.wind) <= {"optimistic", "low_price"}
    return dict(out.wind)


def test_the_optimistic_case_never_moves_the_default(windy: s6.SupplyResult) -> None:
    """Since block6/32 the case is sized after the pages, by the wind check, and block 6 says so."""
    inp = _inputs(
        resolution="full",
        assumptions=CHEAP,
        wind=ws.WindInputs(
            default=_case("plot", WINDY), optimistic=_case("windiest", WINDY * 1.2, 1500.0)
        ),
    )
    both = s6.run_supply(inp)
    a, b = windy.model_dump(mode="json"), both.model_dump(mode="json")
    a.pop("timings", None), b.pop("timings", None)
    wa, wb = a.pop("wind"), b.pop("wind")
    a["solve"].pop("fixed_point_passes", None), b["solve"].pop("fixed_point_passes", None)
    assert a == b
    assert wa["default"] == wb["default"]
    assert wb["optimistic"] == {
        "label": ws.OPTIMISTIC,
        "status": ws.AFTER_PAGES,
        "note": ws.OPTIMISTIC_AFTER_PAGES,
    }
    assert wb["low_price"]["status"] == ws.AFTER_PAGES
    assert "not evaluated yet" in wb["optimistic"]["note"]
    opt = _sides(inp)["optimistic"]
    assert opt["label"] == "optimistic case" and opt["status"] == "computed"
    # The tie's scope beside the case it prices
    assert opt["tie_scope"] == ws.TIE_SCOPE and "loss-free" in ws.TIE_SCOPE
    on = opt["branches"][1]
    # the case's machines are the search's choice, with the tie rated from the wind built
    assert opt["chosen"] == "wind" and opt["units"] >= 1
    assert on["npc_usd"] == pytest.approx(on["plant_npc_usd"] + on["tie_npc_usd"], abs=0.02)
    tie = opt["tie_line"]
    assert tie["kind"] == "MV" and tie["transformers"] == 2
    assert tie["power_kw"] == opt["sizes"]["wind_kw"] == 20.0 * opt["units"]
    assert tie["transformer_kva"] == tl.end_rating(tie["power_kw"] / 0.9, 0.8)
    # the tie stepped with the count in the search: each candidate carries its own tie's NPC
    steps = {c["units"]: c["step_usd"] for c in opt["search"]["classes"][0]["candidates"]}
    assert steps[opt["units"]] == pytest.approx(on["tie_npc_usd"], abs=0.02)


def test_a_calm_windiest_cell_buys_no_tie_line() -> None:
    inp = _inputs(wind=ws.WindInputs(default=None, optimistic=_case("windiest", CALM, 800.0)))
    r = s6.run_supply(inp)
    assert r.wind["optimistic"]["status"] == ws.AFTER_PAGES
    # no case at the plot, so no low-price sensitivity, in block 6 or the check
    assert "low_price" not in r.wind
    sides = _sides(inp)
    assert "low_price" not in sides
    opt = sides["optimistic"]
    assert opt["branches"][1]["wind_kw"] == 0.0
    # none built: the table reads "none built", never USD 0
    assert opt["branches"][1]["status"] == "none_built"
    assert opt["branches"][1]["tie_npc_usd"] is None and opt["branches"][1]["npc_usd"] is None
    assert opt["tie_line"]["kind"] == "none" and opt["tie_line"]["capex_usd"] == 0.0
    assert opt["chosen"] == "no wind"
    assert opt["sizes"]["wind_kw"] == 0.0
    # and the text names one machine of the smallest passing class's tie (800 m, LV)
    nb = opt["none_built"]
    assert nb["smallest_class"] == "20 kW"
    assert nb["one_machine_tie"]["kind"] == "LV" and nb["one_machine_tie"]["power_kw"] == 20.0
    usd = nb["one_machine_tie"]["block6_capex_usd"]
    assert nb["text"] == (
        "No wind was built in this case, so it buys no tie line. One machine of the smallest "
        f"passing class would need a tie line costing USD {usd:,.0f}."
    )
    # with no default wind the no-wind branch is the run's own sizing
    assert opt["branches"][0]["npc_usd"] == pytest.approx(
        num(r.npc["total"]) + num(r.npc["lost_load_penalty"]), abs=0.02
    )
    assert r.wind["default"]["kw"] == 0.0


def test_missing_wind_reads_null_with_its_reason_not_zero() -> None:
    why = "not evaluated: 20 kW: passes the entry rule but has no hourly wind"
    r = s6.run_supply(
        _inputs(
            wind=ws.WindInputs(
                default=None, optimistic=None, missing=(("plot", why), ("windiest", why))
            )
        )
    )
    assert r.wind["default"] == {
        "placement": "plot",
        "kw": None,
        "status": "not_evaluated",
        "note": why,
    }
    assert r.wind["optimistic"]["status"] == "not_evaluated"
    assert r.wind["optimistic"]["note"] == why
    calm = s6.run_supply(_inputs(wind=ws.WindInputs(default=None, optimistic=None)))
    assert calm.wind["default"]["kw"] == 0.0 and calm.wind["default"]["status"] == "no_pass"
    assert calm.wind["optimistic"]["status"] == "none"


def test_a_failing_optimistic_case_leaves_the_default_and_the_run(
    windy: s6.SupplyResult, monkeypatch: pytest.MonkeyPatch
) -> None:

    def broken(*_a: object, **_k: object) -> dict[str, object]:
        raise KeyError("the tie line's row minigrid_mv_line_11kv is not in the cost catalogue")

    monkeypatch.setattr(tl, "rated_tie", broken)
    inp = _inputs(
        resolution="full",
        assumptions=CHEAP,
        wind=ws.WindInputs(
            default=_case("plot", WINDY), optimistic=_case("windiest", WINDY * 1.2, 1500.0)
        ),
    )
    both = s6.run_supply(inp)
    opt = _sides(inp)["optimistic"]
    assert opt["status"] == "not_evaluated" and "KeyError" in opt["note"]
    assert "the default case stands" in opt["note"]
    a, b = windy.model_dump(mode="json"), both.model_dump(mode="json")
    for d in (a, b):
        d.pop("timings", None)
        d["solve"].pop("fixed_point_passes", None)
    wa, wb = a.pop("wind"), b.pop("wind")
    assert a == b and wa["default"] == wb["default"]


def test_the_affordability_loops_passes_skip_the_optimistic_case() -> None:
    r = s6.run_supply(
        _inputs(
            lite=True,
            wind=ws.WindInputs(default=None, optimistic=_case("windiest", WINDY, 800.0)),
        )
    )
    assert r.wind["optimistic"]["status"] == "not_computed"


P = values(resolve(s6.PARAMS, None, "block6"))


def test_the_tie_line_is_lv_to_1_km_and_mv_with_two_transformers_beyond() -> None:
    """1,000 m selects LV, 1,001 m MV with a transformer at each end."""
    costs = {k: float(v.value("central")) for k, v in CATALOGUE.items()}
    lv = ws.tie_line(1000.0, 100.0, CATALOGUE, P)
    assert lv["kind"] == "LV" and lv["transformers"] == 0
    assert lv["poles"] == 25
    assert lv["capex_usd"] == pytest.approx(
        1000.0 * costs["lv_abc_4x95"] + 25 * pole_unit(costs), abs=0.01
    )
    mv = ws.tie_line(1001.0, 100.0, CATALOGUE, P)
    assert mv["kind"] == "MV" and mv["transformers"] == 2
    kva = math.ceil(100.0 / 0.9)
    assert mv["transformer_kva"] == kva
    assert mv["capex_usd"] == pytest.approx(
        1.001 * costs["minigrid_mv_line_11kv"] + 2 * transformer_cost(kva, costs), abs=0.01
    )
    assert "straight-line" in mv["basis"]


def test_a_line_priced_as_an_installed_total_takes_no_second_markup() -> None:
    costs = {k: float(v.value("central")) for k, v in CATALOGUE.items()}
    row = "minigrid_mv_line_11kv"
    sourced = {**CATALOGUE, row: replace(CATALOGUE[row], status="sourced")}
    mv = ws.tie_line(1001.0, 100.0, sourced, P)
    line = 1.001 * costs[row]
    transformers = 2 * transformer_cost(math.ceil(100.0 / 0.9), costs)
    assert mv["installed_total_rows"] == [row]
    assert mv["installed_total_usd"] == pytest.approx(line, abs=0.01)
    assert mv["hardware_usd"] == pytest.approx(transformers, abs=0.01)
    assert mv["capex_usd"] == pytest.approx(line + transformers, abs=0.01)
    pr = s6.prices(CATALOGUE, P)
    assert s6.tie_capex(mv, pr.markup) == pytest.approx(pr.markup * transformers + line, abs=0.02)
    assert s6.tie_capex({"hardware_usd": 0.0, "installed_total_usd": 100.0}, 1.2) == 100.0
    assert s6.tie_capex({"hardware_usd": 100.0, "installed_total_usd": 0.0}, 1.2) == 120.0
    # a placeholder row is hardware, marked up as block 8 marks it up; so is the LV line
    plain = ws.tie_line(1001.0, 100.0, CATALOGUE, P)
    assert CATALOGUE[row].status != "sourced"
    assert plain["installed_total_usd"] == 0.0 and plain["installed_total_rows"] == []
    assert plain["hardware_usd"] == pytest.approx(plain["capex_usd"], abs=0.01)
    lv = ws.tie_line(1000.0, 100.0, sourced, P)
    assert lv["installed_total_usd"] == 0.0
    assert lv["hardware_usd"] == pytest.approx(lv["capex_usd"], abs=0.01)


def test_the_wind_om_share_sits_on_installed_capex_in_both_blocks() -> None:
    """Block 8's side is `test_block8_wind`."""
    pr = s6.prices(CATALOGUE, P)
    r, n = 0.1, 20
    money = s6.Money(rate=r, years=n, diesel_usd_l=1.0, peak_kw=10.0)
    af = s6.annuity(r, n)
    hw = CATALOGUE["wind_small"].value("central")
    labour = CATALOGUE["installation_labour"].value("central") / 100.0
    capex_part = pr.markup * hw * s6.replacement_factor(float(P["wind_life_years"]), n, r)
    om_year = (s6.wind_npc_per_kw(CATALOGUE, P, pr, money) - capex_part) / af
    assert om_year == pytest.approx(hw * (1 + labour) * float(P["wind_om_share"]))
    assert s6.installed_share(CATALOGUE) == pytest.approx(1 + labour)
    assert om_year / hw * 100.0 == pytest.approx(100.0 * (1 + labour) * 0.02)


def test_the_wind_price_is_the_catalogues_row_over_its_life_with_its_om() -> None:
    pr = s6.prices(CATALOGUE, P)
    money = s6.Money(rate=0.1, years=20, diesel_usd_l=1.0, peak_kw=10.0)
    capex = pr.markup * 3500.0
    installed = 3500.0 * (1 + CATALOGUE["installation_labour"].value("central") / 100.0)
    expect = capex * s6.replacement_factor(20.0, 20, 0.1) + installed * 0.02 * s6.annuity(0.1, 20)
    assert s6.wind_npc_per_kw(CATALOGUE, P, pr, money) == pytest.approx(expect)
    # a 15-year life buys a second package and credits its salvage
    p15 = {**P, "wind_life_years": 15.0}
    assert s6.wind_npc_per_kw(CATALOGUE, p15, pr, money) > expect


def test_one_class_at_a_time_in_whole_machines_under_the_cap() -> None:
    """Mixed classes wait: one class is built, in whole machines its cap admits, the 50 kW class at
    the commercial price and none of it under a 45 kW cap."""
    two = ws.WindCase(
        placement="plot",
        label="at the plot",
        distance_m=0.0,
        classes=(_class(WINDY, "20 kW", 24.0), _class(np.clip(WINDY * 1.1, 0, 1), "50 kW", 36.0)),
    )
    capped = s6.run_supply(
        _inputs(
            assumptions={**CHEAP, "block6.wind_max_kw": 45.0},
            wind=ws.WindInputs(default=two, optimistic=None),
        )
    )
    rows = capped.wind["default"]["classes"]
    assert [r["turbine_class"] for r in rows] == ["20 kW", "50 kW"]
    assert sum(1 for r in rows if r["kw"] > 0) <= 1
    assert sum(r["kw"] for r in rows) == num(capped.sizes["wind_kw"])
    assert num(capped.sizes["wind_kw"]) in (0.0, 20.0, 40.0)
    by = {c["turbine_class"]: c for c in capped.wind["default"]["search"]["classes"]}
    assert by["20 kW"]["admissible"] == 2 and by["50 kW"]["admissible"] == 0
    assert by["20 kW"]["price_usd_kw"] == 1500.0
    assert by["50 kW"]["price_usd_kw"] == 8001.39  # the commercial band


def test_the_critical_replay_is_not_evaluated_with_wind_sized() -> None:
    t = pq.read_table(FIXTURE)
    load = t["load_kw"].to_numpy().astype(np.float64)
    r = s6.run_supply(
        _inputs(
            resolution="full",
            assumptions={**CHEAP, "block6.critical_priority": True},
            critical_by_year={6: load * 0.1},
            wind=ws.WindInputs(default=_case("plot", WINDY), optimistic=None),
        )
    )
    if num(r.sizes["wind_kw"]) > 1e-6:
        assert r.critical["priority"]["status"] == "not_evaluated"


def test_full_year_sizing_with_wind_keeps_the_calm_hours() -> None:
    """On the full year the sizes are solved on all 8,760 hours (the default resolution), wind's
    calm hours among them."""
    r = s6.run_supply(
        _inputs(
            resolution="full",
            assumptions=CHEAP,
            wind=ws.WindInputs(default=_case("plot", WINDY), optimistic=None),
        )
    )
    assert r.status == "computed"
    assert r.wind["default"]["units"] >= 1
    assert r.solve["columns"] == 5 + 5 * 8760 + 1
    assert len(r.dispatch["wind_used_kw"]) == 8760


def test_replace_keeps_inputs_frozen() -> None:
    inp = _inputs()
    assert replace(inp, wind=None).wind is None


THREE = ws.WindCase(
    placement="plot",
    label="at the plot",
    distance_m=0.0,
    classes=(
        _class(np.clip(WINDY * 0.9, 0, 1), "5 kW", 18.0),
        _class(WINDY, "20 kW", 24.0),
        _class(np.clip(WINDY * 1.1, 0, 1), "50 kW", 36.0),
    ),
)


@pytest.mark.parametrize(
    "prices",
    [
        {"block6.wind_price_small_usd_kw": 1500.0, "block6.wind_price_large_usd_kw": 1200.0},
        {"block6.wind_price_small_usd_kw": 2600.0, "block6.wind_price_large_usd_kw": 2400.0},
        {"block6.wind_price_small_usd_kw": 900.0, "block6.wind_price_large_usd_kw": 3000.0},
    ],
)
def test_the_pruned_search_picks_the_brute_forces_machines_over_27_counts_and_zero(
    prices: dict[str, float],
) -> None:
    """The pruned search and every count solved pick the same class, count and cost; the pruned one
    solves fewer, and its record says on which ground each count was skipped."""
    base = {"resolution": "representative", "assumptions": prices}
    pruned = s6.run_supply(_inputs(**base, wind=ws.WindInputs(default=THREE, optimistic=None)))
    brute = s6.run_supply(
        _inputs(**base, wind_exhaustive=True, wind=ws.WindInputs(default=THREE, optimistic=None))
    )
    a, b = pruned.wind["default"]["search"], brute.wind["default"]["search"]
    assert sum(c["admissible"] for c in b["classes"]) == 27
    assert all(x["ground"] == "solved" for c in b["classes"] for x in c["candidates"])
    assert a["chosen"] == b["chosen"]
    assert a["solves"] < b["solves"]
    assert {x["ground"] for c in a["classes"] for x in c["candidates"]} <= set(s6.wu.GROUNDS)
    # a solved count costs the same in both, to the cent
    cost = {
        (c["turbine_class"], x["units"]): x["cost_usd"]
        for c in b["classes"]
        for x in c["candidates"]
    }
    for c in a["classes"]:
        for x in c["candidates"]:
            if x["cost_usd"] is not None:
                assert x["cost_usd"] == pytest.approx(
                    cost[(c["turbine_class"], x["units"])], abs=0.01
                )
    assert num(pruned.sizes["wind_kw"]) == num(brute.sizes["wind_kw"])


def test_with_whole_generators_every_count_is_solved_and_diesel_is_chosen_again_each_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The every-count search ranks on the replayed cost and solves every count the cap admits, and
    each of its solves runs the whole-unit frontier. Since E2 it runs in block 6's background check,
    or in the pages with `wind_search_every_count`."""
    from gisele.core.block6 import supply as sup

    frontiers = 0
    real = sup.genset_frontier

    def counted(*a: object, **k: object) -> list[sup.GensetCombination]:
        nonlocal frontiers
        frontiers += 1
        return real(*a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(sup, "genset_frontier", counted)
    r = s6.run_supply(
        _inputs(
            resolution="representative",
            assumptions={
                **CHEAP,
                "block6.genset_units": True,
                "block6.wind_search_every_count": True,
            },
            wind=ws.WindInputs(default=_case("plot", WINDY), optimistic=None),
        )
    )
    srch = r.wind["default"]["search"]
    assert srch["ranking"] == ws.RANK_REPLAY
    cls = srch["classes"][0]
    assert cls["admissible"] == 5
    assert [x["ground"] for x in cls["candidates"]] == ["solved"] * 5
    # the zero case, the relaxed solve and five counts
    assert srch["solves"] == 7
    assert frontiers >= srch["solves"]


def test_the_sensitivities_and_the_frontier_carry_the_wind_they_hold(
    windy: s6.SupplyResult, off: s6.SupplyResult
) -> None:
    """The sensitivity and frontier rows show the wind each holds, the run's machines, and a run
    without wind writes no wind key."""
    kw = float(windy.sizes["wind_kw"].value or 0.0)  # type: ignore[arg-type]
    assert kw > 0 and windy.sensitivities
    for row in windy.sensitivities:
        assert row.wind_kw == pytest.approx(kw, abs=1e-3) and row.biomass_kw is None
    for f in windy.frontier:
        assert f.wind_kw == pytest.approx(kw, abs=1e-3) if f.feasible else f.wind_kw is None
    dumped = off.model_dump(mode="json")
    assert all("wind_kw" not in r for r in dumped["sensitivities"])
    assert all("wind_kw" not in f for f in dumped["frontier"])


# ----------------------------------------------------------- E2: the pages and the check


def test_the_pages_search_ranks_on_the_lp_with_whole_units_on() -> None:
    """E2: with whole generator units on, the default, the pages' search still solves its candidates
    with the generator continuous, so it ranks on the LP's own objective and both grounds hold; the
    run is then sized holding the machines it chose, with whole units."""
    r = s6.run_supply(
        _inputs(
            resolution="representative",
            assumptions=CHEAP,
            wind=ws.WindInputs(default=_case("plot", WINDY), optimistic=None),
        )
    )
    assert r.genset_units["on"].value is True
    srch = r.wind["default"]["search"]
    assert srch["ranking"] == ws.RANK_LP
    grounds = {x["ground"] for c in srch["classes"] for x in c["candidates"]}
    assert grounds & {"bound", "convexity"}
    assert srch["solves"] < 7
    assert "wind_search_s" in r.timings


def test_the_background_check_solves_every_count_and_sizes_nothing() -> None:
    """E2: block 6's background check runs the every-count search alone (`wind_check_only`):
    the replayed cost, every count solved, its record returned with no sizing."""
    base = _inputs(
        resolution="representative",
        assumptions=CHEAP,
        wind=ws.WindInputs(default=_case("plot", WINDY), optimistic=None),
    )
    chk = s6.run_supply(replace(base, wind_check_only=True))
    srch = chk.wind["default"]["search"]
    assert srch["ranking"] == ws.RANK_REPLAY
    assert [x["ground"] for x in srch["classes"][0]["candidates"]] == ["solved"] * 5
    assert not chk.sizes
    assert "wind_check_s" in chk.timings
    # the pages' search and the check agree on the machines here
    pages = s6.run_supply(base).wind["default"]["search"]["chosen"]
    assert (srch["chosen"]["turbine_class"], srch["chosen"]["units"]) == (
        pages["turbine_class"],
        pages["units"],
    )


def test_a_pass_holding_machines_by_class_and_count_prices_them_and_never_searches() -> None:
    """E2: the affordability loop's passes hand block 6's machines in by class and count
    (`runner.wind_held`); block 6 prices them as its search does and sizes holding them."""
    base = _inputs(
        resolution="representative",
        assumptions=CHEAP,
        wind=ws.WindInputs(default=_case("plot", WINDY), optimistic=None),
    )
    searched = s6.run_supply(base)
    d = searched.wind["default"]
    held = s6.WindHeld(
        turbine_class=d["turbine_class"],
        rated_kw=0.0,
        units=int(d["units"]),
        price_usd_kw=s6.UNPRICED,
        npc_per_kw=s6.UNPRICED,
        record=d["search"],
    )
    passed = s6.run_supply(replace(base, wind_held=held))
    assert "wind_search_s" not in passed.timings
    assert num(passed.sizes["wind_kw"]) == num(searched.sizes["wind_kw"])
    assert num(passed.sizes["pv_kwp"]) == num(searched.sizes["pv_kwp"])
    if d["units"]:
        assert passed.unit_costs["wind_usd_kw"].value == searched.unit_costs["wind_usd_kw"].value


def _record() -> dict[str, object]:
    return {
        "zero_usd": 1000.0,
        "chosen": {"turbine_class": "20 kW", "units": 2, "kw": 40.0, "cost_usd": 980.0},
        "classes": [
            {
                "turbine_class": "20 kW",
                "rated_kw": 20.0,
                "candidates": [
                    {"units": 1, "kw": 20.0, "cost_usd": 990.0, "ground": "solved"},
                    {"units": 2, "kw": 40.0, "cost_usd": 980.0, "ground": "solved"},
                    {"units": 3, "kw": 60.0, "cost_usd": None, "ground": "bound"},
                ],
            },
            {
                "turbine_class": "50 kW",
                "rated_kw": 50.0,
                "candidates": [{"units": 1, "kw": 50.0, "cost_usd": 985.0, "ground": "solved"}],
            },
        ],
    }


def test_the_runner_up_is_the_cheapest_other_solved_candidate() -> None:
    assert s6.wind_runner_up(_record()) == ("50 kW", 1)
    only = {**_record(), "classes": [], "zero_usd": None}
    assert s6.wind_runner_up(only) is None


def test_the_check_sentence_counts_the_full_year() -> None:
    """The check's verdict reads the machines the full year kept: where it kept the
    runner-up, the page names it and the gap is the full year's."""
    pages = {"chosen": {"turbine_class": "20 kW", "units": 2, "kw": 40.0}}
    year = {
        "status": "computed",
        "days_choice": {"turbine_class": "20 kW", "units": 2, "replayed_npc_usd": 5000.0},
        "runner_up": {"turbine_class": "50 kW", "units": 1, "replayed_npc_usd": 4800.0},
        "kept": {"turbine_class": "50 kW", "units": 1},
        "swapped": True,
        "margin_usd": 200.0,
    }
    rec = ws.check_record(pages, {**_record(), "full_year": year}, 1.0)
    assert rec["agrees"] is False and rec["gap_usd"] == 200.0 and rec["gap_basis"] == "full year"
    assert (rec["check"]["turbine_class"], rec["check"]["units"]) == ("50 kW", 1)
    assert (
        "chose 1 machine of 50 kW where this page's quick search chose 2 machines of 20 kW"
        in (rec["note"])
    )
    assert "USD 200 cheaper over the project" in rec["note"]
    kept = {**year, "kept": {"turbine_class": "20 kW", "units": 2}, "swapped": False}
    same = ws.check_record(pages, {**_record(), "full_year": kept}, 1.0)
    assert same["agrees"] is True
    assert same["note"].endswith(
        "chose the same machines: 2 machines of 20 kW. Over the full year they cost USD 200 "
        "less than the next best, 1 machine of 50 kW."
    )


def test_the_full_year_tie_goes_to_fewer_installed_kw() -> None:
    """A tie goes to fewer installed kW."""
    costs = {("50 kW", 1): 4800.004, ("20 kW", 2): 4800.0}
    kw = {("50 kW", 1): 50.0, ("20 kW", 2): 40.0}
    assert s6.full_year_kept(costs, kw) == ("20 kW", 2)
    # and a real difference in cost still decides
    assert s6.full_year_kept({**costs, ("20 kW", 2): 4801.0}, kw) == ("50 kW", 1)


def test_the_gap_is_priced_against_the_machines_the_sentence_names() -> None:
    """Both now come from the days ranking for the machines the sentence names."""
    pages = {"chosen": {"turbine_class": "20 kW", "units": 1, "kw": 20.0}}
    year = {
        "status": "computed",
        "days_choice": {"turbine_class": "20 kW", "units": 2, "replayed_npc_usd": 5000.0},
        "runner_up": {"turbine_class": "50 kW", "units": 1, "replayed_npc_usd": 4800.0},
        "kept": {"turbine_class": "50 kW", "units": 1},
        "swapped": True,
        "margin_usd": 200.0,
    }
    rec = ws.check_record(pages, {**_record(), "full_year": year}, 1.0)
    assert rec["gap_basis"] == "representative days"
    assert rec["gap_usd"] == 5.0 and rec["check"]["cost_usd"] == 985.0
    assert (
        "chose 1 machine of 50 kW where this page's quick search chose 1 machine of 20 kW, "
        "USD 5 cheaper over the project" in rec["note"]
    )


def test_the_background_check_compares_its_two_best_on_the_full_year() -> None:
    """On the full year the check sizes its days choice and runner-up, each holding its
    machines with whole generator units, and keeps the cheaper on the replayed cost."""
    base = _inputs(
        resolution="full",
        assumptions=CHEAP,
        wind=ws.WindInputs(default=_case("plot", WINDY), optimistic=None),
    )
    chk = s6.run_supply(replace(base, wind_check_only=True))
    srch = chk.wind["default"]["search"]
    year = srch["full_year"]
    assert year["status"] == "computed", year
    win = (srch["chosen"]["turbine_class"], srch["chosen"]["units"])
    assert (year["days_choice"]["turbine_class"], year["days_choice"]["units"]) == (
        win[0] if win[1] else None,
        win[1],
    )
    costs = {
        (s["turbine_class"], s["units"]): s["replayed_npc_usd"]
        for s in (year["days_choice"], year["runner_up"])
    }
    assert costs[(year["kept"]["turbine_class"], year["kept"]["units"])] == min(costs.values())
    assert year["margin_usd"] == round(abs(costs.popitem()[1] - costs.popitem()[1]), 2)
    assert "wind_full_year_s" in chk.timings and not chk.sizes
