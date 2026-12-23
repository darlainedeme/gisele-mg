"""What a saved site is: a study, or one of the tool's own internal runs (smoke, probe, test). Home
lists studies, one switch adds the rest, a batch's sites stay off Home either way, and nothing is
hidden by deleting it or by its name: the app's entry modes save studies and each runner says its
own kind."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.registry import SITE_KINDS, Registry
from gisele.data.adapters import MEMO
from tests.core.test_block0 import _kml
from tests.fixtures import synthetic

REPO = Path(__file__).resolve().parents[2]
SQUARE = {"type": "Polygon", "coordinates": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}
LON0, LAT0 = synthetic.LON0, synthetic.LAT0


def _site(reg: Registry, site_id: str, kind: str = "study", batch_id: str | None = None) -> None:
    reg.upsert_site(
        site_id, f"h_{site_id}", site_id, "draw", "MOZ", None, 0.0, 1.0, SQUARE, {}, batch_id, kind
    )


def _run(reg: Registry, run_id: str, site_id: str, batch_id: str | None = None) -> None:
    reg.create_run(run_id, site_id, f"k_{run_id}", "test", "c", "g", 1, {}, "f", batch_id=batch_id)


def test_home_lists_studies_and_the_switch_adds_the_internal_runs(tmp_path: Path) -> None:
    reg = Registry.local(tmp_path / "r.db")
    for kind in SITE_KINDS:
        _site(reg, f"s_{kind}", kind)
        _run(reg, f"r_{kind}", f"s_{kind}")
    # a batch's site is a study, and stays off Home with the switch on or off
    _site(reg, "s_batch", "study", "b_one_111111")
    _run(reg, "r_batch", "s_batch", "b_one_111111")

    studies = reg.list_studies()
    assert [s["site_id"] for s in studies] == ["s_study"]
    assert studies[0]["kind"] == "study"
    every = {s["site_id"]: s["kind"] for s in reg.list_studies(internal=True)}
    assert every == {"s_study": "study", "s_smoke": "smoke", "s_probe": "probe", "s_test": "test"}

    assert [r["run_id"] for r in reg.list_runs()] == ["r_study"]
    assert {r["run_id"]: r["kind"] for r in reg.list_runs(internal=True)} == {
        "r_study": "study",
        "r_smoke": "smoke",
        "r_probe": "probe",
        "r_test": "test",
    }


def test_the_same_outline_saved_from_the_app_is_a_study(tmp_path: Path) -> None:
    """A study is never hidden because an internal run drew the same outline first, and a
    runner saving a study's outline again leaves it a study."""
    reg = Registry.local(tmp_path / "r.db")
    _site(reg, "s_a", "smoke")
    _site(reg, "s_a", "study")
    _site(reg, "s_b", "study")
    _site(reg, "s_b", "probe")
    _site(reg, "s_c", "probe")
    _site(reg, "s_c", "smoke")
    kinds = {s["site_id"]: s["kind"] for s in reg.list_studies(internal=True)}
    assert kinds == {"s_a": "study", "s_b": "study", "s_c": "probe"}


def test_a_kind_outside_the_four_is_refused(tmp_path: Path) -> None:
    reg = Registry.local(tmp_path / "r.db")
    with pytest.raises(ValueError, match="study, smoke, probe, test"):
        _site(reg, "s_x", "demo")


def test_a_registry_from_before_the_kinds_gets_the_column_as_studies(tmp_path: Path) -> None:
    reg = Registry.local(tmp_path / "r.db")
    reg.db.execute("ALTER TABLE sites DROP COLUMN kind")
    reg.db.execute(
        "INSERT INTO sites (site_id, aoi_hash, name, entry_mode, buffer_m, area_km2, geom, "
        "site_card, created_at) VALUES ('s_old', 'h', 'old', 'draw', 0, 1, '{}', '{}', 't')"
    )
    again = Registry.local(tmp_path / "r.db")
    assert [(s["site_id"], s["kind"]) for s in again.list_studies()] == [("s_old", "study")]


# ---------------------------------------------------------------------------- the API


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("kind_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("kind_home"))
    return TestClient(app)


def _post(client: TestClient, dx: float, **kw: Any) -> str:
    geom = shapely.box(LON0 - 0.01 + dx, LAT0 - 0.01, LON0 + dx, LAT0)
    body = {"geometry": shapely.geometry.mapping(geom), "auto_run": False, **kw}
    r = client.post("/api/sites", json=body)
    assert r.status_code == 200, r.text
    return str(r.json()["site"]["site_id"])


def test_the_app_saves_studies_and_a_runner_says_its_kind(client: TestClient) -> None:
    mine = _post(client, 0.0, name="mine")
    smoke = _post(client, 0.002, kind="smoke", name="smoke run")
    up = client.post(
        "/api/sites/upload",
        files={
            "file": ("site.kml", _kml(shapely.box(LON0 + 0.004, LAT0, LON0 + 0.01, LAT0 + 0.006)))
        },
        data={"kind": "test"},
    )
    assert up.status_code == 200, up.text
    test = up.json()["site"]["site_id"]

    home = {s["site_id"] for s in client.get("/api/studies").json()["studies"]}
    assert mine in home and smoke not in home and test not in home
    listed = client.get("/api/studies?internal=1").json()["studies"]
    every = {s["site_id"]: s["kind"] for s in listed}
    assert every[mine] == "study" and every[smoke] == "smoke" and every[test] == "test"

    r = client.post("/api/sites", json={"geometry": SQUARE, "auto_run": False, "kind": "demo"})
    assert r.status_code == 422


# ------------------------------------------------------------------------ the runners


# ---------------------------------------------------------------------- the migration
