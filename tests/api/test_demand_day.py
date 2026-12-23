"""Demand's day with productive use in it: the households, public buildings and cooking as block 3
gives them by class, and block 4's productive load as its own class, for years 1 and 5, adding up to
the load Supply serves, with one ceiling for both years. On a run of the synthetic site."""

from __future__ import annotations

import io
import json
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from gisele.api import demand_day as dd
from tests.fixtures import golden


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    root = tmp_path_factory.mktemp("demand_day")
    client = golden.client_on(root / "data", root / "home")
    sid = golden.new_site(client)
    rid = golden.run(
        client, sid, {"bundles": ["central"], "draws": 16, "supply_engine": "preview_only"}
    )
    return client, rid


def _stored(client: TestClient, rid: str) -> tuple[dict[str, Any], bytes]:
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    return (
        json.loads(orch.read(rid, "block3", "output.json")),
        orch.read(rid, "block4", "load_8760.parquet"),
    )


def test_the_day_adds_productive_use_to_block_3s_classes(run: tuple[TestClient, str]) -> None:
    client, rid = run
    r = client.get(f"/api/runs/{rid}/demand/day")
    assert r.status_code == 200, r.text
    got = r.json()
    block3, load = _stored(client, rid)
    assert got["version"] == dd.VERSION and got["unit"] == "kW" and got["bundle"] == "central"
    assert set(got["years"]) == {"year1", "year5"}
    table = pq.read_table(io.BytesIO(load))
    years = np.asarray(table.column("year").to_numpy())
    prod = np.asarray(table.column("productive_kw").to_numpy(), dtype=float)
    rp = np.asarray(table.column("residential_public_kw").to_numpy(), dtype=float)
    for key, y in dd.YEARS:
        classes = got["years"][key]
        # block 3's classes as it stored them
        for name, vals in block3["bundles"]["central"]["daily_by_class_kw"][key].items():
            assert classes[name] == pytest.approx(vals, abs=1e-6)
        # productive use: block 4's year averaged into one day
        want = prod[years == y].reshape(-1, 24).mean(axis=0)
        if want.max() > 0:
            assert classes[dd.PRODUCTIVE] == pytest.approx(want.tolist(), abs=1e-5)
        # the stacked day is the load Supply serves: block 3's day and productive use
        served = (rp[years == y] + prod[years == y]).reshape(-1, 24).mean(axis=0)
        assert got["total_kw"][key] == pytest.approx(served.tolist(), rel=0.02, abs=1e-3)
        # each class's kWh a day is its day's sum
        for name, vals in classes.items():
            assert got["kwh_day"][key][name] == pytest.approx(sum(vals), abs=1e-3)
    assert got["productive"]["included"] is bool(prod.max() > 0)
    # one ceiling for both years
    assert got["y_max_kw"] == pytest.approx(max(max(t) for t in got["total_kw"].values()), abs=1e-6)
    # the served words name no step or field
    for word in ("block 3", "block 4", "Block 4", "load_8760", "P50"):
        assert word not in got["basis"] and word not in got["productive"]["source"]


def test_without_a_productive_load_the_day_says_so() -> None:
    block3 = {"daily_by_class_kw": {"year1": {"households, 25 W": [1.0] * 24}}}
    got = dd.day(block3, None)
    assert set(got["years"]) == {"year1"} and dd.PRODUCTIVE not in got["years"]["year1"]
    assert got["productive"]["included"] is False and dd.NO_PRODUCTIVE in got["basis"]
    assert got["kwh_day"]["year1"] == {"households, 25 W": 24.0}
    # a run stored before the day by class: nothing to show, said plainly
    assert dd.day({}, None)["years"] == {}


def test_an_unknown_run_is_404_and_an_unknown_bundle_422(run: tuple[TestClient, str]) -> None:
    client, rid = run
    assert client.get("/api/runs/r_nowhere/demand/day").status_code == 404
    assert client.get(f"/api/runs/{rid}/demand/day", params={"bundle": "x"}).status_code == 422


def test_item_13_adds_productive_use_parts_and_end_uses_of_the_same_days(
    run: tuple[TestClient, str],
) -> None:
    """On a whole run: the runner stored its basis, and the day carries productive use's two
    parts and the end uses, each adding up to the day it splits."""
    client, rid = run
    got = client.get(f"/api/runs/{rid}/demand/day").json()
    breakdown = got["breakdown"]
    assert breakdown["status"] == "available", breakdown
    assert breakdown["end_use_estimate"]["tag"] == "proxy"
    for key, day in got["years"].items():
        uses = np.sum(list(breakdown["end_uses"][key].values()), axis=0)
        np.testing.assert_allclose(uses, got["total_kw"][key], atol=2e-5)
        parts = np.sum(list(breakdown["productive_use_parts"][key].values()), axis=0)
        np.testing.assert_allclose(parts, day.get(dd.PRODUCTIVE, [0.0] * 24), atol=2e-6)
    years = client.get(f"/api/runs/{rid}/demand/years").json()
    assert years["status"] == "available" and years["bundle"] == "central"


def test_the_day_is_kept_per_deploy_and_its_bytes_are_the_routes(
    run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a hosted image, the day for the default bundle and for the page's `bundle` query is
    kept under `answer-cache/`, byte for byte the route's own; an unknown bundle stays the route's
    422, and another query is answered unkept."""
    from gisele.api import report_cache as rc

    client, rid = run
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    fresh = client.get(f"/api/runs/{rid}/demand/day", params={"bundle": "central"}).content
    fresh_default = client.get(f"/api/runs/{rid}/demand/day").content
    monkeypatch.setenv("GISELE_GIT_SHA", "d" * 40)

    def kept() -> list[str]:
        return sorted(k for k in orch.runs.list(f"{rc.ANSWERS_PREFIX}/{rid}/") if "demand" in k)

    assert kept() == []
    for _ in range(2):
        got = client.get(f"/api/runs/{rid}/demand/day", params={"bundle": "central"})
        assert got.status_code == 200 and got.content == fresh
    assert len(kept()) == 1
    assert client.get(f"/api/runs/{rid}/demand/day").content == fresh_default
    assert len(kept()) == 2  # the default bundle is its own copy
    assert client.get(f"/api/runs/{rid}/demand/day", params={"bundle": "x"}).status_code == 422
    other = client.get(f"/api/runs/{rid}/demand/day", params={"bundle": "central", "t": "1"})
    assert other.status_code == 200 and other.content == fresh
    assert len(kept()) == 2  # neither the 422 nor the other query is kept
