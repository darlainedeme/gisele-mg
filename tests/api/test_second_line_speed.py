"""The second line sooner, with nothing else changed: productive use v2's site features computed
once a site rather than at every tariff, and the whole range's full-year sizings run at once on
threads. The synthetic run where price and uptake never meet, with productive use v2 on, gives the
same output for every block both ways."""

from __future__ import annotations

import io
import json
import threading
import time
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import affordability as aff
from gisele.api import productive_v2
from gisele.api.app import create_app
from gisele.core import canonical
from gisele.data import geoparquet, layout
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
# productive use v2 on (the default) and dear panels: on the investor lens price and uptake
# never meet, and the whole range's search runs its golden-section steps, sizes its smallest
# on the full year and reads a sensitivity line (the planner lens meets at a fixed point)
NEVER_MEET = {"assumptions": {"catalogue.pv_module": 2.0}}


def _clear() -> None:
    with productive_v2._LOCK:
        productive_v2._CACHE.clear()
        productive_v2._SITE.clear()


def _run(tmp: Path, name: str, ctx: Any) -> tuple[Any, str]:
    app = create_app(profile="test", ctx=ctx, home=tmp / f"{name}_home")
    client = TestClient(app)
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()
    run = client.post(
        "/api/runs", json={"site_id": site["site"]["site_id"], "params": NEVER_MEET}
    ).json()
    services = client.app.state.services()[0]  # type: ignore[attr-defined]
    row = wait_finished(services, run["run_id"])
    assert row["status"] == "done", row
    return services, run["run_id"]


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The run as it computes now, then as it computed before: the site features at every
    tariff and the sizings one after another. Each in an app of its own, so no block of
    the second comes from the first's cache."""
    MEMO.clear()
    tmp = tmp_path_factory.mktemp("speed")
    ctx = synthetic.build(tmp / "data")
    out: dict[str, Any] = {"calls": 0, "states": {}}
    real_features = productive_v2.site_features
    real_range = aff.affordability_range
    lock = threading.Lock()

    def counted(*a: Any, **k: Any) -> Any:
        with lock:
            out["calls"] += 1
        return real_features(*a, **k)

    def kept(state: Any) -> Any:
        with lock:
            out["states"].setdefault(state.lens, state)
        return real_range(state)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(productive_v2, "site_features", counted)
        m.setattr(aff, "affordability_range", kept)
        _clear()
        out["now"] = _run(tmp, "now", ctx)

    def every_time(
        ctx: Any, aoi: Any, twin_bytes: bytes, b4: Any, pins: Any, cat: Any, versions: Any
    ) -> Any:
        twin = geoparquet.from_arrow(pq.read_table(io.BytesIO(twin_bytes)))
        return real_features(ctx, aoi, twin, b4, pins, cat)

    with pytest.MonkeyPatch.context() as m:
        m.setattr(productive_v2, "site_features_once", every_time)
        m.setattr(aff, "SIZE_AT_ONCE", False)
        _clear()
        out["before"] = _run(tmp, "before", ctx)
    _clear()
    return out


def _range(services: Any, run_id: str, lens: str) -> dict[str, Any]:
    key = layout.run_file(run_id, f"affordability_range@{lens}", "output.json")
    got: dict[str, Any] = json.loads(services.runs.get_bytes(key))
    return got


def test_the_site_features_are_computed_once_a_site(runs: dict[str, Any]) -> None:
    services, run_id = runs["now"]
    # once for the run's own block 4, the loop's passes, the headline's search and the whole
    # range's, on both lenses, at every tariff they tried
    assert runs["calls"] == 1
    out = _range(services, run_id, "investor")
    assert out["status"] == "computed", out
    assert len({r["tariff_usd_kwh"] for r in out["scan"]}) >= 3, out["scan"]
    assert out["unbounded"]["at"] and [r["status"] for r in out["sensitivities"]] == ["computed"]


def test_every_block_is_the_same_as_before(runs: dict[str, Any]) -> None:
    (s_now, r_now), (s_before, r_before) = runs["now"], runs["before"]
    now = {b["block"]: b["output_sha256"] for b in s_now.registry.get_blocks(r_now)}
    before = {b["block"]: b["output_sha256"] for b in s_before.registry.get_blocks(r_before)}
    assert sorted(now) == sorted(before)
    assert {k for k in now if now[k] != before[k]} == set()
    for lens in ("planner", "investor"):
        assert canonical.canonical_json(_range(s_now, r_now, lens)) == canonical.canonical_json(
            _range(s_before, r_before, lens)
        )


def test_three_sizings_at_once_are_the_ones_in_a_row(
    runs: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    state = runs["states"]["investor"]
    design = aff._Design(state)
    tariffs = [0.3, 0.6, 1.2]  # USD/kWh
    spans: dict[float, tuple[str, float, float]] = {}
    real = aff.run_pass

    def timed(state: Any, design: Any, tariff: float, final: bool = False, **k: Any) -> Any:
        t0 = time.perf_counter()
        got = real(state, design, tariff, final=final, **k)
        spans[round(tariff, 9)] = (threading.current_thread().name, t0, time.perf_counter())
        return got

    monkeypatch.setattr(aff, "run_pass", timed)
    sized: dict[bool, list[bytes]] = {}
    for at_once in (False, True):
        sizings = aff._Sizings(state, design, at_once)
        try:
            for t in tariffs:
                sizings.start(t)
            sized[at_once] = [canonical.canonical_json(sizings.get(t)) for t in tariffs]
        finally:
            sizings.close()
    assert sized[True] == sized[False]
    # at once: each on a thread of its own, all three running together at some moment
    names = {spans[round(t, 9)][0] for t in tariffs}
    assert len(names) == 3 and all(n.startswith("gisele-sizing") for n in names)
    assert max(spans[round(t, 9)][1] for t in tariffs) < min(spans[round(t, 9)][2] for t in tariffs)
