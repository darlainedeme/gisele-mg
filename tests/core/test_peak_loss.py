"""The defect: the three power flows stand at the P50 coincident design peak (each customer's own
peak times the peak multiplier), and the year's hours were read as a share of the highest hourly
load, so an hour at 31 kW was charged the losses of a flow at 100 kW."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest

from gisele.core.block3.profiles import coincidence
from gisele.core.block7 import engine
from gisele.core.block7.catalogue import ABC
from gisele.core.block7.network import (
    Lifetime,
    load_losses_kw,
    node_loads,
    run_network,
)
from tests.fixtures import network as vf

ON = {"block7.losses_at_flow_peak": True}
OFF = {"block7.losses_at_flow_peak": False}
LV_ONLY = {"block7.mv_option": "lv_only"}
MV = {"block7.mv_option": "mv"}


def _year(peak_kw: float) -> np.ndarray:
    day = np.array([0.2] * 6 + [0.4] * 11 + [0.8, 1.0, 0.9, 0.7, 0.5, 0.3, 0.2])
    return np.tile(day, 365) * peak_kw


def _village(extra: dict[str, Any], hourly_peak: float = 12.0, **kw: Any) -> Any:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.8)
    hourly = _year(hourly_peak)
    inputs = vf.village_inputs(
        r, cu, {**LV_ONLY, **extra}, hourly_load_kw=hourly, load_by_year={1: hourly}, **kw
    )
    return run_network(inputs), r, cu, hourly


def test_the_years_losses_are_read_against_the_flows_own_load() -> None:
    on, r, cu, hourly = _village(ON)
    load, cust = node_loads(r, cu, cu.p50, 0.0)
    best = engine.design(
        r, load, cust, int(on.feeders_chosen), ABC, coincidence, reach_nodes=r.terminals
    )
    at50 = engine.check(r, best, load, cust, ABC, coincidence, engine.DesignParams(), True)
    flow_kw = float(at50["coincident_load_kw"])
    assert flow_kw > 2.0 * float(hourly.max())  # the two peaks are not the same thing
    x = {k: float(v.value) for k, v in on.losses.items()}
    levels = {"peak": x["peak_kw"], "half": x["half_load_kw"], "fifth": x["fifth_load_kw"]}
    assert x["reference_peak_kw"] == pytest.approx(flow_kw, rel=1e-3)
    want = float(load_losses_kw(levels, hourly, x["reference_peak_kw"]).sum())
    assert x["annual_kwh"] == pytest.approx(want, rel=1e-2)  # the levels are stored rounded
    # the hour of highest load loses what a flow at that load loses, near (12 / flow) squared
    at_peak = float(load_losses_kw(levels, np.array([hourly.max()]), x["reference_peak_kw"])[0])
    assert at_peak < 0.4 * levels["peak"]


def test_the_choice_values_the_losses_at_the_same_reference() -> None:
    hourly = _year(12.0)
    kw = {"loss_value_usd_kwh": 0.3, "discount_rate": 0.06, "project_years": 20}
    on, *_ = _village(ON, **kw)
    off, *_ = _village(OFF, **kw)
    a = {x["k"]: x for x in off.search if x["lifetime_usd"] is not None}
    b = {x["k"]: x for x in on.search if x["lifetime_usd"] is not None}
    assert a and set(a) == set(b)
    for k, row in b.items():
        ratio = (float(hourly.max()) / float(row["loss_ref_kw"])) ** 2
        assert row["losses_pv_usd"] == pytest.approx(a[k]["losses_pv_usd"] * ratio, rel=2e-2)


def test_pv_scales_with_the_square_of_the_load_the_flow_stood_at() -> None:
    life = Lifetime(no_load_usd_per_kw=10.0, peak_load_usd_per_kw=100.0, ref_kw=30.0)
    assert life.pv(1.0, 2.0) == 210.0
    assert life.pv(1.0, 2.0, 60.0) == pytest.approx(10.0 + 200.0 / 4.0)


def test_an_mv_design_reads_its_lines_and_windings_the_same_way() -> None:
    r = vf.hamlets_route(150.0)
    cu = vf.village_customers(r, 0.8)
    hourly = _year(12.0)
    kw: dict[str, Any] = {"hourly_load_kw": hourly, "load_by_year": {1: hourly}}
    off = run_network(vf.village_inputs(r, cu, {**MV, **OFF}, **kw))
    on = run_network(vf.village_inputs(r, cu, {**MV, **ON}, **kw))
    a = {k: float(v.value) for k, v in off.losses.items()}
    b = {k: float(v.value) for k, v in on.losses.items()}
    assert b["reference_peak_kw"] > float(hourly.max())
    assert b["no_load_annual_kwh"] == a["no_load_annual_kwh"]  # the iron does not change
    assert b["load_annual_kwh"] < 0.5 * a["load_annual_kwh"]


def _dump(res: Any) -> dict[str, Any]:
    out = json.loads(res.model_dump_json(exclude={"serial", "timings", "layers"}))
    out.get("parameters", {}).pop("losses_at_flow_peak", None)
    return out


def test_off_moves_nothing() -> None:
    base, *_ = _village(OFF)
    off, *_ = _village({"block7.losses_at_flow_peak": False})
    assert _dump(base) == _dump(off)
    assert "reference_peak_kw" not in base.losses
    assert all("loss_ref_kw" not in x for x in base.search)
