"""A hosted app behind a locked-down network: the basemap through the app's own domain, dead runs
failed instead of polled, failures that name the host."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic

STYLE = (
    b'{"version": 8, "sources": {"openmaptiles": {"type": "vector", '
    b'"url": "https://tiles.openfreemap.org/planet"}}, '
    b'"glyphs": "https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf", '
    b'"sprite": "https://tiles.openfreemap.org/sprites/ofm_f384/ofm", "layers": []}'
)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("hard_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("hard_home"))
    return TestClient(app)


def test_the_basemap_comes_through_the_app(client: TestClient, monkeypatch: Any) -> None:
    calls: list[str] = []

    def fake_get(url: str, **kw: Any) -> httpx.Response:
        calls.append(url)
        if url.endswith("/styles/liberty"):
            return httpx.Response(200, content=STYLE, headers={"content-type": "application/json"})
        return httpx.Response(
            200, content=b"\x1a\x00", headers={"content-type": "application/x-protobuf"}
        )

    monkeypatch.setattr(httpx, "get", fake_get)
    cfg = client.get("/api/config").json()
    assert cfg["basemap_style"] == "/api/basemap/styles/liberty"  # first party, relative
    style = client.get(cfg["basemap_style"]).json()
    assert "tiles.openfreemap.org" not in str(style)
    assert style["sources"]["openmaptiles"]["url"] == "http://testserver/api/basemap/planet"
    assert style["glyphs"].startswith("http://testserver/api/basemap/fonts/")
    tile = client.get("/api/basemap/sprites/ofm_f384/ofm@2x.png")
    assert tile.status_code == 200 and "max-age=86400" in tile.headers["cache-control"]
    n = len(calls)
    client.get(cfg["basemap_style"])
    assert len(calls) == n  # served from memory the second time
    assert client.get("/api/basemap/../secret").status_code == 404


def test_a_basemap_failure_names_the_host(client: TestClient, monkeypatch: Any) -> None:
    def down(url: str, **kw: Any) -> httpx.Response:
        raise httpx.ConnectError("blocked by the proxy")

    monkeypatch.setattr(httpx, "get", down)
    r = client.get("/api/basemap/planet/other.json")
    assert r.status_code == 502 and "tiles.openfreemap.org" in r.json()["detail"]


def test_a_dead_run_is_failed_not_polled_for_ever(client: TestClient) -> None:
    """A run left "running" by a server that went away (a redeploy): the status
    endpoint fails it and its unfinished blocks, with the reason."""
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    orch.REDEPLOY_AFTER_S = 0.0  # the mechanism, not the one-minute grace
    site = client.post(
        "/api/sites",
        json={
            "name": "test site",
            "mode": "point_radius",
            "point": [synthetic.LON0, synthetic.LAT0],
            "radius_m": 300,
            "auto_run": False,
        },
    ).json()["site"]
    registry.create_run(
        "r_dead", site["site_id"], "k-dead", "test", "0", "an-earlier-deploy", 1, {}, "mem://r_dead"
    )
    registry.upsert_block("r_dead", "block1", "running", started_at="2026-01-01T00:00:00+00:00")
    registry.upsert_block("r_dead", "block3", "waiting")
    s = client.get("/api/runs/r_dead").json()
    assert s["run"]["status"] == "failed"
    assert {b["status"] for b in s["blocks"]} == {"failed"}
    assert all("start the run again" in (b["error"] or "") for b in s["blocks"])


def test_a_run_waiting_on_micro_gridspy_is_given_its_solve_time(client: TestClient) -> None:
    """A run of an earlier deploy, computed in the API's own container: MicroGridsPy may
    solve for its 15 minutes while nothing else of the run moves (the preview-first
    design), so a container not computing the run leaves it alone that long, and fails it
    after. (A run on the run worker is judged by its worker's touches.)"""
    import datetime as dt

    from gisele.core.version import git_sha

    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    site = client.post(
        "/api/sites",
        json={
            "name": "test site",
            "mode": "point_radius",
            "point": [synthetic.LON0, synthetic.LAT0],
            "radius_m": 300,
            "auto_run": False,
        },
    ).json()["site"]

    def ago(minutes: float) -> str:
        return (dt.datetime.now(dt.UTC) - dt.timedelta(minutes=minutes)).isoformat()

    for run_id, minutes, dead in (("r_mgpy_slow", 8.0, False), ("r_mgpy_dead", 20.0, True)):
        params = {"supply_engine": "preview"}
        registry.create_run(
            run_id, site["site_id"], f"k-{run_id}", "test", "0", git_sha(), 1, params, "mem://x"
        )
        registry.upsert_block(run_id, "block6_mgpy@planner", "running", started_at=ago(minutes))
        run = registry.get_run(run_id)
        # the run's own stamps as old as the solve
        run["created_at"] = run["updated_at"] = ago(minutes + 1)
        reason = orch.orphan_reason(run, registry.get_blocks(run_id))
        assert (reason is not None) == dead, (run_id, reason)
    # any other step still gets five minutes
    registry.create_run(
        "r_b7_dead", site["site_id"], "k-b7", "test", "0", git_sha(), 1, {}, "mem://y"
    )
    registry.upsert_block("r_b7_dead", "block7@planner", "running", started_at=ago(8.0))
    run = registry.get_run("r_b7_dead")
    run["created_at"] = run["updated_at"] = ago(9.0)
    assert orch.orphan_reason(run, registry.get_blocks("r_b7_dead")) is not None


def test_shutdown_stops_the_worker_pools(tmp_path: Any) -> None:
    MEMO.clear()
    ctx = synthetic.build(tmp_path / "data")
    app = create_app(profile="test", ctx=ctx, home=tmp_path / "home")
    with TestClient(app) as c:
        assert c.get("/api/config").status_code == 200  # starts the services
        orch = app.state.services()[0]
    for pool in (orch.pool, orch.data_pool, orch.io_pool):
        with pytest.raises(RuntimeError):
            pool.submit(print)


def test_wait_holds_until_the_run_has_finished(monkeypatch: Any) -> None:
    """`wait` returns once the run's finish has written its manifest and status, however
    long that takes within the timeout. It gave the finish only 5 s of its own."""
    from types import SimpleNamespace

    from gisele.api import runner

    class Clock:
        """Time for `wait` alone: a sleep moves the clock, and the run's finish is done
        `finish_s` seconds after its blocks, or never."""

        def __init__(self, live: dict[str, Any], finish_s: float | None) -> None:
            self.now, self.live, self.finish_s = 0.0, live, finish_s

        def time(self) -> float:
            return self.now

        def sleep(self, s: float) -> None:
            self.now += s
            if self.finish_s is not None and self.now >= self.finish_s:
                self.live.pop("r", None)

    for finish_s, timeout in ((30.0, 120.0), (None, 60.0)):
        live: dict[str, Any] = {"r": SimpleNamespace(futures={})}
        clock = Clock(live, finish_s)
        monkeypatch.setattr(runner, "time", clock)
        runner.Orchestrator.wait(SimpleNamespace(live=live), "r", timeout=timeout)  # type: ignore[arg-type]
        # a finish slower than 5 s is waited for; one that never comes, until the timeout
        assert ("r" in live) is (finish_s is None)
        assert clock.now == pytest.approx(finish_s or timeout, abs=0.1)
