"""A study needs a name: the API refuses a study with an empty name from any client, and offers a
name for a site not yet made, the largest DRE Atlas settlement it touches, else its district."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.geometry.mapping(shapely.box(LON0 - 0.004, LAT0 - 0.004, LON0, LAT0))


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    ctx = synthetic.build(tmp_path_factory.mktemp("name_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("name_home"))
    return TestClient(app)


def _kml(geom: Any) -> bytes:
    ring = " ".join(f"{x},{y}" for x, y in geom.exterior.coords)
    return (
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><Polygon><outerBoundaryIs>'
        f"<LinearRing><coordinates>{ring}</coordinates></LinearRing></outerBoundaryIs>"
        "</Polygon></Placemark></kml>"
    ).encode()


@pytest.mark.parametrize("name", [None, "", "   "])
def test_a_study_with_no_name_is_refused(client: TestClient, name: str | None) -> None:
    body: dict[str, Any] = {"geometry": SITE, "auto_run": False}
    if name is not None:
        body["name"] = name
    r = client.post("/api/sites", json=body)
    assert r.status_code == 422, r.text
    detail = r.json()["detail"]
    assert detail["name_required"] is True and "needs a name" in detail["message"]
    # nothing was made: Home lists no unnamed study
    studies = client.get("/api/studies").json()["studies"]
    assert all((s.get("name") or "").strip() for s in studies)


def test_a_named_study_a_runner_a_batch_and_an_atlas_settlement_are_made(
    client: TestClient,
) -> None:
    named = client.post("/api/sites", json={"geometry": SITE, "name": "Aldeia", "auto_run": False})
    assert named.status_code == 200, named.text
    # the runners' sites are not studies, so they may come without a name
    smoke = client.post("/api/sites", json={"geometry": SITE, "kind": "smoke", "auto_run": False})
    assert smoke.status_code == 200, smoke.text
    batch = client.post(
        "/api/sites", json={"geometry": SITE, "batch_id": "b_names_01", "auto_run": False}
    )
    assert batch.status_code == 200, batch.text
    # an atlas settlement brings its own name
    atlas = client.post("/api/sites", json={"dre_id": "kgbsufj9cb", "auto_run": False})
    assert atlas.status_code == 200, atlas.text


def test_an_upload_needs_a_name_too(client: TestClient, tmp_path: Path) -> None:
    kml = _kml(shapely.box(LON0 + 0.004, LAT0, LON0 + 0.008, LAT0 + 0.004))
    files = {"file": ("north field.kml", kml)}
    r = client.post("/api/sites/upload", files=files)
    assert r.status_code == 422 and r.json()["detail"]["name_required"] is True
    r = client.post("/api/sites/upload", files=files, data={"name": "  "})
    assert r.status_code == 422
    r = client.post("/api/sites/upload", files=files, data={"name": "North field"})
    assert r.status_code == 200, r.text
    started = [r.json().get("run")]
    # a runner's upload still takes the file's name
    r = client.post("/api/sites/upload", files=files, data={"kind": "test"})
    assert r.status_code == 200, r.text
    started.append(r.json().get("run"))
    # an upload starts its run at once: it finishes here, so its solves never land in a later test's
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    for run in started:
        if run:
            wait_finished(orch, run["run_id"])


def _bbox(w: float, s: float, e: float, n: float) -> str:
    return f"{w},{s},{e},{n}"


def test_the_suggestion_is_the_largest_atlas_settlement_the_site_touches(
    client: TestClient,
) -> None:
    # the first cluster alone
    r = client.get(
        "/api/name-suggestion", params={"bbox": _bbox(LON0 - 0.003, LAT0 - 0.003, LON0, LAT0)}
    )
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["name"] == "Aldeia Teste" and got["kind"] == "settlement"
    assert got["dre_id"] == "kgbsufj9cb" and "CC-BY-4.0" in got["source"]
    # a box over both: the one with more buildings
    both = _bbox(LON0 - 0.07, LAT0 - 0.003, LON0 + 0.003, LAT0 + 0.003)
    assert client.get("/api/name-suggestion", params={"bbox": both}).json()["name"] == (
        "Aldeia Teste"
    )
    # the hamlet 6 km west alone
    hamlet = _bbox(LON0 - 0.061, LAT0 - 0.001, LON0 - 0.059, LAT0 + 0.001)
    assert client.get("/api/name-suggestion", params={"bbox": hamlet}).json()["name"] == (
        "Location #2"
    )


def test_outside_the_atlas_the_suggestion_is_the_district(client: TestClient) -> None:
    empty = _bbox(LON0 + 0.1, LAT0 + 0.1, LON0 + 0.11, LAT0 + 0.11)
    got = client.get("/api/name-suggestion", params={"bbox": empty}).json()
    assert got["name"] == "Funhalouro" and got["kind"] == "district" and got["dre_id"] is None
    assert "ODbL-1.0" in got["source"]
    # outside every country the tool holds: no suggestion
    far = _bbox(LON0 + 20, LAT0 + 20, LON0 + 20.01, LAT0 + 20.01)
    assert client.get("/api/name-suggestion", params={"bbox": far}).json() == {
        "name": None,
        "kind": None,
        "source": None,
        "dre_id": None,
    }


@pytest.mark.parametrize(
    ("bbox", "status"),
    [("a,b,c,d", 400), ("1,2,3", 400), ("35,-24,34,-23", 422), ("30,-30,32,-28", 422)],
)
def test_a_bad_box_is_refused(client: TestClient, bbox: str, status: int) -> None:
    assert client.get("/api/name-suggestion", params={"bbox": bbox}).status_code == status
