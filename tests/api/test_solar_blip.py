"""A PVGIS outage. By default a run made while PVGIS gives no year fails at block 5, naming PVGIS
and the Study options switch, and sizes nothing on another year. With the switch on, that run keeps
NASA POWER's year, never answers a later run, and hands the steps below a key of their own; the next
run asks PVGIS again, and the one after it is answered whole from the cache. Every run's manifest
says which year it sized on."""

from __future__ import annotations

from pathlib import Path

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data import resource
from gisele.data.adapters import MEMO
from gisele.data.cache import Cache
from tests.fixtures import synthetic
from tests.fixtures.pvgis_fake import FakeSolarApis
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)


def _source(client: TestClient, run_id: str) -> str:
    out = client.get(f"/api/runs/{run_id}/blocks/block5").json()
    return str(out["resource"]["annual_kwh_per_kwp"]["sources"][0])


def _manifest(client: TestClient, run_id: str) -> dict:  # type: ignore[type-arg]
    r = client.get(f"/api/runs/{run_id}/manifest")
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def _status(client: TestClient, run_id: str) -> dict[str, str]:
    return {b["block"]: b["status"] for b in client.get(f"/api/runs/{run_id}").json()["blocks"]}


def test_a_run_made_while_pvgis_is_down_is_not_reused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    MEMO.clear()
    ctx = synthetic.build(tmp_path / "data")
    ctx.point_cache = Cache.local(tmp_path / "points")
    client = TestClient(create_app(profile="test", ctx=ctx, home=tmp_path / "home"))
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]

    nasa_ok = {"assumptions": {"block5.solar_fallback_nasa": True}}
    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis(fail_pvgis=True))
    down = client.post("/api/runs", json={"site_id": site, "params": nasa_ok}).json()
    wait_finished(orch, down["run_id"])
    assert _source(client, down["run_id"]).startswith("nasa-power")
    assert _manifest(client, down["run_id"])["solar"]["tag"] == "proxy"

    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis())
    up = client.post("/api/runs", json={"site_id": site, "params": nasa_ok}).json()
    assert not up["cached"] and up["run_id"] != down["run_id"]
    wait_finished(orch, up["run_id"])
    assert _source(client, up["run_id"]).startswith("pvgis")
    rows = _status(client, up["run_id"])
    assert rows["block5"] == "done"
    # the steps below keyed apart from the outage's: the supply is sized again on PVGIS's year
    assert rows["block6_preview@planner"] == "done"

    again = client.post("/api/runs", json={"site_id": site, "params": nasa_ok}).json()
    assert again["cached"] and again["run_id"] == up["run_id"]


def test_by_default_a_run_made_while_pvgis_is_down_fails_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No silent switch to NASA POWER. Block 5 fails with PVGIS's reason and the switch that would
    take NASA POWER's year, nothing is sized on another year, and the next run, once PVGIS answers,
    sizes on PVGIS's year, tagged measured in its manifest."""
    MEMO.clear()
    ctx = synthetic.build(tmp_path / "data")
    ctx.point_cache = Cache.local(tmp_path / "points")
    client = TestClient(create_app(profile="test", ctx=ctx, home=tmp_path / "home"))
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]
    down = FakeSolarApis(fail_pvgis=True)
    monkeypatch.setattr(resource.SOLAR, "http", down)
    run = client.post("/api/runs", json={"site_id": site}).json()["run_id"]
    wait_finished(orch, run)
    rows = {b["block"]: b for b in client.get(f"/api/runs/{run}").json()["blocks"]}
    assert rows["block5"]["status"] == "failed"
    assert "PVGIS did not answer" in rows["block5"]["error"]
    assert "Solar source when PVGIS is down" in rows["block5"]["error"]
    assert not any("power.larc.nasa.gov" in u for u in down.calls)
    assert rows["block6_preview@planner"]["status"] != "done"
    assert _manifest(client, run)["solar"]["source"] is None

    monkeypatch.setattr(resource.SOLAR, "http", FakeSolarApis())
    ok = client.post("/api/runs", json={"site_id": site}).json()
    assert not ok["cached"]
    wait_finished(orch, ok["run_id"])
    sun = _manifest(client, ok["run_id"])["solar"]
    assert sun["source"] == "pvgis" and sun["tag"] == "measured"
    assert sun["label"].startswith("PVGIS 5.3, ")
