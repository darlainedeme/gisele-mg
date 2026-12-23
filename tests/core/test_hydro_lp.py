"""With no hydro the model and its optimum are the ones before."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block6 import lp

IDEAL = lp.Technology(eta_charge=1.0, eta_discharge=1.0, c_rate=10.0)
SUN_ONLY = lp.UnitNPC(
    pv_kwp=1.0,
    battery_kwh=1e6,
    battery_inverter_kw=1e6,
    genset_kw=1e6,
    genset_kept_kw=1e6,
    energy_genset_kwh=1e6,
    unserved_kwh=1e6,
)


def test_a_flat_scheme_serves_at_its_rating_and_spills_the_rest() -> None:
    # load 2 kW both hours and PV at 1 a kWp both hours; a flat 1.5 kW scheme held at a cost
    # of 4 a kW: it serves 1.5 each hour and PV the other 0.5
    load = np.full(2, 2.0)
    cf = np.ones(2)
    hydro = (lp.WindColumn("hydro:1", np.ones(2), 4.0),)
    sol = lp.solve(load, cf, SUN_ONLY, IDEAL, 0.0, hydro=hydro, hydro_kw=(1.5,))
    assert sol.status == "Optimal"
    assert sol.hydro_kw == pytest.approx((1.5,))
    assert sol.wind_kw == ()
    assert sol.pv_kwp == pytest.approx(0.5, abs=1e-9)
    # its cost is in the objective, at its held kW
    assert sol.objective == pytest.approx(0.5 * 1.0 + 1.5 * 4.0, abs=1e-9)


def test_a_scheme_above_the_load_spills_and_the_model_stays_feasible() -> None:
    load = np.ones(3)
    hydro = (lp.WindColumn("hydro:1", np.ones(3), 0.0),)
    sol = lp.solve(load, np.zeros(3), SUN_ONLY, IDEAL, 0.0, hydro=hydro, hydro_kw=(5.0,))
    assert sol.status == "Optimal" and sol.hydro_kw == pytest.approx((5.0,))
    assert sol.pv_kwp == pytest.approx(0.0, abs=1e-9)
    assert float(sol.unserved.sum()) == pytest.approx(0.0, abs=1e-9)


def test_hydro_never_counts_toward_wind_s_cap() -> None:
    load = np.ones(2)
    wind = (lp.WindColumn("w", np.array([0.0, 1.0]), 2.0),)
    hydro = (lp.WindColumn("hydro:1", np.array([1.0, 0.0]), 0.0),)
    sol = lp.solve(
        load,
        np.zeros(2),
        SUN_ONLY,
        IDEAL,
        0.0,
        wind=wind,
        wind_max_kw=1.0,
        hydro=hydro,
        hydro_kw=(1.0,),
    )
    assert sol.status == "Optimal"
    assert sol.wind_kw == pytest.approx((1.0,), abs=1e-9)
    assert sol.hydro_kw == pytest.approx((1.0,), abs=1e-9)


def test_hydro_gets_no_firm_credit_in_the_power_floor() -> None:
    load = np.ones(2)
    unit = lp.UnitNPC(**{**SUN_ONLY.__dict__, "battery_inverter_kw": 5.0})
    hydro = (lp.WindColumn("hydro:1", np.ones(2), 0.0),)
    sol = lp.solve(
        load, np.zeros(2), unit, IDEAL, 0.0, firm_min_kw=1.0, hydro=hydro, hydro_kw=(2.0,)
    )
    assert sol.status == "Optimal" and sol.floored
    assert sol.battery_inverter_kw + sol.genset_kw == pytest.approx(1.0, abs=1e-9)


def test_no_hydro_is_the_model_before() -> None:
    load = np.ones(48)
    cf = np.tile(np.r_[np.zeros(6), np.ones(12), np.zeros(6)], 2)
    unit = lp.UnitNPC(
        pv_kwp=1000.0,
        battery_kwh=300.0,
        battery_inverter_kw=200.0,
        genset_kw=1e6,
        genset_kept_kw=1e6,
        energy_genset_kwh=1e6,
        unserved_kwh=1e6,
    )
    a = lp.solve(load, cf, unit, IDEAL, 0.0)
    b = lp.solve(load, cf, unit, IDEAL, 0.0, hydro=(), hydro_kw=())
    assert (a.rows, a.cols, a.objective, a.pv_kwp, a.battery_kwh) == (
        b.rows,
        b.cols,
        b.objective,
        b.pv_kwp,
        b.battery_kwh,
    )
    assert b.hydro_kw == ()
    with pytest.raises(ValueError, match="hydro_kw"):
        lp.solve(load, cf, unit, IDEAL, 0.0, hydro=(lp.WindColumn("h", cf, 0.0),))
