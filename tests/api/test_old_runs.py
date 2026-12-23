"""A run saved before block 5's pick step opens on its original plot: it has no pick output, so
pages 5 and 8 and the reports fall back to block 5's chosen plot, and opening it re-picks nothing.
It was also saved before the lens branches: its steps have their plain names and its parameters the
one lens it ran with, which the page shows alone."""

from __future__ import annotations

import json
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core import graph
from gisele.data import layout
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)
# what a run saved before this PR does not have: the pick step, the high bundle and the
# plot search
NEW_STEPS = ("block5_pick", "block3_high", "block7_plots")
OLD_LENS, KEPT = "public", "planner"


def _rewrite(orch: Any, run_id: str, block: str, edit: Any) -> None:
    key = layout.run_file(run_id, block, "output.json")
    out = json.loads(orch.runs.get_bytes(key))
    edit(out)
    orch.runs.put_bytes(key, json.dumps(out).encode(), "application/json")


@pytest.fixture(scope="module")
def saved(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """A run as a deployment before the split saved it: computed now, then stripped of
    the pick step and the high bundle, block 5's plots without their own land checks,
    block 7 without its power-house record and the run keyed as that deployment keyed
    it, as those older runs are."""
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("old_runs_data"))
    home = tmp_path_factory.mktemp("old_runs_home")
    app = create_app(profile="test", ctx=ctx, home=home)
    client = TestClient(app)
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "old", "auto_run": False},
    )
    assert r.status_code == 200, r.text
    site_id = r.json()["site"]["site_id"]
    # the loop is not what these tests look at
    params = {"mode": "fixed_offer", "assumptions": {"block9.operating_model": "public"}}
    run_id = client.post("/api/runs", json={"site_id": site_id, "params": params}).json()["run_id"]
    orch = app.state.services()[0]
    # the run is stripped only once it has finished
    assert wait_finished(orch, run_id)["status"] == "done"
    folder = layout.run_folder(run_id)
    for block in NEW_STEPS:
        for name in (block, *(graph.branch_name(block, lens) for lens in graph.LENSES)):
            orch.registry.db.execute(
                "DELETE FROM block_runs WHERE run_id = %s AND block = %s", (run_id, name)
            )
            orch.runs.delete_many(orch.runs.list(f"{folder}/{name}/"))
    # one lens, under the steps' plain names, and the lens in the run's parameters
    for b in orch.registry.get_blocks(run_id):
        step, lens = graph.split_branch(str(b["block"]))
        if lens is None:
            continue
        keys = orch.runs.list(f"{folder}/{b['block']}/")
        if lens == KEPT:
            for key in keys:
                plain = key.replace(f"/{b['block']}/", f"/{step}/", 1)
                orch.runs.put_bytes(plain, orch.runs.get_bytes(key))
            orch.registry.db.execute(
                "UPDATE block_runs SET block = %s WHERE run_id = %s AND block = %s",
                (step, run_id, b["block"]),
            )
        else:
            orch.registry.db.execute(
                "DELETE FROM block_runs WHERE run_id = %s AND block = %s", (run_id, b["block"])
            )
        orch.runs.delete_many(keys)
    run_params = {**orch.registry.get_run(run_id)["params"], "lens": OLD_LENS}
    orch.registry.db.execute(
        "UPDATE runs SET params = %s WHERE run_id = %s", (json.dumps(run_params), run_id)
    )

    def old_block5(out: dict[str, Any]) -> None:
        for plot in [*out["candidates"], out["chosen"]]:
            plot.pop("land_status", None)
        out["code_version"] = "block5/1"

    # an older deployment keyed its runs on its own block versions
    orch.registry.db.execute(
        "UPDATE runs SET run_key = %s WHERE run_id = %s", ("saved before the split", run_id)
    )

    _rewrite(orch, run_id, "block5", old_block5)

    def old_block7(out: dict[str, Any]) -> None:
        out.pop("power_house", None)
        (out.get("choice") or {}).pop("plot_search", None)

    _rewrite(orch, run_id, "block7", old_block7)
    return {"ctx": ctx, "home": home, "site_id": site_id, "run_id": run_id}


def test_a_run_saved_before_the_pick_step_opens_on_its_original_plot(
    saved: dict[str, Any],
) -> None:
    # a new deployment opens it: a fresh app on the same storage and registry
    client = TestClient(create_app(profile="test", ctx=saved["ctx"], home=saved["home"]))
    run_id = saved["run_id"]
    status = client.get(f"/api/runs/{run_id}").json()
    assert status["run"]["status"] == "done" and status["run"]["moved_to"] is None
    # saved before the lens branches: the one lens it ran with, which the page shows alone
    assert status["branched"] is False and status["lenses"] == [KEPT]
    blocks = {b["block"]: b for b in status["blocks"]}
    assert not set(NEW_STEPS) & set(blocks)
    assert not any(graph.BRANCH_SEP in b for b in blocks)
    assert all(b["status"] in ("done", "cached") for b in blocks.values())
    # no pick output: the pages read block 5's chosen plot instead
    assert client.get(f"/api/runs/{run_id}/blocks/block5_pick").status_code == 404
    b5 = client.get(f"/api/runs/{run_id}/blocks/block5").json()
    assert b5["chosen"]["rank"] == 1 and "land_status" not in b5["chosen"]
    points = client.get(f"/api/runs/{run_id}/layers/block5/points").json()
    root = next(f for f in points["features"] if f["properties"]["kind"] == "root")
    assert root["geometry"]["coordinates"] == pytest.approx([b5["root"]["lon"], b5["root"]["lat"]])
    b7 = client.get(f"/api/runs/{run_id}/blocks/block7").json()
    assert "power_house" not in b7 and "plot_search" not in b7["choice"]
    # no plot search: no banner, and page 8 says the run was saved before it
    assert client.get(f"/api/runs/{run_id}/blocks/block7_plots").status_code == 404
    assert client.post(f"/api/runs/{run_id}/move").status_code == 409
    # opening it starts nothing and changes nothing
    again = client.get(f"/api/runs/{run_id}").json()
    assert {b["block"]: b["output_sha256"] for b in again["blocks"]} == {
        b: x["output_sha256"] for b, x in blocks.items()
    }
    assert [r["run_id"] for r in client.get("/api/runs").json()["runs"]] == [run_id]


def test_a_new_run_from_a_saved_one_gets_the_pick_on_the_same_plot(
    saved: dict[str, Any],
) -> None:
    """The web app's rerun of an older run sends its params: a new run with the pick
    step, never the saved run re-used, and the power house on the same plot."""
    client = TestClient(create_app(profile="test", ctx=saved["ctx"], home=saved["home"]))
    old = client.get(f"/api/runs/{saved['run_id']}").json()
    body = {"site_id": saved["site_id"], "params": old["run"]["params"]}
    new = client.post("/api/runs", json=body).json()
    assert new["run_id"] != saved["run_id"]
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    wait_finished(orch, new["run_id"])
    pick = client.get(f"/api/runs/{new['run_id']}/blocks/block5_pick").json()
    b5 = client.get(f"/api/runs/{saved['run_id']}/blocks/block5").json()
    assert pick["how"] == "plot_finder" and pick["chosen"]["rank"] == 1
    assert (pick["root"]["lon"], pick["root"]["lat"]) == (b5["root"]["lon"], b5["root"]["lat"])
