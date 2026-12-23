"""MicroGridsPy chooses the sources, and the verdict's point is costed on the plant it chose."""

from __future__ import annotations

import threading
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import mgpy_run, runner
from gisele.api.app import create_app
from gisele.core import graph
from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import mgpy_bridge
from gisele.data.adapters import MEMO
from tests.api.test_mgpy_step import SITE, SMALL
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

ON = {
    "mgpy.sources": "joint",
    "mgpy.signed_salvage": True,
    "mgpy.cap_final_year": True,
    "mgpy.steps_when_built": True,
}


def test_the_verdict_is_costed_on_the_plant_micro_gridspy_chose(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    # in this process, one solve at a time: two at once would share Pyomo's state
    lock = threading.Lock()

    def one_at_a_time(pl: dict[str, Any]) -> dict[str, Any]:
        with lock:
            return mgpy_bridge.solve_payload(pl)

    monkeypatch.setenv("GISELE_MGPY_INLINE", "1")
    monkeypatch.setattr(mgpy_run, "_solve_local", one_at_a_time)
    # the synthetic site has no year of fuel: give it one of cattle dung
    dung = bs.BiomassFuel("dung", 30000.0, 417.0, "t fresh", 13.9)
    monkeypatch.setattr(
        runner, "biomass_inputs", lambda state: bs.BiomassInputs(fuels=(dung,), note="a test's")
    )
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("joint_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("joint_home"), skip=())
    client = TestClient(app)
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]
    body = {"site_id": site, "params": {"assumptions": {**SMALL, **ON}}}
    run_id = client.post("/api/runs", json=body).json()["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]

    for lens in graph.LENSES:
        out = client.get(f"/api/runs/{run_id}/blocks/block6_mgpy?lens={lens}").json()
        assert out["status"] == "computed", out.get("message")
        assert out["code_version"] == "mgpy/38"
        # ON is the defaults now, and a result prints the switches only where a run moves one
        # (`mgpy_bridge.shown`)
        assert {k for k in out["parameters"] if f"mgpy.{k}" in ON} == set()
        assert out["final_year"]["within_cap"] and out["final_year"]["cap_held"]["cap"] == 0.02
        assert out["verdict"]["status"] == "computed", out["verdict"].get("message")
        b8 = client.get(
            f"/api/runs/{run_id}/blocks/block6_mgpy@{lens}/file/verdict_block8.json"
        ).json()
        lines = {x["line"]: x for x in b8["capex_lines"]}
        rows = out["sizes_by_step"]
        if rows[0]["pv_kwp"] < rows[-1]["pv_kwp"] - 1e-3:
            # the PV each step builds is bought in its year, the generator at the start
            share = rows[0]["pv_kwp"] / rows[-1]["pv_kwp"]
            assert lines["pv_module"]["phasing"]["0"] == pytest.approx(share, abs=1e-5)
            assert set(lines["pv_module"]["phasing"]) == {"0", "10"}
        j = out["joint"]
        assert sum(c["chosen"] for c in j["candidates"]) == 1
        assert sum(c["staged"] for c in j["candidates"]) == 1
        # the costs read the plant it chose
        b6 = client.get(
            f"/api/runs/{run_id}/blocks/block6_mgpy@{lens}/file/verdict_block6.json"
        ).json()
        assert b6["sizes"]["biogas_kw"]["value"] == j["chosen"]["biomass_kw"]["dung"]
        assert j["compare"]["joint"]["npc_usd"] == out["costed"]["npc_usd"]
