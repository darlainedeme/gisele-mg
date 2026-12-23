"""Productive loads enter the network's design load at their value in the design hour, from their
own daily profiles, not at 70% of rating on top of every household's evening peak. Written before
the code. The motor-start check, the service drops and the connection limits keep each load's own
rated power."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.core.block3 import model as m3
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.block7 import mv
from gisele.core.block7.design_load import DayCase, design_hours
from gisele.core.block7.network import PARAMS, DesignJob, design_job, run_network
from tests.core.test_block3 import _village
from tests.fixtures import network as vf

EVENING = np.zeros(24)
EVENING[18:22] = [0.5, 0.9, 1.0, 0.7]
EVENING[6:18] = 0.2
MILL = np.zeros(24)
MILL[9:15] = 2.0
SHOP = np.zeros(24)
SHOP[8:21] = 0.1
KIOSK = np.zeros(24)
KIOSK[17:22] = 0.3
LOADS = [
    {"id": "mill", "type_id": "hammer_mill", "status": "candidate_v2", "rated_kw": 7.5,
     "daily_kwh_year1": 12.0},
    {"id": "s1", "type_id": "retail_shop", "status": "existing_untyped", "rated_kw": 0.35,
     "daily_kwh_year1": 1.0},
    {"id": "s2", "type_id": "bar_restaurant", "status": "existing_untyped", "rated_kw": 0.9,
     "daily_kwh_year1": 3.0},
]  # fmt: skip
GROUPS = {
    "candidate, hammer_mill": MILL.tolist(),
    "found, activity not typed": (4.0 * SHOP).tolist(),
    "household businesses": KIOSK.tolist(),
}
RESIDENTIAL = np.tile(40.0 * EVENING, 365)
PRODUCTIVE = np.tile(MILL + 4.0 * SHOP + KIOSK, 365)
LEVEL_OFF = {"block3.household_peak_by_level": False}


def test_the_switches_are_declared_off_by_default() -> None:
    p = PARAMS["coincident_design_load"]
    assert p.value is True
    q = m3.PARAMS["household_peak_by_level"]
    assert q.value is True


def test_the_design_hour_is_the_sites_highest_and_the_loads_take_their_own_value_then() -> None:
    h = design_hours(RESIDENTIAL, PRODUCTIVE, GROUPS, LOADS)
    assert h.hour == 20 and 9 <= h.daytime_hour < 15
    # the mill is shut in the evening: nothing of its 7.5 kW enters the evening peak
    assert h.at_hour["mill"] == 0.0
    # the untyped shops share their group's hour by their daily energy
    assert h.at_hour["s1"] == pytest.approx(0.1) and h.at_hour["s2"] == pytest.approx(0.3)
    assert h.entrepreneurs_hour == pytest.approx(0.3)
    # together, exactly the site's productive load in that hour of the hourly year
    total = sum(h.at_hour.values()) + h.entrepreneurs_hour
    assert total == pytest.approx(float(PRODUCTIVE[20]))
    # and in the daytime hour
    total = sum(h.at_daytime.values()) + h.entrepreneurs_daytime
    assert total == pytest.approx(float(PRODUCTIVE[h.daytime_hour]))
    assert h.at_daytime["mill"] == pytest.approx(2.0)
    # the households then, as a share of their own highest hour
    assert h.household_share == pytest.approx(0.2)


def test_a_seasonal_year_scales_the_day_to_the_hour_it_stands_for() -> None:
    prod = PRODUCTIVE.copy()
    prod[4800:5520] *= 1.5  # a harvest month
    h = design_hours(RESIDENTIAL, prod, GROUPS, LOADS)
    total = sum(h.at_daytime.values()) + h.entrepreneurs_daytime
    assert total == pytest.approx(float(prod.max()))
    assert h.at_daytime["mill"] == pytest.approx(3.0)


def test_no_load_goes_above_its_own_rating() -> None:
    groups = {"candidate, hammer_mill": (10.0 * MILL).tolist()}
    prod = np.tile(10.0 * MILL, 365)
    h = design_hours(RESIDENTIAL, prod, groups, LOADS[:1])
    assert h.at_daytime["mill"] == pytest.approx(7.5)
    # a load that stands for 1.5 businesses (population growth) may go to 1.5 ratings
    h = design_hours(RESIDENTIAL, prod, groups, [{**LOADS[0], "units": 1.5}])
    assert h.at_daytime["mill"] == pytest.approx(11.25)


def test_a_site_with_no_productive_load() -> None:
    h = design_hours(RESIDENTIAL, np.zeros(8760), {}, [])
    assert h.hour == 20 and not h.at_hour and h.entrepreneurs_hour == 0.0


def _mill_village(hour: float | None = None, far: bool = True) -> tuple[Any, Any]:
    """The village with a 20 kW machine at its last house: rated at 14 kW (0.7) in the design
    load, or `hour` kW in the design hour with the switch on."""
    r = vf.village_route()
    cu = vf.village_customers(r, 0.1)
    n = len(r.building_ids)
    i = n - 1
    prod = np.zeros(n)
    prod[i] = 14.0
    own = cu.peak_kw + prod
    motors = ({"id": "x", "building": i, "type_id": "hammer_mill", "type": "Hammer mill",
               "motor_kw": 20.0, "three_phase": True, "mill": True},)  # fmt: skip
    cu = replace(cu, peak_kw=own, productive_kw=prod, horizon=cu.p90, horizon_kw=own, motors=motors)
    if hour is not None:
        hp = np.zeros(n)
        hp[i] = hour
        dayp = np.zeros(n)
        dayp[i] = 4.0
        run = np.zeros(n)
        run[i] = 10.0
        res = own - prod
        cu = replace(cu, hour_kw=res + hp, hour_productive_kw=hp, hour_horizon_kw=res + hp,
                     day_kw=0.2 * res + dayp, day_productive_kw=dayp, run_extra_kw=run)  # fmt: skip
    return r, cu


LV = {"block7.mv_option": "lv_only"}


def test_off_moves_no_byte() -> None:
    r, cu = _mill_village()
    a = run_network(vf.village_inputs(r, cu, {**LV, "block7.coincident_design_load": False}))
    b = run_network(vf.village_inputs(r, cu, {**LV, "block7.coincident_design_load": False}))
    x, y = (json.loads(z.model_dump_json(exclude={"serial", "timings", "layers"})) for z in (a, b))
    # an entered value reads as the user's, not the default's
    for z in (x, y):
        assert z["parameters"].pop("coincident_design_load")["value"] is False
    assert x == y and "design_load" not in x["connected_set"]


def test_the_network_is_sized_on_the_hour_and_motors_start_on_rated_power() -> None:
    r, cu = _mill_village()
    before = run_network(vf.village_inputs(r, cu, LV))
    r, cu = _mill_village(0.0)
    after = run_network(vf.village_inputs(r, cu, LV))
    assert before.status == after.status == "computed"
    peak = lambda x: sum(f.coincident_peak_kw for f in x.feeders)  # noqa: E731
    assert peak(after) < peak(before) - 10.0
    # the same motor, at the same rated power, at the same pole
    (m0,), (m1,) = (x.electrical["motor_starting"]["rows"] for x in (before, after))
    assert m0["motor_kw"] == m1["motor_kw"] == 20.0
    assert [z["start_kva"] for z in m0["methods"]] == [z["start_kva"] for z in m1["methods"]]


def test_the_service_drop_keeps_the_machines_own_power() -> None:
    on = {**LV, "block7.conductor_datasheets": True}
    r, cu = _mill_village()
    a = run_network(vf.village_inputs(r, cu, on)).electrical
    r, cu = _mill_village(0.0)
    b = run_network(vf.village_inputs(r, cu, on)).electrical
    pick = lambda e: next(v for k, v in e.items() if "drop" in k and isinstance(v, dict))  # noqa: E731
    assert pick(a).get("upsized") == pick(b).get("upsized")


def _job(day: float | None = None) -> tuple[Any, DesignJob]:
    from gisele.core.block7 import engine

    r = vf.village_route()
    n = len(r.xy)
    load, cust = np.zeros(n), np.zeros(n)
    for x in r.building_node:
        if x >= 0:
            load[x] += 0.1
            cust[x] += 1.0
    far = int(r.building_node[-1])
    nodes = np.asarray(r.terminals, dtype=np.int64)
    job = DesignJob(2, load, cust, "overhead", engine.DesignParams(), vf.coincidence, nodes,
                    grow_load=load, grow_cust=cust)  # fmt: skip
    if day is None:
        return r, job
    dl = 0.2 * load
    dl[far] += day
    return r, replace(job, day=DayCase(dl, cust, None, np.zeros(n), 0.8))


def test_the_daytime_case_upsizes_where_machines_cluster_and_never_shrinks() -> None:
    r, job = _job()
    light = design_job(r, job).grown
    r, heavy_job = _job(40.0)
    heavy = design_job(r, heavy_job).grown
    r, idle_job = _job(0.0)
    idle = design_job(r, idle_job).grown
    size = lambda d: {(ln.feeder, ln.child): ln.conductor for ln in d.lines}  # noqa: E731
    assert light is not None and heavy is not None and idle is not None
    if heavy.feasible:
        assert any(size(heavy)[k] > v for k, v in size(light).items())
        assert all(size(heavy)[k] >= v for k, v in size(light).items())
        assert all(heavy.breakers_a[f] >= a for f, a in light.breakers_a.items())
    # a daytime below the evening changes nothing
    assert size(idle) == size(light) and idle.breakers_a == light.breakers_a
    assert idle.v_min_pu == light.v_min_pu


def test_a_transformer_carries_its_largest_machine_running() -> None:
    r = vf.hamlets_route(1500.0)
    cu = vf.village_customers(r, 0.03)
    params = {"block7.lv_max_reach_m": 600.0, "block7.transformer_colocation_m": 0.0,
              "block7.single_phase_transformers": False, "block7.mv_option": "mv_lv"}  # fmt: skip
    n = len(r.building_ids)
    base = replace(cu, horizon=cu.p90, horizon_kw=cu.peak_kw, hour_kw=cu.peak_kw,
                   hour_productive_kw=np.zeros(n), hour_horizon_kw=cu.peak_kw,
                   day_kw=0.2 * cu.peak_kw, day_productive_kw=np.zeros(n),
                   run_extra_kw=np.zeros(n))  # fmt: skip
    run = np.zeros(n)
    run[-1] = 30.0
    a = run_network(vf.village_inputs(r, base, params)).mv_option["design"]["clusters"]
    b = run_network(vf.village_inputs(r, replace(base, run_extra_kw=run), params)).mv_option[
        "design"
    ]["clusters"]
    grew = [
        y["rating_kva"] for x, y in zip(a, b, strict=True) if x["rating_kva"] != y["rating_kva"]
    ]
    assert grew and min(grew) * 0.8 * 0.8 >= 30.0 - 1e-6
    assert mv.smallest_rating(30.0 / 0.8, (25, 50, 100), 0.8) == 50


# ------------------------------------------------- each household's peak at its own service level


def _demand(**assumptions: Any) -> Any:
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_village(),
            offer=m3.Offer(tariff_usd_per_kwh=0.10),
            draws=60,
            assumptions=assumptions or None,
        )
    )


def test_a_households_peak_follows_the_levels_it_draws() -> None:
    base = _demand(**LEVEL_OFF)
    same = _demand(**{"block3.household_peak_by_level": False})
    assert base.model_dump_json() == same.model_dump_json()
    assert "household_peak_by_level" not in base.parameters
    on = _demand(**{"block3.household_peak_by_level": True})
    a, b = base.bundles["central"].buildings, on.bundles["central"].buildings
    # only the peak column moves: energy, probability and level stay
    for x, y in zip(a, b, strict=True):
        assert replace_peak(x) == replace_peak(y)
    # without RAMP's series every level has the placeholder's one shape: the peaks agree
    res = [(x, y) for x, y in zip(a, b, strict=True) if x.customer_class == "residential"]
    for x, y in res:
        assert y.peak_kw == pytest.approx(x.peak_kw, abs=2e-4)


def replace_peak(row: Any) -> dict[str, Any]:
    return {k: v for k, v in row.model_dump().items() if k != "peak_kw"}


def test_a_mean_household_takes_every_levels_own_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    from gisele.core.block3 import demand as d

    def shape(_arch: Any, w: float) -> np.ndarray:
        day = np.ones(24)
        if w <= 25:
            day[20] = 30.0  # the lowest level's evening peak
        return np.tile(day / day.sum() / 365.0, 365)

    monkeypatch.setattr(d.prof, "household_year_shape", shape)
    peaky, flat = float(shape(None, 25.0).max()), float(shape(None, 100.0).max())
    off, on = _demand(**LEVEL_OFF), _demand(**{"block3.household_peak_by_level": True})
    pairs = [
        (x, y)
        for x, y in zip(
            off.bundles["central"].buildings, on.bundles["central"].buildings, strict=True
        )
        if x.customer_class == "residential" and x.kwh_day > 0
    ]
    between = 0
    for x, y in pairs:
        year = x.kwh_day * 365.0
        # today: the whole energy at the modal level's one peak share
        assert min(abs(x.peak_kw - year * s) for s in (peaky, flat)) < 2e-3
        assert year * flat - 2e-3 <= y.peak_kw <= year * peaky + 2e-3
        between += year * flat + 1e-3 < y.peak_kw < year * peaky - 1e-3
    assert between > len(pairs) / 2
