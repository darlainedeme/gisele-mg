"""The sizes are the screen-only run's; off, the default, no replay and no parameter appear (the off
goldens prove the default's bytes)."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.api.test_critical_screen import SITE
from tests.fixtures import synthetic
from tests.fixtures.golden import LENSES
from tests.fixtures.golden import block as _block
from tests.fixtures.golden import run as _run

SCREEN = {"block3.critical_screen": True}


@pytest.fixture(scope="module")
def client() -> TestClient:
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="priority_"))
    ctx = synthetic.build(tmp / "data", official=True)
    return TestClient(create_app(profile="test", ctx=ctx, home=tmp / "home"))


@pytest.fixture(scope="module")
def runs(client: TestClient) -> tuple[str, str]:
    r = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    )
    assert r.status_code == 200, r.text
    site = str(r.json()["site"]["site_id"])
    screen = _run(client, site, {"assumptions": SCREEN})
    replay = _run(client, site, {"assumptions": {**SCREEN, "block6.critical_priority": True}})
    return screen, replay


def test_each_lens_replays_its_design_year_critical_first(
    client: TestClient, runs: tuple[str, str]
) -> None:
    screen, replay = runs
    for lens in LENSES:
        a = _block(client, screen, f"block6@{lens}")
        b = _block(client, replay, f"block6@{lens}")
        assert "priority" not in a["critical"]
        assert "critical_priority" not in a["parameters"]
        rec = b["critical"]["priority"]
        assert rec["status"] == "computed", (lens, rec)
        assert rec["priority_violations"]["value"] == 0
        assert rec["critical_unserved_kwh"]["value"] <= rec["total_unserved_kwh"]["value"] + 1e-6
        # the replay moves no size: the same plant as the screen-only run
        assert a["sizes"] == b["sizes"], lens
        assert b["parameters"]["critical_priority"]["value"] is True
