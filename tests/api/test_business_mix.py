"""Written before the code."""

from __future__ import annotations

import io
import json
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api import network_run, runner
from gisele.api.app import create_app
from gisele.api.productive_population import FILE, active_loads
from gisele.core import graph
from gisele.data.adapters import MEMO
from tests.api.test_productive_population import read, restored_state
from tests.fixtures import synthetic
from tests.fixtures.golden import block, new_site, run

RATE = 0.03


EDITS: dict[str, dict[str, Any]] = {
    "today": {"block3.population_growth": 0, "block7.coincident_design_load": False},
    "growth": {"block3.population_growth": RATE},
    "hour": {"block7.coincident_design_load": True},
    "both": {"block3.population_growth": RATE, "block7.coincident_design_load": True},
}


class Ran:
    """One run of the synthetic site, in its own home."""

    def __init__(self, ctx: Any, home: Any, edits: dict[str, Any]) -> None:
        kept = {"block1", "block2", "block3", "block4"}
        self.client = TestClient(
            create_app(
                profile="test",
                ctx=ctx,
                home=home,
                skip=tuple(n.id for n in graph.nodes() if n.id not in kept),
            )
        )
        params = {"mode": "fixed_offer", "supply_engine": "preview_only", "assumptions": edits}
        self.rid = run(self.client, new_site(self.client), params)

    def file(self, name: str) -> bytes:
        return read(self.client, self.rid, name)

    def block(self, name: str) -> dict[str, Any]:
        return block(self.client, self.rid, name)

    def state(self) -> Any:
        return restored_state(self.client, self.rid)

    def index(self) -> list[float]:
        return [float(x) for x in self.block("block3")["household_growth"]["by_year"]]


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Ran]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("mix_data"))
    return {k: Ran(ctx, tmp_path_factory.mktemp(f"mix_{k}"), e) for k, e in EDITS.items()}


def test_growth_keeps_todays_businesses(runs: dict[str, Ran]) -> None:
    a, b = (json.loads(runs[k].file(FILE)) for k in ("today", "growth"))
    assert "growth" not in a
    assert b["growth"]["by_year"] == {
        str(y): pytest.approx(x) for y, x in enumerate(runs["growth"].index(), 1)
    }
    # the same places, the same activities, the same years
    key = ("id", "activity_id", "building_id", "years", "entrepreneur_years")
    assert [[p[k] for k in key] for p in a["placements"]] == [
        [p[k] for k in key] for p in b["placements"]
    ]


def test_their_load_and_number_scale_with_the_households(runs: dict[str, Ran]) -> None:
    rec = json.loads(runs["today"].file(FILE))
    index = runs["growth"].index()
    a, b = (runs[k].block("block4") for k in ("today", "growth"))
    # v2's resource-sized machines are sized from the land, not the households: they stay
    n_machines = len((rec.get("machines") or {}).get("ids") or [])
    kept = {f"candidate, {t}" for t in (rec.get("machines") or {}).get("by_activity") or {}}
    for y0, y1, x in zip(a["by_year"], b["by_year"], index, strict=True):
        assert y1["users"]["p50"] - n_machines == pytest.approx(
            (y0["users"]["p50"] - n_machines) * x
        )
        assert y1["new_entrepreneurs"]["p50"] == pytest.approx(y0["new_entrepreneurs"]["p50"] * x)
    for y, x in (("year1", index[0]), ("year5", index[4])):
        for k, day in a["daily_by_activity_kw"][y].items():
            f = 1.0 if k in kept else x
            np.testing.assert_allclose(
                b["daily_by_activity_kw"][y][k], np.array(day) * f, atol=2e-6
            )
    # the rated power of one business does not move, only how many it stands for
    assert a["loads"] == b["loads"] or [z["rated_kw"] for z in a["loads"]] == [
        z["rated_kw"] for z in b["loads"]
    ]


def test_the_network_counts_the_businesses_each_place_stands_for(
    runs: dict[str, Ran], monkeypatch: pytest.MonkeyPatch
) -> None:
    state, grown = (runs[k].state() for k in ("today", "growth"))
    x = runs["growth"].index()[-1]
    loads = runner.output_json(grown, "block4")["loads"]
    assert all("units" not in ld for ld in active_loads(state, loads, 20))
    units = {ld["id"]: ld.get("units") for ld in active_loads(grown, loads, 20)}
    assert any(u == pytest.approx(x) for u in units.values())
    ids = runner.twin_table(state).column("id").astype(str)
    monkeypatch.setattr(network_run, "design_year_load", lambda s: (20, np.zeros(8760)))
    a, _ = network_run.customers(state, ids, horizon=True)
    b, _ = network_run.customers(grown, ids, horizon=True)
    plain = float(a.productive_kw.sum())
    assert plain * (1.0 - 1e-9) <= float(b.productive_kw.sum()) <= plain * x * (1.0 + 1e-9)
    assert [m["motor_kw"] for m in a.motors] == [m["motor_kw"] for m in b.motors]
    assert [c["kw"] for c in a.connections] == [c["kw"] for c in b.connections]


@pytest.mark.parametrize("name", ["hour", "both"])
def test_the_design_hour_reads_the_runs_own_hours(
    runs: dict[str, Ran], monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    state = runs[name].state()
    ids = runner.twin_table(state).column("id").astype(str)
    monkeypatch.setattr(network_run, "design_year_load", lambda s: (20, np.zeros(8760)))
    cu, info = network_run.customers(state, ids, horizon=True)
    t = pq.read_table(io.BytesIO(runs[name].file("load_8760.parquet")))
    at = t["year"].to_numpy() == 20
    prod = t["productive_kw"].to_numpy()[at].astype(float)
    res = t["residential_public_kw"].to_numpy()[at].astype(float)
    k = int(np.argmax(prod + res))
    assert info["sets"]["design_load"]["hour"] == k % 24
    # on the buildings and the household businesses together, the hour's own productive load (a
    # load that is shut then keeps a watt)
    total = float(cu.hour_productive_kw.sum()) + info["new_entrepreneur_total_kw"]
    assert total == pytest.approx(float(prod[k]), abs=0.001 * max(len(cu.connections), 1) + 1e-3)
    np.testing.assert_allclose(cu.hour_kw - cu.hour_productive_kw, cu.peak_kw - cu.productive_kw)
    # no load above its rating (`productive_kw` is 70% of it)
    assert np.all(cu.hour_productive_kw <= cu.productive_kw / 0.7 + 0.001 * 50)
    assert cu.day_kw is not None and cu.run_extra_kw is not None and cu.run_extra_kw.min() >= 0
    # the switch off: none of it
    off, _ = network_run.customers(runs["today"].state(), ids, horizon=True)
    assert off.hour_kw is None and off.day_kw is None
