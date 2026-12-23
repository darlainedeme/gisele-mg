"""Productive use v2's preview endpoint on the synthetic site (offline): it answers from
the run's stored blocks 2 and 4, writes nothing into the run, and none of its datasets
enters a run's key, so with the switch off a run is the run the tool makes without it."""

from __future__ import annotations

import json

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core.types import Mode
from gisele.data.adapters import MEMO, PRODUCTIVE_V2_DATASETS
from gisele.data.catalogue import CatalogueEntry
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("v2_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("v2_home"))
    return TestClient(app)


@pytest.fixture(scope="module")
def run_id(client: TestClient) -> str:
    r = client.post("/api/sites", json={"geometry": shapely.geometry.mapping(SITE), "name": "v2"})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run"]["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    return rid


def _shas(client: TestClient, rid: str) -> dict[str, str]:
    return {b["block"]: b["output_sha256"] for b in client.get(f"/api/runs/{rid}").json()["blocks"]}


def test_the_preview_answers_and_leaves_the_run_alone(client: TestClient, run_id: str) -> None:
    before = _shas(client, run_id)
    r = client.post(f"/api/runs/{run_id}/productive_v2", json={"pins": [], "overrides": {}})
    assert r.status_code == 200, r.text
    v2 = r.json()
    assert v2["label"] == "potential"
    assert "did hardly translate into higher firm profits" in v2["produse"]
    assert len(v2["candidates"]) >= 25
    assert {a["archetype_id"] for a in v2["archetypes"]} == {
        "fishing",
        "agro_hub",
        "trading_centre",
        "dairy",
        "irrigation",
        "peri_urban",
        "mining",
    }
    # the synthetic catalogue holds none of v2's datasets: the crop model is the tagged
    # backup and the page says so
    assert any("backup crop model" in f for f in v2["fallbacks"])
    assert _shas(client, run_id) == before
    again = client.post(
        f"/api/runs/{run_id}/productive_v2", json={"pins": [], "overrides": {}}
    ).json()
    assert again["cache_key"] == v2["cache_key"]
    assert again["candidates"] == v2["candidates"]


def test_a_pin_on_the_preview_gets_its_business_case(client: TestClient, run_id: str) -> None:
    pin = {"kind": "hammer_mill", "source": "test", "lon": LON0, "lat": LAT0}
    v2 = client.post(
        f"/api/runs/{run_id}/productive_v2", json={"pins": [pin], "overrides": {}}
    ).json()
    assert any(
        e["status"] == "pinned" and e["activity_id"] == "hammer_mill" for e in v2["existing"]
    )
    assert any(c["activity_id"] == "hammer_mill" for c in v2["business_cases"])


def test_the_preview_counts_found_businesses_and_candidates_separately(
    client: TestClient, run_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    stored = orch.read(run_id, "block4", "output.json")
    b4 = json.loads(stored)
    found = [u for u in b4["loads"] if u["status"] in ("existing", "existing_untyped")]
    candidates = [u for u in b4["loads"] if u["status"] == "candidate_v2"]
    assert len(found) > 0
    assert len(candidates) > 0
    before = _shas(client, run_id)

    response = client.post(f"/api/runs/{run_id}/productive_v2", json={})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert len(preview["existing"]) == len(found)
    assert {u["id"] for u in preview["existing"]} == {u["id"] for u in found}
    assert all(u["status"] == "existing" for u in preview["existing"])
    assert len(preview["candidates"]) == 32  # the scored catalogue, separate from found units
    assert not {u["id"] for u in candidates} & {u["id"] for u in preview["existing"]}

    # Removing the run's modelled candidates must leave the preview's candidate count,
    # scores and market-room features exactly the same.
    read = orch.read
    b4["loads"] = found

    def without_candidates(rid: str, block: str, name: str) -> bytes:
        if (rid, block, name) == (run_id, "block4", "output.json"):
            return json.dumps(b4).encode()
        return read(rid, block, name)

    with monkeypatch.context() as patch:
        patch.setattr(orch, "read", without_candidates)
        clean = client.post(f"/api/runs/{run_id}/productive_v2", json={}).json()
    assert len(preview["candidates"]) == len(clean["candidates"])
    assert preview["candidates"] == clean["candidates"]
    assert preview["features"] == clean["features"]
    assert orch.read(run_id, "block4", "output.json") == stored
    assert _shas(client, run_id) == before


def test_an_unknown_run_is_404(client: TestClient) -> None:
    assert client.post("/api/runs/r_nope/productive_v2", json={}).status_code == 404


def test_v2_datasets_never_enter_a_run_key(client: TestClient, run_id: str) -> None:
    orch, ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    from gisele.api.runner import aoi_of

    run = registry.get_run(run_id)
    aoi = aoi_of(registry.get_site(str(run["site_id"])))
    before = orch.catalogue_digest(aoi)
    for ds in sorted(PRODUCTIVE_V2_DATASETS):
        ctx.catalogue.add(
            CatalogueEntry(
                dataset_id=ds,
                version="test",
                iso3=aoi.iso3,
                mode=Mode.MIRROR,
                uri=f"test://{ds}",
                format="parquet",
                licence="CC-BY-4.0",
                attribution="test",
            )
        )
    assert orch.catalogue_digest(aoi) == before
