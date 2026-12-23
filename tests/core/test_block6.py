"""Block 6, the preview engine."""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import pytest

from gisele.core.block6 import lp
from gisele.core.block6 import supply as s6
from gisele.core.canonical import digest
from gisele.core.costs import parse_catalogue
from gisele.core.finance import discount_rate, is_placeholder
from gisele.core.types import Tag, Value

ROOT = Path(__file__).resolve().parents[2]
# fixed prices for these tests, apart from the catalogue the tool ships
CATALOGUE = parse_catalogue((ROOT / "tests/fixtures/cost_catalogue_block6.csv").read_text())
FIXTURE = ROOT / "tests/fixtures/typical_year_supply.parquet"
DIESEL = Value(value=1.82, unit="USD/l", tag=Tag.PROXY)
# The battery life and power floor tests check the preview's own rules, so they name ageing off
# (tests/core/test_asset_ageing.py covers it)
NO_AGEING = {"ws05.asset_ageing_enabled": False}


def test_catalogue_parses_lifetimes_in_years_or_cycles() -> None:
    lfp = CATALOGUE["life_battery_lfp"]
    assert (lfp.low, lfp.central, lfp.high) == (8.0, 10.0, 15.0)
    assert lfp.cycles == (3000.0, 4500.0, 6000.0)
    assert CATALOGUE["pv_module"].value("high") == 0.35
    assert CATALOGUE["pv_module"].tag == Tag.DEFAULT


def test_replacement_factor_by_hand() -> None:
    # bought at 0, 8 and 16; the last one has 4 of its 8 years left at year 20
    r = 0.10
    expected = 1 + 1.1**-8 + 1.1**-16 - (4 / 8) * 1.1**-20
    assert s6.replacement_factor(8, 20, r) == pytest.approx(expected, abs=1e-12)
    # longer than the project: one purchase, salvage of the unused years
    assert s6.replacement_factor(25, 20, r) == pytest.approx(1 - (5 / 25) * 1.1**-20, abs=1e-12)
    # an existing unit replaced at year 5, then every 8 years
    kept = 1.1**-5 + 1.1**-13 - ((13 + 8 - 20) / 8) * 1.1**-20
    assert s6.replacement_factor(8, 20, r, first=5) == pytest.approx(kept, abs=1e-12)
    assert s6.annuity(0.1, 20) == pytest.approx((1 - 1.1**-20) / 0.1)


def test_the_battery_is_replaced_at_its_calendar_or_cycle_life_whichever_first() -> None:
    """The preview replaces the battery at its calendar life or at its cycle life on its own
    cycle count, whichever comes first (`battery_life_years`, which MicroGridsPy's re-cost calls
    too)."""
    text = (ROOT / "packages/data/src/gisele/data/tables/cost_catalogue_v9.csv").read_text()
    row = "8 or 3000,10 or 4500,15 or 6000"
    assert row in text
    worn = parse_catalogue(text.replace(row, "8 or 1000,10 or 1500,15 or 2000"))
    base = s6.run_supply(_inputs(asset_ageing=NO_AGEING))
    short = s6.run_supply(_inputs(catalogue=worn, asset_ageing=NO_AGEING))
    for r, cycle_life in ((base, 4500.0), (short, 1500.0)):
        cycles = float(r.battery["equivalent_full_cycles_per_year"].value)  # type: ignore[arg-type]
        life = float(r.battery["life_years_from_dispatch"].value)  # type: ignore[arg-type]
        assert life == pytest.approx(min(10.0, cycle_life / cycles), abs=1e-3)
        # the costs use the lifetime fixed point's life, within its tolerance of the year's
        assert float(r.battery["life_years_used"].value) == pytest.approx(life, abs=0.25)  # type: ignore[arg-type]
    assert base.battery["life_years_used"].value == 10.0  # the calendar first
    assert float(short.battery["life_years_used"].value) < 5.0  # type: ignore[arg-type]
    per_kwh = {
        k: float(r.unit_costs["npc_per_battery_kwh"].value)  # type: ignore[arg-type]
        for k, r in (("base", base), ("short", short))
    }
    assert per_kwh["short"] > 1.5 * per_kwh["base"]


UNIT = lp.UnitNPC(
    pv_kwp=1000.0,
    battery_kwh=300.0,
    battery_inverter_kw=200.0,
    genset_kw=500.0,
    genset_kept_kw=100.0,
    energy_genset_kwh=5.0,
    unserved_kwh=50.0,
)
IDEAL = lp.Technology(eta_charge=1.0, eta_discharge=1.0, c_rate=10.0)


def test_two_days_on_the_generator_alone_by_hand() -> None:
    """B4: a constant 10 kW for 48 hours with no sun is the generator's: 10 kW and
    480 kWh, so the NPC is 10 x 500 + 480 x 5 to the cent."""
    load = np.full(48, 10.0)
    sol = lp.solve(load, np.zeros(48), UNIT, IDEAL, 0.0)
    assert sol.status == "Optimal"
    assert sol.genset_kw == pytest.approx(10.0, abs=1e-6)
    assert sol.pv_kwp == pytest.approx(0.0, abs=1e-9)
    assert sol.battery_kwh == pytest.approx(0.0, abs=1e-9)
    assert round(sol.objective, 2) == round(10 * 500.0 + 480 * 5.0, 2)


def test_two_days_on_sun_and_battery_by_hand() -> None:
    """B4: 1 kW all day, sun at full output for 12 hours, no generator worth buying:
    2 kWp (1 kW for the load, 1 kW to charge), 12 kWh to carry the night, a 1 kW
    inverter-charger. NPC 2 x 1000 + 12 x 300 + 1 x 200 to the cent."""
    load = np.ones(48)
    cf = np.tile(np.r_[np.zeros(6), np.ones(12), np.zeros(6)], 2)
    unit = lp.UnitNPC(**{**UNIT.__dict__, "genset_kw": 1e6, "energy_genset_kwh": 1e3})
    sol = lp.solve(load, cf, unit, IDEAL, 0.0)
    assert sol.status == "Optimal"
    assert sol.pv_kwp == pytest.approx(2.0, abs=1e-6)
    assert sol.battery_kwh == pytest.approx(12.0, abs=1e-6)
    assert sol.battery_inverter_kw == pytest.approx(1.0, abs=1e-6)
    assert sol.genset_kw == pytest.approx(0.0, abs=1e-9)
    assert round(sol.objective, 2) == (2 * 1000 + 12 * 300 + 1 * 200)


def test_matrix_lp_equals_the_pyomo_port() -> None:
    """The sparse-matrix model gives the optimum of the same model written in Pyomo,
    the form v0.7.2 used."""
    pyo = pytest.importorskip("pyomo.environ")
    rng = np.random.default_rng(3)
    hours = 24 * 5
    load = 5 + 3 * rng.random(hours)
    cf = np.tile(np.clip(np.sin(np.linspace(-np.pi / 2, 3 * np.pi / 2, 24)), 0, None), 5)
    tech = lp.Technology(eta_charge=0.95, eta_discharge=0.95, c_rate=0.5, genset_existing_kw=2.0)
    ours = lp.solve(load, cf, UNIT, tech, 0.02)

    m = pyo.ConcreteModel()
    t_ = range(hours)
    m.ppv, m.eb, m.pbi, m.pgn = (pyo.Var(domain=pyo.NonNegativeReals) for _ in range(4))
    m.pgk = pyo.Var(domain=pyo.NonNegativeReals, bounds=(0, 2.0))
    m.ch, m.dis, m.soc, m.gen = (pyo.Var(t_, domain=pyo.NonNegativeReals) for _ in range(4))
    m.un = pyo.Var(t_, domain=pyo.NonNegativeReals, bounds=lambda _m, t: (0, load[t]))
    m.bal = pyo.Constraint(
        t_, rule=lambda m, t: cf[t] * m.ppv + m.dis[t] - m.ch[t] + m.gen[t] + m.un[t] >= load[t]
    )
    m.dyn = pyo.Constraint(
        t_,
        rule=lambda m, t: m.soc[t] == m.soc[(t - 1) % hours] + 0.95 * m.ch[t] - m.dis[t] / 0.95,
    )
    m.smax = pyo.Constraint(t_, rule=lambda m, t: m.soc[t] <= m.eb)
    m.cmax = pyo.Constraint(t_, rule=lambda m, t: m.ch[t] <= m.pbi)
    m.dmax = pyo.Constraint(t_, rule=lambda m, t: m.dis[t] <= m.pbi)
    m.gmax = pyo.Constraint(t_, rule=lambda m, t: m.gen[t] <= m.pgn + m.pgk)
    m.crate = pyo.Constraint(expr=m.pbi <= 0.5 * m.eb)
    m.rel = pyo.Constraint(expr=sum(m.un[t] for t in t_) <= 0.02 * float(load.sum()))
    m.obj = pyo.Objective(
        expr=UNIT.pv_kwp * m.ppv
        + UNIT.battery_kwh * m.eb
        + UNIT.battery_inverter_kw * m.pbi
        + UNIT.genset_kw * m.pgn
        + UNIT.genset_kept_kw * m.pgk
        + sum(UNIT.energy_genset_kwh * m.gen[t] + UNIT.unserved_kwh * m.un[t] for t in t_)
    )
    pyo.SolverFactory("appsi_highs").solve(m)
    assert ours.objective == pytest.approx(pyo.value(m.obj), rel=1e-7)


def _typical_year() -> tuple[dict[int, np.ndarray], np.ndarray]:
    t = pq.read_table(FIXTURE)
    return {6: t["load_kw"].to_numpy().astype(np.float64)}, t["pv_kw_per_kwp"].to_numpy().astype(
        np.float64
    )


# The block 6 tests pin the fractional generator's numbers, so their inputs name whole units off
# unless a test asks: whole units are on by default from block6/26, and
# tests/core/test_block6_genset_units.py covers the default itself
OFF_UNITS = {"block6.genset_units": False}


def _inputs(**kw: object) -> s6.SupplyInputs:
    """The test village's inputs; representative days unless a test asks for the full year; whole
    generator units off unless the test's own assumptions name them."""
    loads, cf = _typical_year()
    kw = {**kw, "assumptions": {**OFF_UNITS, **dict(kw.get("assumptions") or {})}}  # type: ignore[arg-type]
    base = {
        "resolution": "representative",
        "site_id": "village",
        "load_by_year": loads,
        "pv_per_kwp": cf,
        "catalogue": CATALOGUE,
        "diesel_usd_l": DIESEL,
        "discount_rate": discount_rate("investor"),
    }
    base.update(kw)
    return s6.SupplyInputs(**base)  # type: ignore[arg-type]


@pytest.fixture(scope="module")
def village_by_rate() -> dict[float, s6.SupplyResult]:
    return {
        r: s6.run_supply(
            _inputs(
                resolution="full",
                discount_rate=discount_rate("investor", assumptions={"finance.wacc_real": r}),
            )
        )
        for r in (0.08, 0.12, 0.20)
    }


def test_higher_rate_never_raises_pv_nor_lowers_diesel_on_the_village(
    village_by_rate: dict[float, s6.SupplyResult],
) -> None:
    """From 8% to 20% real the diesel share never falls and PV kWp never rises (the full 8,760 hours
    at 8, 12 and 20%)."""
    rates = sorted(village_by_rate)
    pv = [float(village_by_rate[r].sizes["pv_kwp"].value) for r in rates]  # type: ignore[arg-type]
    diesel = [float(village_by_rate[r].shares["diesel"].value) for r in rates]  # type: ignore[arg-type]
    assert all(b <= a + 1e-6 for a, b in pairwise(pv)), pv
    assert all(b >= a - 1e-6 for a, b in pairwise(diesel)), diesel
    assert all(village_by_rate[r].status == "computed" for r in rates)


def test_rate_on_representative_days_keeps_the_endpoints() -> None:
    """On the 24 representative days of the loop's preview, 20% gives less PV and more diesel than
    8%. Between neighbouring rates the days can wobble against the trend, which the full year does
    not do (8 to 20% in one-point steps), so only the endpoints are asserted here."""
    loads, cf = _typical_year()
    load = loads[6]
    rl, rc, rw = s6.representative(load, cf, 24)
    p = s6.values(s6.PARAMS)
    pr = s6.prices(CATALOGUE, p)
    life = s6.Lifetimes(battery_years=10.0, genset_years=10.0)
    out = {}
    for r in (0.08, 0.20):
        money = s6.Money(rate=r, years=20, diesel_usd_l=1.82, peak_kw=float(load.max()))
        c = s6._solve(rl, rc, rw, pr, life, money, p, s6.SupplyConfig())
        out[r] = (c.sol.pv_kwp, s6._summary(c, pr, money, p)["diesel_share"])
    assert out[0.20][0] < out[0.08][0]
    assert out[0.20][1] > out[0.08][1]


def test_the_lens_sets_the_rate_and_edits_are_tagged() -> None:
    inv = discount_rate("investor")
    pub = discount_rate("public")
    # The WACC from its placeholder components, 0.6 x 0.08 x (1 - 0.30) + 0.4 x 0.22
    assert inv.value == pytest.approx(0.1216) and inv.tag == Tag.DEFAULT
    assert "WACC = D kd (1 - t) + (1 - D) ke" in (inv.note or "")
    moz = discount_rate("investor", {"corporate_tax_rate": "0.32"}, country_source="ct@v0")
    assert moz.value == pytest.approx(0.6 * 0.08 * 0.68 + 0.4 * 0.22)
    assert moz.sources == ("ct@v0",)
    assert pub.value == 0.06 and "public" in (pub.note or "")
    edited = discount_rate("investor", assumptions={"finance.wacc_real": 0.15})
    assert edited.value == 0.15 and edited.tag == Tag.USER
    # a country rate, when the country table has it, overrides the components; the user's
    # edit overrides both; until then the rate says it is a placeholder
    rated = {"wacc_real": "0.14", "wacc_source": "a published rate", "corporate_tax_rate": "0.32"}
    row = discount_rate("investor", rated, country_source="country-table@v1")
    assert row.value == 0.14 and row.tag == Tag.PROXY
    assert row.sources == ("country-table@v1", "a published rate")
    assert "overrides the components" in (row.note or "")
    over = discount_rate("investor", rated, {"finance.wacc_real": 0.1})
    assert over.value == 0.1 and over.tag == Tag.USER
    assert is_placeholder(inv) and is_placeholder(moz) and not is_placeholder(row)
    assert "placeholder until a published country rate" in (inv.note or "")


def test_outputs_carry_what_the_spec_asks(village_by_rate: dict[float, s6.SupplyResult]) -> None:
    r = village_by_rate[0.12]
    assert r.discount_rate is not None and r.discount_rate.value == 0.12
    for key in ("pv_kwp", "battery_kwh_usable", "battery_inverter_kw", "genset_kw"):
        assert float(r.sizes[key].value) >= 0.0  # type: ignore[arg-type]
    assert r.npc["total"].value > 0 and r.lcoe_usd_kwh is not None
    assert float(r.shares["unserved"].value) <= 0.02 + 1e-6  # type: ignore[arg-type]
    assert r.fuel["litres_per_year"].value >= 0
    assert r.emissions["diesel_only_baseline_t_co2_per_year"].value > (
        r.emissions["diesel_t_co2_per_year"].value
    )
    assert float(r.battery["equivalent_full_cycles_per_year"].value) > 0  # type: ignore[arg-type]
    assert {x.parameter for x in r.sensitivities} == {
        "base",
        "diesel price",
        "PV cost",
        "battery cost",
    }
    fuel = {x.case: x for x in r.sensitivities if x.parameter == "diesel price"}
    assert fuel["high"].diesel_share <= fuel["low"].diesel_share
    assert set(r.dispatch) >= {"load_kw", "genset_kw", "battery_soc_kwh", "unserved_kw"}
    report = r.service_continuity
    unserved = np.maximum(r.dispatch["unserved_kw"], 0.0)
    assert report.status == "computed" and report.period == "design year 6 (8,760 hours)"
    assert report.unserved_kwh.value == float(unserved.sum())
    assert report.hours_with_unserved_load.value == int((unserved > 0).sum())
    assert [v.value for v in report.unserved_by_hour_kwh] == [
        float(unserved[h::24].sum()) for h in range(24)
    ]
    assert r.model_dump(mode="json")["service_continuity"]["status"] == "computed"
    assert r.timings["solve_s"] > 0 and "solve_s" not in r.solve and r.design_year == 6
    assert "timings" not in r.model_dump()  # wall-clock times stay out of the output


def test_lowering_the_reliability_target_lowers_cost() -> None:  # B4
    strict = s6.run_supply(_inputs(assumptions={"block6.max_unserved_share": 0.0}))
    loose = s6.run_supply(_inputs(assumptions={"block6.max_unserved_share": 0.05}))
    assert float(loose.npc["total"].value) < float(strict.npc["total"].value)  # type: ignore[arg-type]
    assert loose.service_continuity.status == "not_evaluated"
    assert loose.service_continuity.longest_outage_hours.value is None


def test_brownfield_generator_has_no_capex_but_fuel_and_maintenance() -> None:  # B4
    cfg = s6.SupplyConfig(
        configuration="brownfield", existing_genset_kw=80.0, existing_genset_remaining_years=30
    )
    r = s6.run_supply(_inputs(config=cfg))
    assert float(r.sizes["genset_existing_kept_kw"].value) > 0  # type: ignore[arg-type]
    assert r.npc["genset_existing"].value == 0.0  # remaining life beyond the project
    assert float(r.npc["fuel"].value) > 0  # type: ignore[arg-type]
    assert float(r.npc["genset_running_om"].value) > 0  # type: ignore[arg-type]
    green = s6.run_supply(_inputs())
    assert float(r.npc["total"].value) <= float(green.npc["total"].value)  # type: ignore[arg-type]


def test_grid_connected_is_not_in_m2() -> None:
    r = s6.run_supply(_inputs(config=s6.SupplyConfig(configuration="grid_connected")))
    assert r.status == "not_in_m2" and not r.sizes


def test_stability_note_only_with_a_health_facility() -> None:
    with_clinic = s6.run_supply(_inputs(has_health_facility=True))
    without = s6.run_supply(_inputs())
    assert any("Caminiti" in n for n in with_clinic.notes)
    assert not any("Caminiti" in n for n in without.notes)


def test_representative_days_cover_the_year_and_the_hardest_day() -> None:
    loads, cf = _typical_year()
    load = loads[6]
    idx, w = lp.representative_days(load, cf, 24)
    assert w.sum() == pytest.approx(365.0)
    net = (load.reshape(365, 24) - cf.reshape(365, 24) * (load.sum() / cf.sum())).sum(axis=1)
    assert int(np.argmax(net)) in idx.tolist()


def test_representative_days_keep_every_day_tied_for_closest() -> None:
    """A cluster of two days has its centre at their midpoint, so both stand for it at half its
    weight, whatever the inputs' last bits; identical days once."""
    rng = np.random.default_rng(3)
    base = rng.uniform(0.5, 1.5, 24)
    cf = np.tile(np.clip(np.sin(np.linspace(0, np.pi, 24)), 0, None), 2)
    two = np.concatenate([base, base * 1.3])
    for load in (two, two + np.r_[np.zeros(24), np.full(24, 3e-15)]):
        idx, w = lp.representative_days(load, cf, 24)
        assert idx.tolist() == [0, 1] and w.tolist() == [1.0, 1.0]
    same = np.tile(base, 2)
    idx, w = lp.representative_days(same, cf, 24)
    assert idx.tolist() == [0] and w.tolist() == [2.0]


def test_determinism() -> None:
    a = s6.run_supply(_inputs())
    b = s6.run_supply(_inputs())
    assert digest(a) == digest(b)


def test_block6_serves_the_network_losses() -> None:
    """Block 6 sizes for the meters plus block 7's losses, the no-load losses every hour and the
    load losses on the quadratic at the hour's load. Zero losses size as the meters alone; real ones
    cost more and are reported."""
    from gisele.core.block7.network import load_losses_kw

    loads, _ = _typical_year()
    load = loads[6]
    ref = float(load.max())
    levels = {"peak": 0.08 * ref, "half": 0.02 * ref, "fifth": 0.0032 * ref}
    losses = 0.5 + load_losses_kw(levels, load, ref)
    info = {"no_load_kw": 0.5, "peak_load_loss_kw": levels["peak"], "reference_peak_kw": ref}
    alone = s6.run_supply(_inputs())
    zero = s6.run_supply(_inputs(losses_by_year={6: np.zeros_like(load)}, losses_info=info))
    served = s6.run_supply(_inputs(losses_by_year={6: losses}, losses_info=info))
    assert digest(zero.sizes) == digest(alone.sizes) and not alone.network_losses
    e = served.energy_kwh
    total, meters, lost = (float(e[k].value) for k in ("load", "load_at_meters", "network_losses"))  # type: ignore[arg-type]
    # on the representative days the total is the days' estimate, split in the year's
    # proportions
    part = float(losses.sum()) / float(load.sum() + losses.sum())
    assert total == pytest.approx(meters + lost, abs=2e-3)
    assert lost / total == pytest.approx(part, rel=1e-6)
    nl = served.network_losses
    assert nl["share"].value == pytest.approx(part, abs=1e-6)
    assert nl["annual_kwh"].value == pytest.approx(lost, abs=1e-3)
    assert nl["no_load_kw"].value == 0.5 and nl["reference_peak_kw"].value == round(ref, 3)
    assert float(served.npc["total"].value) > float(alone.npc["total"].value)  # type: ignore[arg-type]


def test_block6_serves_block3s_safety_margin_once() -> None:
    """Block 3's safety margin is "applied to the energy block 6 sees", so with block 6's switch on
    (the API then hands the margin in) block 6 serves the meters' load, the margin on it and block
    7's losses. The load at the meters stays the meters' (what blocks 8 and 9 sell), the margin is
    its own line, and the losses are not marked up by it."""
    loads, _ = _typical_year()
    load = loads[6]
    losses = np.full_like(load, 0.5)
    margin = Value(value=0.10, unit="share", tag=Tag.DEFAULT, note="docs/methods/07-supply.md")
    zero = Value(value=0.0, unit="share", tag=Tag.DEFAULT)
    alone = s6.run_supply(_inputs(losses_by_year={6: losses}))
    none = s6.run_supply(_inputs(losses_by_year={6: losses}, safety_margin=zero))
    on = s6.run_supply(_inputs(losses_by_year={6: losses}, safety_margin=margin))
    assert digest(none.sizes) == digest(alone.sizes)
    assert none.energy_kwh["safety_margin"].value == 0.0
    # off, the default: the line reads 0 and says the switch is off, no margin in the
    # parameters, the switch tagged default, and the load is the meters' and the losses
    off = alone.energy_kwh
    assert off["safety_margin"].value == 0.0 and off["safety_margin"].note == s6.MARGIN_OFF
    assert "safety_margin" not in alone.parameters
    switch = alone.parameters["serve_safety_margin"]
    assert switch.value is False and switch.tag == Tag.DEFAULT
    assert "safety margin" not in (off["load"].note or "")
    assert float(off["load"].value) == pytest.approx(  # type: ignore[arg-type]
        float(off["load_at_meters"].value) + float(off["network_losses"].value),  # type: ignore[arg-type]
        abs=2e-3,
    )
    e = on.energy_kwh
    total, meters, extra, lost = (
        float(e[k].value)  # type: ignore[arg-type]
        for k in ("load", "load_at_meters", "safety_margin", "network_losses")
    )
    # the year's proportions: the meters, 10% of them on top, the losses as they were
    year = float(load.sum()) * 1.1 + float(losses.sum())
    assert extra / total == pytest.approx(float(load.sum()) * 0.1 / year, rel=1e-6)
    assert lost / total == pytest.approx(float(losses.sum()) / year, rel=1e-6)
    assert extra == pytest.approx(0.1 * meters, rel=1e-4)
    assert total == pytest.approx(meters + extra + lost, abs=3e-3)
    # the meters' load is the same with the margin as without: only what is served grows
    assert meters == pytest.approx(float(alone.energy_kwh["load_at_meters"].value), rel=0.02)  # type: ignore[arg-type]
    assert float(on.energy_kwh["load"].value) > float(alone.energy_kwh["load"].value)  # type: ignore[arg-type]
    assert float(on.npc["total"].value) > float(alone.npc["total"].value)  # type: ignore[arg-type]
    assert on.parameters["safety_margin"] == margin
    assert "safety margin" in (e["load"].note or "")


# ------------------------------------------------------------------ the power floor


def test_the_floor_lifts_the_households_part_by_block3s_coincidence() -> None:
    """The floor is the largest hour of what the supply serves with the households' part lifted by
    block 3's coincidence factor, max over t of serve_t + (c - 1) (1 + margin) residential_t. At 20
    connected households or fewer c is 1.6 and the households' part rises by 60%; from 200 it is 1.0
    and the floor is the hourly peak."""
    from gisele.core.block3.profiles import coincidence

    assert coincidence(20) == 1.6 and coincidence(5) == 1.6
    assert coincidence(200) == 1.0 and coincidence(602) == 1.0
    assert 1.0 < coincidence(63) < 1.6
    serve = {1: np.array([1.0, 5.0, 3.0, 0.5])}
    residential = {1: np.array([0.0, 2.0, 3.0, 0.5])}

    def floor(households: int, margin: float = 0.0) -> s6.Floor:
        given = s6.FloorInputs(
            residential_by_year=residential,
            households_by_year={1: float(households)},
            coincidence_by_year={1: coincidence(households)},
        )
        return s6.power_floors(serve, margin, given)[1]

    small = floor(20)
    # 5 + 0.6 x 2 = 6.2 in hour 1, over 3 + 0.6 x 3 = 4.8 in hour 2
    assert small.floor_kw == pytest.approx(6.2) and small.hour == 1
    assert small.peak_kw == 5.0 and small.coincidence == 1.6 and small.households == 20.0
    assert small.residential_kw == 2.0
    # the safety margin, when served, lifts with the households' load it is a share of
    assert floor(20, margin=0.1).floor_kw == pytest.approx(5.0 + 0.6 * 1.1 * 2.0)
    # from 200 households the factor is 1: the floor is the hourly peak, in its hour
    big = floor(200)
    assert big.floor_kw == 5.0 and big.hour == 1 and big.coincidence == 1.0
    # without block 3's factor handed in, the same: the hourly peak
    alone = s6.power_floors(serve, 0.0, None)[1]
    assert alone.floor_kw == 5.0 and alone.coincidence == 1.0 and alone.households is None


def test_the_lp_carries_the_floor_on_firm_power_and_is_todays_lp_without_it() -> None:
    """The floor is one row, the battery inverter-charger and the generators, new and kept, at least
    the floor. A 5 kW load with a 20 kW evening hour on each of two days and no sun: under the 2%
    cap on unserved energy the least-cost plant sheds the two peaks (17.3 kW); with a 20 kW floor
    its firm power carries them."""
    load = np.full(48, 5.0)
    load[[19, 43]] = 20.0
    sun = np.zeros(48)
    free = lp.solve(load, sun, UNIT, IDEAL, 0.02)
    floored = lp.solve(load, sun, UNIT, IDEAL, 0.02, firm_min_kw=20.0)
    assert free.status == floored.status == "Optimal"
    firm = {k: x.battery_inverter_kw + x.genset_kw for k, x in (("free", free), ("on", floored))}
    assert firm["free"] < 19.0  # the peaks shed within the cap
    assert firm["on"] >= 20.0 - 1e-6
    assert floored.objective >= free.objective - 1e-6
    # the LP as it was: six rows an hour and two, and one more where the floor binds,
    # added to the solved model; a floor the optimum already meets adds none
    assert free.rows == 6 * 48 + 2 and floored.rows == free.rows + 1
    assert floored.floored and not free.floored
    met = lp.solve(load, sun, UNIT, IDEAL, 0.02, firm_min_kw=firm["free"] - 1.0)
    assert not met.floored and met.rows == free.rows and met.objective == free.objective
    assert np.array_equal(met.unserved, free.unserved)
    again = lp.solve(load, sun, UNIT, IDEAL, 0.02, firm_min_kw=None)
    assert again.objective == free.objective and again.rows == free.rows
    for name in ("charge", "discharge", "soc", "genset", "unserved"):
        assert np.array_equal(getattr(again, name), getattr(free, name)), name
    # a brownfield generator counts as firm power, and the floor can always be met
    kept = lp.Technology(eta_charge=1.0, eta_discharge=1.0, c_rate=10.0, genset_existing_kw=8.0)
    high = lp.solve(load, sun, UNIT, kept, 0.02, firm_min_kw=500.0)
    assert high.status == "Optimal"
    assert high.battery_inverter_kw + high.genset_kw >= 500.0 - 1e-6
    assert high.genset_kept_kw == pytest.approx(8.0, abs=1e-6)


def _record_solves(monkeypatch: pytest.MonkeyPatch) -> list[tuple[float | None, bool]]:
    """Every LP solve's floor and whether its row was added (the floor bound), made in this test's
    thread: these sizings solve there (no biomass, so no full-year pool), and a run an earlier test
    left going in the API's run pool calls the same `lp.solve`."""
    import threading

    calls: list[tuple[float | None, bool]] = []
    real = lp.solve
    me = threading.get_ident()

    def solve(*a: object, **kw: object) -> lp.Solution:
        sol = real(*a, **kw)  # type: ignore[arg-type]
        if threading.get_ident() == me:
            calls.append((kw.get("firm_min_kw"), sol.floored))  # type: ignore[arg-type]
        return sol

    monkeypatch.setattr(s6.lp, "solve", solve)
    return calls


def test_a_floor_that_does_not_bind_moves_nothing_and_off_is_todays_sizing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Off, no solve is handed a floor."""
    calls = _record_solves(monkeypatch)
    off = s6.run_supply(_inputs(assumptions={"block6.power_floor": False}, asset_ageing=NO_AGEING))
    assert calls and all(f is None and not added for f, added in calls)
    calls.clear()
    on = s6.run_supply(_inputs(asset_ageing=NO_AGEING))
    peak = float(_typical_year()[0][6].max())
    assert calls and all(f == pytest.approx(peak) for f, _ in calls)
    assert not any(added for _, added in calls)  # met without the row every time
    for part in ("sizes", "npc", "energy_kwh", "shares", "battery", "genset", "sensitivities"):
        assert digest(getattr(on, part)) == digest(getattr(off, part)), part
    pf = on.power_floor
    assert pf["imposed"].value is True and pf["binds"].value is False
    assert pf["floor_kw"].value == pf["hourly_peak_kw"].value
    assert pf["firm_kw"].value >= pf["floor_kw"].value and pf["shortfall_kw"].value == 0.0
    assert off.power_floor["imposed"].value is False
    assert off.power_floor["imposed"].note == s6.FLOOR_OFF
    assert on.parameters["power_floor"].value is True
    assert on.parameters["power_floor"].tag == Tag.DEFAULT


def test_a_floor_that_binds_sets_the_firm_power_and_is_recorded_with_its_parts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On, the inverter-charger and the generator carry it; the floor is recorded with its parts,
    tagged default. Off, the sizing is the one without block 3's factor, and the floor and the
    shortfall are reported beside it."""
    loads, _ = _typical_year()
    load = loads[6]
    given = s6.FloorInputs(
        residential_by_year={6: load},
        households_by_year={6: 20.0},
        coincidence_by_year={6: 1.6},
        source="block 3 (central bundle, P50)",
    )
    calls = _record_solves(monkeypatch)
    uplift = {"block6.power_floor_coincidence": True}
    on = s6.run_supply(_inputs(power_floor=given, assumptions=uplift, asset_ageing=NO_AGEING))
    pf = on.power_floor
    floor = 1.6 * float(load.max())
    assert pf["floor_kw"].value == round(floor, 3)
    assert all(f == pytest.approx(floor) for f, _ in calls)
    assert any(added for _, added in calls)  # the row, where it binds
    firm = float(on.sizes["battery_inverter_kw"].value) + float(on.sizes["genset_kw"].value)  # type: ignore[arg-type]
    assert firm >= floor - 2e-3 and pf["shortfall_kw"].value == 0.0
    assert pf["imposed"].value is True and pf["binds"].value is True
    # its parts, each with its provenance
    assert pf["hourly_peak_kw"].value == round(float(load.max()), 3)
    assert pf["coincidence_factor"].value == 1.6
    assert pf["coincidence_factor"].note == s6.COINCIDENCE_BASIS
    assert pf["households"].value == 20.0 and pf["households"].unit == "households"
    assert pf["floor_hour"].value == int(np.argmax(load))
    assert pf["residential_kw_at_floor"].value == round(float(load.max()), 3)
    for k in ("floor_kw", "coincidence_factor", "households"):
        assert pf[k].tag == Tag.DEFAULT and pf[k].sources == ("block 3 (central bundle, P50)",)
    assert pf["by_year"] == {"6": round(floor, 3)}
    # off: the sizing without the floor, with the floor and the shortfall beside it
    off = s6.run_supply(
        _inputs(
            power_floor=given,
            assumptions={**uplift, "block6.power_floor": False},
            asset_ageing=NO_AGEING,
        )
    )
    plain = s6.run_supply(
        _inputs(assumptions={"block6.power_floor": False}, asset_ageing=NO_AGEING)
    )
    assert digest(off.sizes) == digest(plain.sizes) and digest(off.npc) == digest(plain.npc)
    assert on.solve["rows"] == off.solve["rows"] + 1  # the floor's one row
    po = off.power_floor
    assert po["imposed"].value is False and po["binds"].value is True
    assert po["shortfall_kw"].value == pytest.approx(floor - float(po["firm_kw"].value), abs=2e-3)  # type: ignore[arg-type]
    assert float(on.npc["total"].value) > float(off.npc["total"].value)  # type: ignore[arg-type]


def test_the_coincidence_uplift_is_off_by_default_and_the_floor_is_the_hourly_peak(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The power floor stays on by default, but block 3's coincidence uplift is its own switch,
    `power_floor_coincidence`, off until the factor has a source. Off, the factor is 1 at every
    site, the floor is the hourly peak of what the supply serves, and block 3's factor is reported
    beside it."""
    loads, _ = _typical_year()
    load = loads[6]
    given = s6.FloorInputs(
        residential_by_year={6: load},
        households_by_year={6: 20.0},
        coincidence_by_year={6: 1.6},
        source="block 3 (central bundle, P50)",
    )
    calls = _record_solves(monkeypatch)
    out = s6.run_supply(_inputs(power_floor=given, asset_ageing=NO_AGEING))
    pf = out.power_floor
    peak = float(load.max())
    assert all(f == pytest.approx(peak) for f, _ in calls)
    assert pf["floor_kw"].value == round(peak, 3) == pf["hourly_peak_kw"].value
    assert pf["coincidence_factor"].value == 1.0
    assert pf["coincidence_factor"].note == s6.UPLIFT_OFF
    assert pf["coincidence_uplift"].value is False
    assert pf["block3_coincidence_factor"].value == 1.6
    assert out.parameters["power_floor_coincidence"].value is False
    assert out.parameters["power_floor_coincidence"].tag == Tag.DEFAULT
    # the floor's own switch is still on by default
    assert pf["imposed"].value is True and out.parameters["power_floor"].value is True
    # on, block 3's factor is applied and reported as applied
    on = s6.run_supply(
        _inputs(power_floor=given, assumptions={"block6.power_floor_coincidence": True})
    )
    assert on.power_floor["coincidence_factor"].value == 1.6
    assert on.power_floor["coincidence_uplift"].value is True
    assert on.power_floor["block3_coincidence_factor"].value == 1.6


def test_with_uplift_sets_the_factor_to_one_and_keeps_block3s() -> None:
    given = s6.FloorInputs(
        residential_by_year={1: np.ones(3)},
        households_by_year={1: 20.0, 2: 300.0},
        coincidence_by_year={1: 1.6, 2: 1.0},
    )
    assert s6.with_uplift(given, True) is given
    assert s6.with_uplift(None, False) is None
    off = s6.with_uplift(given, False)
    assert off is not None
    assert dict(off.coincidence_by_year) == {1: 1.0, 2: 1.0}
    assert dict(off.block3_coincidence_by_year or {}) == {1: 1.6, 2: 1.0}
    assert s6.with_uplift(off, False) is off  # applied once


def test_the_floor_is_taken_over_the_night_hours_of_the_typical_year() -> None:
    """The floor is the night-time peak, the night being the hours of the day with zero PV output on
    every day of the site's typical year, not a clock window. A mill's midday peak, which PV serves,
    stays out of it; so do whole days with no PV in the typical year, which would otherwise make
    noon a night hour."""
    hod = np.arange(8760) % 24
    pv = np.where((hod >= 6) & (hod <= 17), 0.6, 0.0)
    pv[24 * 136 : 24 * 138] = 0.0  # two whole days with no PV
    night = s6.night_hours(pv)
    assert night == (0, 1, 2, 3, 4, 5, 18, 19, 20, 21, 22, 23)
    assert s6.window_text(night) == "18:00 to 06:00"
    load = np.full(8760, 2.0)
    load[hod == 20] = 5.0  # the evening peak
    load[(hod == 12)] = 9.0  # the mill at noon, every day, the dark days included
    floor = s6.power_floors({1: load}, 0.0, None, night)[1]
    assert floor.floor_kw == 5.0 and floor.hour % 24 == 20 and floor.peak_kw == 9.0
    assert floor.night == night
    # without night hours every hour counts, as before
    assert s6.power_floors({1: load}, 0.0, None)[1].floor_kw == 9.0
    # a year with no hour dark all year, or none given, takes every hour
    assert s6.night_hours(np.full(8760, 0.1)) == () and s6.night_hours(None) == ()
    assert s6.power_floors({1: load}, 0.0, None, ())[1].floor_kw == 9.0
    assert s6.window_text(()) == "every hour (no hour of the day is dark all year)"
    assert s6.window_text((3, 5)) == "03:00, 05:00"


def test_the_floor_reports_its_night_window() -> None:
    out = s6.run_supply(_inputs())
    night = s6.night_hours(_inputs().pv_per_kwp)
    assert night  # the synthetic typical year has dark hours every day
    assert out.power_floor["night_hours"].value == s6.window_text(night)
    assert out.power_floor["night_hours"].tag == Tag.DEFAULT
