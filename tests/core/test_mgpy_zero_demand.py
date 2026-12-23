"""MicroGridsPy in a year with no demand: upstream's Maximum_Lost_Load bounds a year's lost load as
a share of that year's demand, so a year with no demand raised ZeroDivisionError and the screening
view failed at Southfield and Longmeadow (Table C). The limit is skipped in such a year, marked
`gisele:` in the resolution module, and every year with demand keeps upstream's constraint, so no
number moves where there is demand. Written before the code."""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import numpy as np
import pytest

pytest.importorskip("pyomo.environ")

from pyomo.environ import Constraint

from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6.mgpy import resolution
from tests.core.test_mgpy import PORT, _village

NO_AGEING = {"ws05.asset_ageing_enabled": False}


def test_the_version_moves() -> None:
    # mgpy/16 is this fix's; a later change moves it on
    assert int(mb.CODE_VERSION.split("/")[1]) >= 16


def test_the_limit_is_skipped_only_in_a_year_without_demand() -> None:
    calls: list[tuple[int, int]] = []

    def upstream(model: object, s: int, yt: int) -> str:
        calls.append((s, yt))
        return "upstream's constraint"

    rule = resolution._skip_without_demand(upstream)
    demand = {(1, 1, 1): 0.0, (1, 1, 2): 0.0, (1, 2, 1): 0.0, (1, 2, 2): 3.0}
    model = SimpleNamespace(periods=[1, 2], Energy_Demand=demand)
    assert rule(model, 1, 1) is Constraint.Skip
    assert rule(model, 1, 2) == "upstream's constraint"
    assert calls == [(1, 2)]


def test_a_year_without_demand_solves() -> None:
    base, _ = mb.run_mgpy(dataclasses.replace(_village(), asset_ageing=NO_AGEING))
    v = dataclasses.replace(_village(), asset_ageing=NO_AGEING)
    late = dataclasses.replace(v, load_by_year={1: np.zeros(8760), 2: v.load_by_year[2]})
    r, _ = mb.run_mgpy(late)
    assert r.status == "computed", r.message
    first, second = r.sizes_by_step
    assert first["pv_kwp"] == pytest.approx(0.0, abs=1e-6)
    # the year with demand is sized as before
    assert second["pv_kwp"] == pytest.approx(base.sizes_by_step[1]["pv_kwp"], rel=1e-3)


def test_no_number_moves_where_every_year_has_demand() -> None:
    """The village at the figures before this guard, with PV's and the battery's O&M on
    their hardware since step 2 (mgpy/23: NPC 21,363.76 and LCOE 0.4428 before, the same 11.591
    kWp)."""
    r, _ = mb.run_mgpy(dataclasses.replace(_village(), asset_ageing=NO_AGEING))
    assert r.status == "computed"
    assert r.npc_usd is not None and r.npc_usd.value == pytest.approx(21292.46, abs=0.01)
    assert r.sizes["pv_kwp"].value == pytest.approx(11.591, abs=1e-3)
    assert r.lcoe_usd_kwh is not None and r.lcoe_usd_kwh.value == pytest.approx(0.4413, abs=1e-4)


def test_the_change_is_marked_and_the_ported_constraints_stay_upstreams() -> None:
    doc = resolution.__doc__ or ""
    assert "the lost-load limit is skipped in a year with no demand" in doc
    src = (PORT / "resolution.py").read_text()
    assert "rule=_skip_without_demand(C.Maximum_Lost_Load)" in src
    assert "# gisele: skipped in a year with no demand" in src
    # constraints.py is generated from upstream and keeps its division
    ported = (PORT / "constraints.py").read_text()
    assert ported.count("def Maximum_Lost_Load(model,s,yt)") == 4
    assert "_skip_without_demand" not in ported


def test_no_load_in_any_year_is_no_load_to_serve() -> None:
    """MicroGridsPy answers as block 6's preview does, "no load to serve", without a solve; the page
    shows a not-run MicroGridsPy as "preview sizing: <reason>"."""
    v = _village()
    empty = dataclasses.replace(v, load_by_year={1: np.zeros(8760), 2: np.zeros(8760)})
    r, files = mb.run_mgpy(empty)
    assert r.status == "not_run" and r.message == "no load to serve"
    assert r.npc_usd is None and r.lcoe_usd_kwh is None and files == {}
    nothing = dataclasses.replace(v, load_by_year={})
    assert mb.run_mgpy(nothing)[0].status == "not_run"
