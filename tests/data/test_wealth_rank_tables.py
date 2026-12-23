"""A homestead's wealth is ranked among its cell's homesteads of the run's own tables (block 1's
wealth_rank_run_tables). The site's homesteads came from rule 2's tables and the cell's from the
catalogue's, so two groupings were compared; with the switch off they still are, byte for byte."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pytest
import shapely

from gisele.api.runner import RunParams, wealth_rank_run_tables
from gisele.core import wealth as cw
from gisele.core.block1.context import PARAMS as B1
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.types import FeatureSet
from gisele.data import wealth as dw
from tests.core.test_block3 import OFFER, digest
from tests.core.test_fill_wealth import DIST, SIZE, _site_wealth, village

N = 10
IDS = np.array([f"b{i}" for i in range(N)], dtype=object)
# the same ten homesteads' roofed areas in each version's tables: the run's are half as large
ROOF = {None: np.arange(1, N + 1) * 20.0, "h5": np.arange(1, N + 1) * 10.0}


def _cell() -> FeatureSet:
    at = np.linspace(0.0, 0.0001, N)
    return FeatureSet(
        geometry=shapely.points(38.0 + at, -15.0 + at),
        columns={
            "id": IDS,
            "lon": 38.0 + at,
            "lat": -15.0 + at,
            "area_m2": np.full(N, 10.0),
            "class": np.full(N, "residential", dtype=object),
            "households": np.ones(N, dtype=np.int64),
        },
    )


def _columns(b: FeatureSet, version: str | None) -> FeatureSet:
    return FeatureSet(
        geometry=b.geometry,
        columns={
            **b.columns,
            "homestead_found": np.ones(N, dtype=bool),
            "homestead_households": np.ones(N, dtype=np.int64),
            "homestead_area_m2": ROOF[version],
        },
    )


def _inputs(monkeypatch: pytest.MonkeyPatch, run_tables: str | None) -> cw.SiteWealthInputs:
    from gisele.data import homesteads, precompute

    asked: list[str | None] = []

    def site_columns(_ctx: Any, _iso3: str, b: Any, rule_version: str | None = None) -> Any:
        asked.append(rule_version)
        return _columns(b, rule_version)

    monkeypatch.setattr(precompute, "read_precomputed", lambda *_a: (_cell(), None))
    monkeypatch.setattr(homesteads, "site_columns", site_columns)
    one = cw.NationalWealth(np.array([0.5]), np.array([1.0]), np.array([1.0]), 1.0, 1.0, 1)
    nat = dw.National(one, {}, lambda v: v, 1.0, 0.0, {}, "v", "v")
    site = _columns(_cell(), run_tables)
    got = dw.site_inputs(None, "MOZ", site, nat, run_tables=run_tables)  # type: ignore[arg-type]
    assert asked == ([None] if run_tables is None else [None, run_tables])
    return got


def test_the_cell_is_read_from_the_runs_tables_too(monkeypatch: pytest.MonkeyPatch) -> None:
    got = _inputs(monkeypatch, "h5")
    assert got.run_tables == "h5" and got.q_home is not None and got.q_home_run is not None
    # the same ten homesteads on both sides: their ranks are even
    assert got.q_home_run.tolist() == pytest.approx([(i + 0.5) / N for i in range(N)])
    # against the catalogue's, twice as large, every one of them reads poorer: the fault
    assert (got.q_home[1:] < got.q_home_run[1:]).all()
    every = np.ones(N, dtype=bool)
    assert got.on_homesteads(every).q.tolist() == got.q_home.tolist()
    assert got.on_homesteads(every, run_tables=True).q.tolist() == got.q_home_run.tolist()
    assert [t["homesteads_in_tile"] for t in got.tiles_run] == [N]


def test_a_run_on_the_catalogues_tables_has_one_rank(monkeypatch: pytest.MonkeyPatch) -> None:
    got = _inputs(monkeypatch, None)
    assert got.q_home_run is None and got.run_tables is None and got.tiles_run == ()
    every = np.ones(N, dtype=bool)
    assert (
        got.on_homesteads(every, run_tables=True).q.tolist() == got.on_homesteads(every).q.tolist()
    )


def test_block_3_reads_the_runs_rank_only_with_the_switch_on() -> None:
    fs = village(0)
    base, _ = _site_wealth(fs)
    n = len(base.ids)
    two = replace(base, q_home=np.full(n, 0.3), q_home_run=np.full(n, 0.7), run_tables="h5")

    def run(w: cw.SiteWealthInputs, on: bool) -> Any:
        return run_demand(
            DemandInputs(
                site_id="s",
                aoi_hash="h",
                buildings=fs,
                offer=OFFER,
                wealth=w,
                consumption=DIST,
                household_size=SIZE,
                wealth_rank_run_tables=on,
            )
        )

    before = replace(base, q_home=np.full(n, 0.3))
    off, on = run(two, False), run(two, True)
    assert digest(off.model_dump()) == digest(run(before, False).model_dump())  # off: no byte
    assert digest(run(before, True).model_dump()) == digest(off.model_dump())  # one table: none
    assert "ranked_among_tables" not in off.wealth
    assert on.wealth["ranked_among_tables"] == "h5"
    usd = [r.wealth["consumption"]["household_month_usd"][1] for r in (off, on)]
    assert usd[1] > usd[0]


def test_the_switch_is_on_by_default_and_an_edit_turns_it_off() -> None:
    assert B1["wealth_rank_run_tables"].value is True
    assert wealth_rank_run_tables(RunParams()) is True
    off = RunParams(assumptions={"block1.wealth_rank_run_tables": False})
    assert wealth_rank_run_tables(off) is False
