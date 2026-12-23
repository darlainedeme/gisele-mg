"""A registry write that fails never leaves a step pending (Marlow's investor lens on a
second probe). There, block 7 failed with "block7_chosen did not finish" while `block7_chosen` was
still pending: the step had died on its first status write, before it recorded anything, and the
error stayed in its future, read by block 7 as a step that did not finish.

Now a step's row is written again once when its write fails (the statement is an
upsert), and a step that raises outside the paths that record a failure is recorded as
failed with its error. One run of the synthetic site, with the registry's database made
to fail the first "waiting" write of one step once and of another twice."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.db import DatabaseError
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
BLIP = "execute failed: server closed the connection unexpectedly"


def test_a_failed_status_write_is_tried_again_and_never_leaves_a_step_pending(
    tmp_path: Path,
) -> None:
    MEMO.clear()
    ctx = synthetic.build(tmp_path / "data")
    client = TestClient(create_app(profile="test", ctx=ctx, home=tmp_path / "home"))
    api = client.app.state.services()[0]  # type: ignore[attr-defined]
    db = api.registry.db
    execute = db.execute
    # (step, status) -> how many of its writes fail
    left = {("block7_chosen@investor", "waiting"): 1, ("block7_plots@planner", "waiting"): 2}
    failed: list[tuple[str, str]] = []

    def blip(sql: str, params: Any = ()) -> int:
        if sql.startswith("INSERT INTO block_runs"):
            key = (str(params[1]), str(params[2]))
            if left.get(key, 0) > 0:
                left[key] -= 1
                failed.append(key)
                raise DatabaseError(BLIP)
        return int(execute(sql, params))

    db.execute = blip
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]
    run_id = client.post("/api/runs", json={"site_id": site, "params": {}}).json()["run_id"]
    wait_finished(api, run_id)
    db.execute = execute
    blocks = {b["block"]: b for b in api.registry.get_blocks(run_id)}

    # one failed write is written again: the kept design and the network after it ran
    assert blocks["block7_chosen@investor"]["status"] in ("done", "cached")
    assert blocks["block7@investor"]["status"] in ("done", "cached")
    assert blocks["block8@investor"]["status"] in ("done", "cached")
    # two failed writes fail the step, recorded with its error, never left pending
    plots = blocks["block7_plots@planner"]
    assert plots["status"] == "failed"
    assert BLIP in str(plots["error"])
    # and no step of the run is left pending, waiting or running
    assert not [n for n, b in blocks.items() if b["status"] in ("pending", "waiting", "running")]
    # every planned failure happened: one on the kept design, two on the plot search
    assert sorted(failed) == sorted(
        [("block7_chosen@investor", "waiting")] + [("block7_plots@planner", "waiting")] * 2
    )
