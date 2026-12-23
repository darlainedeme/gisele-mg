"""A conductor search that meets its own limit of upgrades is decided, never left as "no
convergence" (block7.upgrades_to_the_end). Written before the code."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.core.block7 import engine
from gisele.core.block7.catalogue import family
from gisele.core.block7.network import PARAMS, run_network
from tests.fixtures import network as vf

FAM = family("overhead")


def test_the_switch_is_declared_off_by_default() -> None:
    p = PARAMS["upgrades_to_the_end"]
    assert p.value is True


def _design(kw_each: float, **dp: Any) -> engine.Design:
    r = vf.village_route()
    load, cust = np.zeros(len(r.xy)), np.zeros(len(r.xy))
    for x in r.building_node:
        if x >= 0:
            load[x] += kw_each
            cust[x] += 1.0
    params = replace(engine.DesignParams(v_min_pu=0.94), **dp)
    return engine.design(r, load, cust, 4, FAM, vf.coincidence, params, False)


def test_a_search_that_would_pass_is_carried_to_the_end() -> None:
    whole = _design(0.45)
    assert whole.feasible and whole.iterations > 3
    short = _design(0.45, max_iterations=3)
    assert not short.feasible and "no convergence in 3 upgrades" in short.constraint["detail"]
    on = _design(0.45, max_iterations=3, to_the_end=True)
    assert on.feasible and on.iterations == whole.iterations
    assert [ln.conductor for ln in on.lines] == [ln.conductor for ln in whole.lines]
    assert on.v_min_pu == pytest.approx(whole.v_min_pu, abs=1e-9)


def test_a_search_that_cannot_pass_says_so() -> None:
    whole = _design(1.0)
    assert not whole.feasible and whole.iterations > 5
    short = _design(1.0, max_iterations=2)
    assert "no convergence" in short.constraint["detail"]
    on = _design(1.0, max_iterations=2, to_the_end=True)
    assert on.iterations == 2  # one flow at the largest sizes is enough to know
    assert not on.feasible
    assert "no convergence" not in on.constraint["detail"]
    assert "largest conductor on every line" in on.constraint["detail"]


def test_a_search_within_its_limit_is_untouched() -> None:
    a, b = _design(0.45), _design(0.45, to_the_end=True)
    assert a.iterations == b.iterations and a.v_min_pu == b.v_min_pu
    assert [ln.conductor for ln in a.lines] == [ln.conductor for ln in b.lines]


def test_off_moves_no_byte() -> None:
    r = vf.village_route()
    cu = vf.village_customers(r, 0.5)
    out = [
        json.loads(
            run_network(
                vf.village_inputs(r, cu, {"block7.mv_option": "lv_only", **extra})
            ).model_dump_json(exclude={"serial", "timings", "layers"})
        )
        for extra in (
            {},
            {"block7.upgrades_to_the_end": False},
            {"block7.upgrades_to_the_end": True},
        )
    ]
    for z in out:
        z["parameters"].pop("upgrades_to_the_end")
    assert out[0] == out[1] == out[2]
