"""Known answers from the wind and hybrid specs and the design's section 5."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block6 import lp

IDEAL = lp.Technology(eta_charge=1.0, eta_discharge=1.0, c_rate=10.0)
# PV at 1 a kWp, nothing else worth buying: storage and generators priced out
SUN_ONLY = lp.UnitNPC(
    pv_kwp=1.0,
    battery_kwh=1e6,
    battery_inverter_kw=1e6,
    genset_kw=1e6,
    genset_kept_kw=1e6,
    energy_genset_kwh=1e6,
    unserved_kwh=1e6,
)


def test_the_two_interval_optimum_is_one_of_each_at_cost_3() -> None:
    load = np.ones(2)
    wind = (lp.WindColumn("w", np.array([0.0, 1.0]), 2.0),)
    sol = lp.solve(load, np.array([1.0, 0.0]), SUN_ONLY, IDEAL, 0.0, wind=wind)
    assert sol.status == "Optimal"
    assert sol.pv_kwp == pytest.approx(1.0, abs=1e-9)
    assert sol.wind_kw == pytest.approx((1.0,), abs=1e-9)
    assert sol.objective == pytest.approx(3.0, abs=1e-9)
    assert sol.cols == 5 + 5 * 2 + 1


def test_wind_gets_no_firm_credit_in_the_power_floor() -> None:
    """With a 1 kW floor and free wind that serves every hour, the floor still buys 1 kW of inverter
    or generator."""
    load = np.ones(2)
    unit = lp.UnitNPC(**{**SUN_ONLY.__dict__, "battery_inverter_kw": 5.0})
    wind = (lp.WindColumn("w", np.ones(2), 0.0),)
    sol = lp.solve(load, np.zeros(2), unit, IDEAL, 0.0, firm_min_kw=1.0, wind=wind)
    assert sol.status == "Optimal" and sol.floored
    assert sol.battery_inverter_kw + sol.genset_kw == pytest.approx(1.0, abs=1e-9)
    assert sol.wind_kw[0] >= 1.0 - 1e-9


def test_a_zero_wind_profile_leaves_the_old_optimum() -> None:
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
    zero = lp.solve(load, cf, unit, IDEAL, 0.0, wind=(lp.WindColumn("w", np.zeros(48), 10.0),))
    assert zero.wind_kw == pytest.approx((0.0,), abs=1e-9)
    for f in ("pv_kwp", "battery_kwh", "battery_inverter_kw", "genset_kw", "objective"):
        assert getattr(zero, f) == pytest.approx(getattr(old, f), abs=1e-6)


def test_no_wind_builds_the_model_before_the_new_sources() -> None:
    load = np.ones(48)
    cf = np.tile(np.r_[np.zeros(6), np.ones(12), np.zeros(6)], 2)
    unit = lp.UnitNPC(**{**SUN_ONLY.__dict__, "battery_kwh": 300.0, "battery_inverter_kw": 200.0})
    a = lp.solve(load, cf, unit, IDEAL, 0.0)
    b = lp.solve(load, cf, unit, IDEAL, 0.0, wind=(), wind_max_kw=10.0)
    assert (a.rows, a.cols) == (b.rows, b.cols) == (a.rows, 5 + 5 * 48)
    assert b.wind_kw == ()
    assert a.objective == b.objective
    assert np.array_equal(a.soc, b.soc) and np.array_equal(a.discharge, b.discharge)


def test_wind_at_35_and_pv_at_18_percent_match_the_two_source_optimum_by_hand() -> None:
    """The design's section 5: on a hand-built site whose wind factor is 35% and PV's 18%,
    the LP sizes wind above zero and the sizes match the optimum by hand within 1%. A 1 kW
    load; the sun alone in hour 0 at 0.72 a kWp (18% over 4 hours), the wind alone in hours
    1 to 3 at 0.4667 a kW (35%): with no storage, PV = 1 / 0.72 and wind = 1 / 0.4667."""
    load = np.ones(4)
    cf = np.array([0.72, 0.0, 0.0, 0.0])
    wf = np.array([0.0, 1.4, 1.4, 1.4]) / 3.0
    assert cf.mean() == pytest.approx(0.18) and wf.mean() == pytest.approx(0.35)
    sol = lp.solve(load, cf, SUN_ONLY, IDEAL, 0.0, wind=(lp.WindColumn("w", wf, 3.0),))
    assert sol.status == "Optimal"
    assert sol.wind_kw[0] > 0
    assert sol.pv_kwp == pytest.approx(1 / 0.72, rel=0.01)
    assert sol.wind_kw[0] == pytest.approx(3 / 1.4, rel=0.01)


def test_the_cap_bounds_the_wind_classes_together() -> None:
    load = np.ones(2)
    wind = (
        lp.WindColumn("a", np.array([0.0, 0.25]), 0.5),
        lp.WindColumn("b", np.array([0.0, 0.25]), 0.5),
    )
    sol = lp.solve(load, np.array([1.0, 0.0]), SUN_ONLY, IDEAL, 0.0, wind=wind, wind_max_kw=2.0)
    # 4 kW of wind would serve hour 1; at most 2 kW are allowed, so the rest is unserved
    # (too dear) or infeasible under no shortage
    assert sol.status != "Optimal" or sum(sol.wind_kw) <= 2.0 + 1e-9
    loose = lp.solve(load, np.array([1.0, 0.0]), SUN_ONLY, IDEAL, 0.5, wind=wind, wind_max_kw=2.0)
    assert loose.status == "Optimal"
    assert sum(loose.wind_kw) == pytest.approx(2.0, abs=1e-9)


def test_fixed_wind_holds_each_class() -> None:
    load = np.ones(2)
    wind = (lp.WindColumn("w", np.array([0.0, 1.0]), 2.0),)
    sol = lp.solve(load, np.array([1.0, 0.0]), SUN_ONLY, IDEAL, 0.5, wind=wind, fixed_wind=(0.25,))
    assert sol.wind_kw == pytest.approx((0.25,), abs=1e-12)
    with pytest.raises(ValueError, match="fixed_wind needs one kW a wind column"):
        lp.solve(load, np.ones(2), SUN_ONLY, IDEAL, 0.5, wind=wind, fixed_wind=(1.0, 1.0))


def test_the_genset_search_carries_the_wind_columns() -> None:
    load = np.ones(2)
    unit = lp.UnitNPC(**{**SUN_ONLY.__dict__, "energy_genset_kwh": 1.0})
    wind = (lp.WindColumn("w", np.array([0.0, 1.0]), 2.0),)
    sol = lp.solve(
        load,
        np.array([1.0, 0.0]),
        unit,
        IDEAL,
        0.0,
        wind=wind,
        genset_options=[lp.GensetOption(0.0, 0.0), lp.GensetOption(1.0, 10.0)],
    )
    assert sol.status == "Optimal"
    assert sol.cols == 5 + 5 * 2 + 1
    assert sol.wind_kw == pytest.approx((1.0,), abs=1e-9)


@pytest.mark.filterwarnings("ignore::UserWarning", "ignore::RuntimeWarning")
def test_representative_days_keep_wind_calm_days_when_wind_is_on() -> None:
    """Ten days of the same load and sun; three are calm. Without wind every day is the same day;
    with wind a calm day stands for its own."""
    days = 10
    load = np.tile(np.r_[np.full(6, 0.5), np.ones(12), np.full(6, 0.8)], days)
    pv = np.tile(np.r_[np.zeros(6), np.ones(12), np.zeros(6)], days)
    windy = np.full(24, 0.6)
    calm = np.full(24, 0.02)
    wind = np.concatenate([calm if d in (2, 5, 8) else windy for d in range(days)])
    idx0, w0 = lp.representative_days(load, pv, k=3)
    idx1, w1 = lp.representative_days(load, pv, k=3, wind=(wind,))
    assert w0.sum() == pytest.approx(days) and w1.sum() == pytest.approx(days)
    # without wind the ten days are one day, kept once (the hardest day is that day too)
    assert len(idx0) == 1 and w0[0] == pytest.approx(days)
    assert set(idx1.tolist()) & {2, 5, 8}
    assert set(idx1.tolist()) - {2, 5, 8}
    a, wa = lp.representative_days(load, pv, k=3, wind=())
    assert np.array_equal(a, idx0) and np.array_equal(wa, w0)
