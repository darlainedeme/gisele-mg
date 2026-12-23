"""With none the model and its optimum are the ones before. Known answers from the biomass plant and
hybrid specs and the design's section 5."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block6 import lp

IDEAL = lp.Technology(eta_charge=1.0, eta_discharge=1.0, c_rate=10.0)
# nothing worth buying but what a test hands in: PV, storage and diesel priced out, and
# lost load cheap enough to take whatever the fuel cannot serve
DEAR = lp.UnitNPC(
    pv_kwp=1e6,
    battery_kwh=1e6,
    battery_inverter_kw=1e6,
    genset_kw=1e6,
    genset_kept_kw=1e6,
    energy_genset_kwh=1e6,
    unserved_kwh=100.0,
)


def gen(
    name: str = "g", pool: str = "residues", budget: float = 3.0, **kw: float
) -> lp.CappedGenerator:
    args = {"npc_per_kw": 1.0, "npc_per_kwh": 1.0, **kw}
    return lp.CappedGenerator(name, pool, budget, **args)  # type: ignore[arg-type]


def test_an_annual_cap_of_3_kwh_bounds_a_2_kw_generator_over_four_hours_at_3_not_8() -> None:
    load = np.full(4, 2.0)
    # the nameplate held at 2 kW, so 8 kWh could run through it: the budget binds, not it
    sol = lp.solve(load, np.zeros(4), DEAR, IDEAL, 1.0, capped=(gen(),), fixed_capped=(2.0,))
    assert sol.status == "Optimal"
    assert sol.capped_kw[0] == pytest.approx(2.0, abs=1e-9)
    assert float(sol.capped[0].sum()) == pytest.approx(3.0, abs=1e-9)
    assert float(sol.unserved.sum()) == pytest.approx(5.0, abs=1e-9)
    # free to choose, it buys the least nameplate that spends the budget: 0.75 kW for 4 h
    free = lp.solve(load, np.zeros(4), DEAR, IDEAL, 1.0, capped=(gen(),))
    assert free.capped_kw[0] == pytest.approx(0.75, abs=1e-9)
    assert float(free.capped[0].sum()) == pytest.approx(3.0, abs=1e-9)
    assert sol.cols == 5 + 5 * 4 + (4 + 2)


@pytest.mark.filterwarnings("ignore::UserWarning")
def test_a_representative_day_of_weight_3_spends_3_kwh_of_the_budget_for_each_kwh_an_hour() -> None:
    load = np.zeros(24)
    load[18] = 1.0
    sol = lp.solve(
        load, np.zeros(24), DEAR, IDEAL, 1.0, day_weights=np.array([3.0]), capped=(gen(),)
    )
    assert sol.status == "Optimal"
    assert float(sol.capped[0][18]) == pytest.approx(1.0, abs=1e-9)
    # a 3 kWh budget serves the one hour on each of the three days, and nothing is left
    assert 3.0 * float(sol.capped[0].sum()) == pytest.approx(3.0, abs=1e-9)
    tight = lp.solve(
        load,
        np.zeros(24),
        DEAR,
        IDEAL,
        1.0,
        day_weights=np.array([3.0]),
        capped=(gen(budget=1.5),),
    )
    assert 3.0 * float(tight.capped[0].sum()) == pytest.approx(1.5, abs=1e-9)


def test_two_generators_on_one_pool_share_its_budget_3_not_6() -> None:
    load = np.full(4, 2.0)
    pair = (gen("a", max_kw=2.0), gen("b", max_kw=2.0))
    sol = lp.solve(load, np.zeros(4), DEAR, IDEAL, 1.0, capped=pair)
    assert sol.status == "Optimal"
    assert sum(float(o.sum()) for o in sol.capped) == pytest.approx(3.0, abs=1e-9)
    with pytest.raises(ValueError, match="must give one budget"):
        lp.solve(load, np.zeros(4), DEAR, IDEAL, 1.0, capped=(gen("a"), gen("b", budget=4.0)))


def test_the_residue_and_dung_pools_are_apart() -> None:
    load = np.full(4, 2.0)
    two = (gen("gasifier", "residues", 3.0, max_kw=2.0), gen("biogas", "dung", 1.0, max_kw=2.0))
    sol = lp.solve(load, np.zeros(4), DEAR, IDEAL, 1.0, capped=two)
    assert float(sol.capped[0].sum()) == pytest.approx(3.0, abs=1e-9)
    assert float(sol.capped[1].sum()) == pytest.approx(1.0, abs=1e-9)
    more = (gen("gasifier", "residues", 3.0, max_kw=2.0), gen("biogas", "dung", 2.0, max_kw=2.0))
    again = lp.solve(load, np.zeros(4), DEAR, IDEAL, 1.0, capped=more)
    assert float(again.capped[0].sum()) == pytest.approx(3.0, abs=1e-9)
    assert float(again.capped[1].sum()) == pytest.approx(2.0, abs=1e-9)


def test_availability_bounds_each_hour_below_the_nameplate() -> None:
    load = np.full(2, 1.0)
    sol = lp.solve(
        load, np.zeros(2), DEAR, IDEAL, 1.0, capped=(gen(budget=10.0, availability=0.5),)
    )
    assert sol.status == "Optimal"
    assert np.all(sol.capped[0] <= 0.5 * sol.capped_kw[0] + 1e-9)


def test_a_budget_of_zero_leaves_the_switch_off_optimum() -> None:
    """The design's section 5: a cap of zero gives the switch-off sizes."""
    load = np.ones(48)
    cf = np.tile(np.r_[np.zeros(6), np.ones(12), np.zeros(6)], 2)
    unit = lp.UnitNPC(
        pv_kwp=1000.0,
        battery_kwh=300.0,
        battery_inverter_kw=200.0,
        genset_kw=1e6,
        genset_kept_kw=100.0,
        energy_genset_kwh=1e3,
        unserved_kwh=50.0,
    )
    old = lp.solve(load, cf, unit, IDEAL, 0.0)
    zero = lp.solve(load, cf, unit, IDEAL, 0.0, capped=(gen(budget=0.0),))
    assert zero.capped_kw == pytest.approx((0.0,), abs=1e-9)
    assert float(zero.capped[0].sum()) == pytest.approx(0.0, abs=1e-9)
    for f in ("pv_kwp", "battery_kwh", "battery_inverter_kw", "genset_kw", "objective"):
        assert getattr(zero, f) == pytest.approx(getattr(old, f), abs=1e-6)


def test_no_biomass_builds_the_model_before_it() -> None:
    load = np.ones(48)
    cf = np.tile(np.r_[np.zeros(6), np.ones(12), np.zeros(6)], 2)
    unit = lp.UnitNPC(**{**DEAR.__dict__, "pv_kwp": 1.0, "battery_kwh": 3.0})
    a = lp.solve(load, cf, unit, IDEAL, 0.0, firm_min_kw=0.5)
    b = lp.solve(load, cf, unit, IDEAL, 0.0, firm_min_kw=0.5, capped=())
    assert (a.rows, a.cols) == (b.rows, b.cols)
    assert b.capped_kw == () and b.capped == () and b.capped_firm_kw == ()
    assert a.objective == b.objective
    assert np.array_equal(a.soc, b.soc) and np.array_equal(a.discharge, b.discharge)


def test_the_floor_counts_the_genset_up_to_its_bound() -> None:
    """The floor counts the genset through its credit only, at most its nameplate and its bound. A
    1 kW floor with a dear inverter and diesel: a capped generator whose bound allows 1 kW carries
    it."""
    load = np.full(2, 0.5)
    unit = lp.UnitNPC(**{**DEAR.__dict__, "battery_inverter_kw": 50.0, "genset_kw": 50.0})
    sol = lp.solve(
        load,
        np.zeros(2),
        unit,
        IDEAL,
        0.0,
        firm_min_kw=1.0,
        capped=(gen(budget=10.0, firm_kw_max=1.0),),
    )
    assert sol.status == "Optimal" and sol.floored
    assert sol.capped_kw[0] >= 1.0 - 1e-9
    assert sol.capped_firm_kw[0] == pytest.approx(1.0, abs=1e-9)
    assert sol.battery_inverter_kw + sol.genset_kw == pytest.approx(0.0, abs=1e-9)
    # a bound of 0.25 kW: the rest of the floor is bought as inverter or diesel
    part = lp.solve(
        load,
        np.zeros(2),
        unit,
        IDEAL,
        0.0,
        firm_min_kw=1.0,
        capped=(gen(budget=10.0, firm_kw_max=0.25),),
    )
    assert part.capped_firm_kw[0] == pytest.approx(0.25, abs=1e-9)
    assert part.battery_inverter_kw + part.genset_kw == pytest.approx(0.75, abs=1e-9)


def test_two_generators_on_one_pool_share_its_floor_credit_1_not_2() -> None:
    """The pool's credit is summed once."""
    load = np.full(2, 0.5)
    unit = lp.UnitNPC(**{**DEAR.__dict__, "battery_inverter_kw": 50.0, "genset_kw": 50.0})
    two = (
        gen("a", budget=8760.0, firm_kw_max=1.0, max_kw=1.0, npc_per_kw=0.0),
        gen("b", budget=8760.0, firm_kw_max=1.0, max_kw=1.0, npc_per_kw=0.0),
    )
    sol = lp.solve(load, np.zeros(2), unit, IDEAL, 0.0, firm_min_kw=2.0, capped=two)
    assert sol.status == "Optimal" and sol.floored
    assert sum(sol.capped_firm_kw) == pytest.approx(1.0, abs=1e-9)
    # the other kW of the floor is bought as inverter or diesel
    assert sol.battery_inverter_kw + sol.genset_kw == pytest.approx(1.0, abs=1e-9)
    assert sum(lp.pool_credit((1.0, 1.0), two)) == pytest.approx(1.0)
    assert lp.pool_credit((1.0, 1.0), two) == pytest.approx([0.5, 0.5])
    # on two pools each keeps its own
    apart = (two[0], lp.CappedGenerator("c", "dung", 8760.0, 0.0, 1.0, firm_kw_max=1.0))
    assert sum(lp.pool_credit((1.0, 1.0), apart)) == pytest.approx(2.0)
    # one generator reads its available nameplate and its bound, the lower, as before
    one = (gen(budget=10.0, firm_kw_max=0.25, availability=0.8),)
    assert lp.pool_credit((1.0,), one) == pytest.approx([0.25])
    assert lp.pool_credit((0.2,), one) == pytest.approx([0.16])
    # two generators on one pool with different caps are refused
    with pytest.raises(ValueError, match="one floor credit cap"):
        lp.pool_credit((1.0, 1.0), (two[0], gen("d", budget=8760.0, firm_kw_max=2.0)))


def test_zero_fuel_gives_no_firm_power_whatever_the_nameplate() -> None:
    """Its bound comes from its fuel, so zero fuel is a bound of zero, and no bound is no credit."""
    load = np.full(2, 0.5)
    unit = lp.UnitNPC(**{**DEAR.__dict__, "battery_inverter_kw": 50.0, "genset_kw": 50.0})
    for g in (gen(budget=0.0, npc_per_kw=0.0, firm_kw_max=0.0), gen(budget=10.0, npc_per_kw=0.0)):
        sol = lp.solve(load, np.zeros(2), unit, IDEAL, 0.0, firm_min_kw=1.0, capped=(g,))
        assert sol.capped_firm_kw[0] == pytest.approx(0.0, abs=1e-9)
        assert sol.battery_inverter_kw + sol.genset_kw == pytest.approx(1.0, abs=1e-9)


def test_fixed_capped_holds_each_generator() -> None:
    load = np.full(4, 2.0)
    sol = lp.solve(load, np.zeros(4), DEAR, IDEAL, 1.0, capped=(gen(),), fixed_capped=(0.5,))
    assert sol.capped_kw == pytest.approx((0.5,), abs=1e-12)
    assert float(sol.capped[0].max()) <= 0.5 + 1e-9
    with pytest.raises(ValueError, match="fixed_capped needs one kW a capped generator"):
        lp.solve(load, np.zeros(4), DEAR, IDEAL, 1.0, capped=(gen(),), fixed_capped=(1.0, 1.0))


def test_the_genset_search_carries_the_capped_columns_and_their_credit() -> None:
    load = np.full(2, 0.5)
    unit = lp.UnitNPC(**{**DEAR.__dict__, "battery_inverter_kw": 50.0, "energy_genset_kwh": 1e3})
    sol = lp.solve(
        load,
        np.zeros(2),
        unit,
        IDEAL,
        0.0,
        firm_min_kw=1.0,
        capped=(gen(budget=10.0, firm_kw_max=1.0),),
        genset_options=[lp.GensetOption(0.0, 0.0), lp.GensetOption(1.0, 10.0)],
    )
    assert sol.status == "Optimal"
    assert sol.cols == 5 + 5 * 2 + (2 + 2)
    assert sol.genset_new_kw == pytest.approx(0.0, abs=1e-9)
    assert sol.capped_firm_kw[0] == pytest.approx(1.0, abs=1e-9)


def test_wind_and_biomass_together_keep_their_own_columns() -> None:
    load = np.array([1.0, 1.0])
    wind = (lp.WindColumn("w", np.array([0.0, 1.0]), 2.0),)
    sol = lp.solve(load, np.zeros(2), DEAR, IDEAL, 0.0, wind=wind, capped=(gen(budget=1.0),))
    assert sol.status == "Optimal"
    assert sol.cols == 5 + 5 * 2 + 1 + (2 + 2)
    assert sol.wind_kw[0] == pytest.approx(1.0, abs=1e-9)
    assert float(sol.capped[0][0]) == pytest.approx(1.0, abs=1e-9)
    assert float(sol.capped[0][1]) == pytest.approx(0.0, abs=1e-9)
