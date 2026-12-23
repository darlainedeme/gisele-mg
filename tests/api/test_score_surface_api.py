"""Its site scores are the preview's, edit for edit."""

from __future__ import annotations

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("surface_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("surface_home"))
    return TestClient(app)


@pytest.fixture(scope="module")
def run_id(client: TestClient) -> str:
    r = client.post(
        "/api/sites", json={"geometry": shapely.geometry.mapping(SITE), "name": "surface"}
    )
    assert r.status_code == 200, r.text
    rid = str(r.json()["run"]["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    return rid


def _shas(client: TestClient, rid: str) -> dict[str, str]:
    return {b["block"]: b["output_sha256"] for b in client.get(f"/api/runs/{rid}").json()["blocks"]}


def test_every_scored_activity_has_a_surface_and_the_run_is_untouched(
    client: TestClient, run_id: str
) -> None:
    before = _shas(client, run_id)
    v2 = client.post(f"/api/runs/{run_id}/productive_v2", json={}).json()
    r = client.post(f"/api/runs/{run_id}/productive_surface", json={})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["tag"] == "default" and s["cell_m"] == 100.0 and "default rule (D)" in s["method"]
    # the sentence says the flat criteria score holds for the criteria only
    assert "the map follows the placement rule alone" in s["method"]
    # the cells are inside the outline: about 2.2 km square, about 480 cells of 100 m
    assert 400 <= len(s["cells"]) <= 520
    assert all(SITE.contains(shapely.Point(c)) for c in s["cells"])
    by = {c["activity_id"]: c for c in v2["candidates"]}
    assert set(s["activities"]) == set(by)
    for act, a in s["activities"].items():
        assert a["site_score"] == round(by[act]["score"], 4), act
        assert len(a["score"]) == len(s["cells"])
        assert min(a["score"]) >= 0.0 and max(a["score"]) <= 1.0
        assert a["max"] == max(a["score"])
        assert a["rule"] in (
            "roadside",
            "market_cluster",
            "landing_site",
            "field_edge",
            "centre_of_gravity",
        )
        best = [b["cell"] for b in a["best"]]
        assert best == sorted(best, key=lambda i: (-a["score"][i], i))
        assert all(a["score"][i] > 0 for i in best) and len(best) <= 5
    assert _shas(client, run_id) == before


def test_one_activity_at_a_time_and_the_criteria_edits_of_the_page(
    client: TestClient, run_id: str
) -> None:
    one = client.post(
        f"/api/runs/{run_id}/productive_surface", json={"activities": ["shop", "no_such"]}
    ).json()
    assert list(one["activities"]) == ["shop"] and one["unknown"] == ["no_such"]
    whole = client.post(f"/api/runs/{run_id}/productive_surface", json={}).json()
    assert one["activities"]["shop"] == whole["activities"]["shop"]
    # an edit the page makes to the criteria reaches the cells as it reaches the preview
    edit = {"criteria.shop.road_access.weight": 0.0}
    v2 = client.post(f"/api/runs/{run_id}/productive_v2", json={"overrides": edit}).json()
    shop = next(c for c in v2["candidates"] if c["activity_id"] == "shop")
    edited = client.post(
        f"/api/runs/{run_id}/productive_surface",
        json={"activities": ["shop"], "overrides": edit},
    ).json()["activities"]["shop"]
    assert edited["site_score"] == round(shop["score"], 4)
    assert "road_access_score" in edited["varies"]
    # with road access weighted out, shop's criteria read the same at every cell, so the
    # best cell (its placement rule's best, 1) scores the site's own score
    assert edited["max"] == pytest.approx(edited["site_score"], abs=1e-4)


def test_through_traffic_reads_the_roads_beside_each_cell(client: TestClient, run_id: str) -> None:
    """The synthetic site's one primary road runs east to west through its centre; its other
    roads are residential streets and tracks. The guest house reads through traffic, so its
    best cells sit beside the primary, not beside a street or a track."""
    s = client.post(
        f"/api/runs/{run_id}/productive_surface", json={"activities": ["guest_house"]}
    ).json()
    gh = s["activities"]["guest_house"]
    assert "road_class_score" in gh["varies"] and gh["best"]
    assert all(abs(b["lat"] - LAT0) < 0.0009 for b in gh["best"]), gh["best"]
    # a cell over 200 m from the primary has only a street or a track within 100 m, or no
    # road: it reads no through traffic, so even beside a street it scores well below the
    # best cell, where the merged rule gave it the village's best road
    far = [v for c, v in zip(s["cells"], gh["score"], strict=True) if abs(c[1] - LAT0) > 0.002]
    assert max(far) < 0.8 * gh["max"]


def test_the_cells_read_the_segments_the_site_reads(client: TestClient, run_id: str) -> None:
    """The classed segments the cells read are the ones the site's road features read: their
    best scores are the preview's road access and through traffic."""
    from gisele.api import score_surface
    from gisele.api.runner import aoi_of
    from gisele.core.geometry import project

    _, ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    aoi = aoi_of(registry.get_site(str(registry.get_run(run_id)["site_id"])))
    roads = score_surface.roads_of(ctx, aoi, project(aoi.shape(), "EPSG:4326", aoi.crs))
    feats = client.post(f"/api/runs/{run_id}/productive_v2", json={}).json()["features"]
    assert len(roads.geoms) == 6  # the primary, two streets and three tracks
    assert float(roads.through.max()) == feats["road_class_score"]["value"] == 1.0
    assert float(roads.access.max()) == feats["road_access_score"]["value"] == 1.0
    assert sorted(set(roads.through.tolist())) == [0.0, 1.0]
    assert sorted(set(roads.access.tolist())) == [0.3, 0.7, 1.0]
