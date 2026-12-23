"""The ranks through the API on the synthetic site: no reference
built reads "unavailable" and computes nothing; once built, an Atlas-entry site is placed as
its own settlement with its own row's figures; a site that holds no settlement says so."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import dre, rwi_credit
from gisele.api.app import create_app
from gisele.data import ranks as dr
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    dre._INDEX.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("ranks_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("ranks_home"))
    )
    orch, data_ctx, _ = client.app.state.services()  # type: ignore[attr-defined]
    r = client.post("/api/sites", json={"dre_id": "kgbsufj9cb"})
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(orch, run_id)
    return {"client": client, "orch": orch, "ctx": data_ctx, "run_id": run_id}


def test_no_reference_built_reads_unavailable(env: dict[str, Any]) -> None:
    body = env["client"].get(f"/api/runs/{env['run_id']}/ranks").json()
    assert body["status"] == "unavailable" and "MOZ" in body["note"]


def test_the_site_is_placed_as_its_own_settlement(env: dict[str, Any]) -> None:
    orch, ctx, c = env["orch"], env["ctx"], env["client"]
    table, version = dr.build(ctx, orch.runs, "MOZ")
    assert table.num_rows == 2 and version.startswith("ranks/1;dre-atlas-settlements=")
    dr.write(orch.runs, "MOZ", table, version)
    body = c.get(f"/api/runs/{env['run_id']}/ranks").json()
    assert body["status"] == "computed" and body["reference_version"] == version
    held = body["settlement"]
    assert held["dre_id"] == "kgbsufj9cb" and held["inside_share"] == 1.0
    pop = body["indicators"]["population"]
    # like for like: the site's figure is its settlement's own row of the reference table
    row = table.column("geohash").to_pylist().index("kgbsufj9cb")
    assert pop["value"] == table.column("population").to_pylist()[row]
    country = next(lv for lv in pop["levels"] if lv["level"] == "country")
    # two settlements: below 20, so a rank, never a percentile
    assert country["n"] == 2 and country["shows"] == "rank" and country["percentile"] is None
    others = np.asarray(table.column("population").to_pylist(), dtype=float)
    assert country["rank"] == 1 + int((others > pop["value"]).sum())
    assert country["set"] == "DRE Atlas settlements in the country"
    assert pop["source"].startswith("DRE Atlas settlements, ")
    assert pop["figure_of"].endswith("as the DRE Atlas counts it")
    assert "CC BY-NC 4.0" in body["indicators"]["rwi"]["source"]
    # in the index's credit, the words, whatever the stored table says
    assert rwi_credit.CREDIT in body["indicators"]["rwi"]["source"]
    assert "CIESIN" not in body["indicators"]["rwi"]["source"]
    lit = body["indicators"]["lit_share"]
    assert lit["source"] == "HREA over each settlement's outline"
    assert lit["figure_of"].endswith("as the night-light reading measures it")
    assert sum(b["count"] for b in country["bins"]) == 2


def test_a_site_that_holds_no_settlement_has_no_rank(env: dict[str, Any]) -> None:
    far = shapely.box(LON0 + 0.03, LAT0 - 0.005, LON0 + 0.04, LAT0 + 0.005)
    assert dr.held_settlement(env["ctx"], "MOZ", far) is None


def test_an_unknown_run_is_404(env: dict[str, Any]) -> None:
    assert env["client"].get("/api/runs/r_nope/ranks").status_code == 404
