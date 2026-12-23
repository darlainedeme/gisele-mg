"""A full recompute (`RunParams.fresh`): a fresh run reuses no finished run and
reads no step from the cache, writes nothing back, is registered so no other request reuses it, and
leaves every other run's key as it was. On unchanged code it computes every step again and gets the
same bytes."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.runner import RunParams, aoi_of, fresh_key
from gisele.core.block0.site import SiteCard
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import WAIT_S

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)


@pytest.fixture(scope="module")
def runs() -> dict[str, Any]:
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="fresh_run_"))
    ctx = synthetic.build(tmp / "data")
    client = TestClient(create_app(profile="test", ctx=ctx, home=tmp / "home"))
    api = client.app.state.services()[0]  # type: ignore[attr-defined]
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]
    first = client.post("/api/runs", json={"site_id": site, "params": {}}).json()["run_id"]
    api.wait(first, timeout=WAIT_S)
    assert api.registry.get_run(first)["status"] == "done"
    # the fresh run, with every cache call counted
    reads: list[str] = []
    writes: list[str] = []
    get, put = api.registry.cache_get, api.registry.cache_put

    def counted_get(key: str) -> Any:
        reads.append(key)
        return get(key)

    def counted_put(key: str, *a: Any, **k: Any) -> Any:
        writes.append(key)
        return put(key, *a, **k)

    row = api.registry.get_site(site)
    api.registry.cache_get = counted_get
    api.registry.cache_put = counted_put
    try:
        fresh, cached = api.start_run(
            site, aoi_of(row), SiteCard(**row["site_card"]), RunParams(fresh=True), None
        )
        api.wait(fresh, timeout=WAIT_S)
    finally:
        del api.registry.cache_get, api.registry.cache_put
    return {
        "client": client,
        "api": api,
        "site": site,
        "row": row,
        "first": first,
        "fresh": fresh,
        "cached": cached,
        "reads": reads,
        "writes": writes,
    }


def _blocks(api: Any, run_id: str) -> dict[str, dict[str, Any]]:
    return {b["block"]: b for b in api.registry.get_blocks(run_id)}


def test_a_fresh_run_on_unchanged_code_computes_every_step_and_gets_the_same_bytes(
    runs: dict[str, Any],
) -> None:
    api, first, fresh = runs["api"], runs["first"], runs["fresh"]
    assert fresh != first and runs["cached"] is False
    assert api.registry.get_run(fresh)["status"] == "done"
    mine, theirs = _blocks(api, fresh), _blocks(api, first)
    statuses = {b["status"] for b in mine.values()}
    assert "cached" not in statuses, statuses
    done = [k for k, b in mine.items() if b["status"] == "done"]
    assert len(done) > 20
    for k in done:
        assert mine[k]["output_sha256"] == theirs[k]["output_sha256"], k


def test_a_fresh_run_reads_and_writes_no_step_cache_entry(runs: dict[str, Any]) -> None:
    assert runs["reads"] == [] and runs["writes"] == []


def test_a_fresh_run_is_never_reused_and_the_first_still_is(runs: dict[str, Any]) -> None:
    api, client, site, first, fresh = (
        runs["api"],
        runs["client"],
        runs["site"],
        runs["first"],
        runs["fresh"],
    )
    aoi = aoi_of(runs["row"])
    key = api.run_key(aoi, RunParams(), api.catalogue_digest(aoi))
    assert api.registry.get_run(fresh)["run_key"] == fresh_key(key, fresh) != key
    assert api.registry.find_done_run(key) == first
    again = client.post("/api/runs", json={"site_id": site, "params": {}}).json()
    assert again == {"run_id": first, "cached": True}


def test_the_switch_stays_out_of_every_run_key(runs: dict[str, Any]) -> None:
    api = runs["api"]
    aoi = aoi_of(runs["row"])
    cat = api.catalogue_digest(aoi)
    assert api.run_key(aoi, RunParams(fresh=True), cat) == api.run_key(aoi, RunParams(), cat)


def test_the_api_takes_fresh_for_a_study_and_never_for_a_batch(runs: dict[str, Any]) -> None:
    client, site = runs["client"], runs["site"]
    got = client.post(
        "/api/runs", json={"site_id": site, "params": {"fresh": True}, "batch_id": "b_testing"}
    )
    assert got.status_code == 422
    assert "never of a batch" in got.text


def test_a_run_a_user_starts_from_a_fresh_run_is_not_fresh(runs: dict[str, Any]) -> None:
    """The routes that build a new run from a stored run's parameters drop `fresh`: the edits rerun,
    the field rerun, the assumption change with `start`, the move (`test_power_house_move`) and the
    web app's reruns, which start from the parameters it is served. Each one reuses
    the first run, as a user's run with those parameters does, and the assumption change reads the
    fresh run's own key as its own."""
    client, api, first, fresh = runs["client"], runs["api"], runs["first"], runs["fresh"]
    served = client.get(f"/api/runs/{fresh}").json()["run"]["params"]
    assert "fresh" not in served and api.registry.get_run(fresh)["params"]["fresh"] is True
    rerun = client.post(f"/api/runs/{fresh}/edits/rerun", json={"who": "empty"})
    assert rerun.status_code == 200, rerun.text
    assert rerun.json() == {"run_id": first, "cached": True}
    field = client.post(f"/api/runs/{fresh}/fieldplan/rerun", json={"upload_ids": []})
    assert field.status_code == 200, field.text
    assert (field.json()["run_id"], field.json()["cached"]) == (first, True)
    text = client.get(f"/api/runs/{fresh}/assumptions.csv").text
    back = client.post(f"/api/runs/{fresh}/assumptions", json={"text": text})
    assert back.status_code == 200, back.text
    assert back.json()["same_run_key"] is True and back.json()["params"]["fresh"] is False
    assert (back.json()["run_id"], back.json()["cached"]) == (first, True)
    web = client.post("/api/runs", json={"site_id": runs["site"], "params": served})
    assert web.json() == {"run_id": first, "cached": True}
