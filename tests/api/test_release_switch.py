"""The release switch: the server serves the granular view until the release and the protections
from it, set by `GISELE_VIEW` where the server is deployed. The routes' own tests run each view on a
real run (`test_downloads.py`, `test_fieldplan.py`, `test_report_distributed.py`); these check the
setting itself, the plan's two forms and the zip's key."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from gisele.api import portfolio_zip as pz
from gisele.api import release
from gisele.api.app import create_app
from gisele.core.block11 import plan as fp
from tests.api.test_portfolio_zip import TABLE
from tests.core.test_block11 import inputs
from tests.core.test_block11_cells import _village


@pytest.mark.parametrize(
    ("env", "want"),
    [
        ({}, "granular"),
        ({"GISELE_VIEW": ""}, "granular"),
        ({"GISELE_VIEW": "  "}, "granular"),
        ({"GISELE_VIEW": "granular"}, "granular"),
        ({"GISELE_VIEW": "Granular"}, "granular"),
        ({"GISELE_VIEW": "release"}, "release"),
        ({"GISELE_VIEW": " RELEASE "}, "release"),
        # a typo protects rather than exposes
        ({"GISELE_VIEW": "granualr"}, "release"),
        ({"GISELE_VIEW": "public"}, "release"),
    ],
)
def test_the_view_is_granular_by_default_and_anything_unknown_protects(
    env: dict[str, str], want: str
) -> None:
    assert release.mode(env) == want
    assert release.protected(env) is (want == "release")


def test_the_default_until_the_release_is_granular() -> None:
    assert release.DEFAULT == release.GRANULAR == "granular"


@pytest.mark.parametrize("view", ["granular", "release"])
def test_health_and_config_say_which_view_the_server_serves(
    view: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GISELE_VIEW", view)
    c = TestClient(create_app(profile="test"))
    assert c.get("/api/health").json()["view"] == view
    assert c.get("/api/config").json()["view"] == view


def test_config_says_granular_when_nothing_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GISELE_VIEW", raising=False)
    c = TestClient(create_app(profile="test"))
    assert c.get("/api/config").json()["view"] == "granular"


def test_a_zip_built_in_one_view_is_never_served_in_the_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GISELE_VIEW", "granular")
    granular = pz.key(TABLE, "planner", 20, None)
    monkeypatch.setenv("GISELE_VIEW", "release")
    released = pz.key(TABLE, "planner", 20, None)
    assert granular != released
    monkeypatch.delenv("GISELE_VIEW")
    assert pz.key(TABLE, "planner", 20, None) == granular


def _plan(home_points: bool) -> fp.FieldPlan:
    village = _village()
    business_at_home = {
        "id": "h12",
        "type": "Tailor",
        "type_id": "tailor",
        "lon": village[12]["lon"] + 1e-5,  # 1 m from the home's centre
        "lat": village[12]["lat"],
    }
    return fp.build_plan(
        inputs(buildings=village, businesses=[business_at_home]), home_points=home_points
    )


def test_the_granular_plan_gives_its_sampled_homes_as_points() -> None:
    cells, points = _plan(False), _plan(True)
    assert not cells.home_points and points.home_points
    # the release view: no home is a point, the sampled homes are in cells
    assert any(p.kind == "cell" for p in cells.points)
    homes = {b["id"] for b in _village() if b["class"] == "residential"}
    assert not [p for p in cells.points if p.id.removeprefix("building-") in homes]
    # the granular view: no cell to visit, every sampled home a point of its own
    assert not any(p.kind == "cell" for p in points.points)
    sampled = [p for p in points.points if p.id.removeprefix("building-") in homes]
    assert len(sampled) == points.home_sample == cells.home_sample > 0
    # the business at a home keeps its point and its id
    biz_cells = cells.businesses[0]
    biz_points = points.businesses[0]
    assert "cell" in biz_cells and "lon" not in biz_cells
    assert biz_points["id"] == "h12" and "lon" in biz_points and "cell" not in biz_points
    # the same plan otherwise: its items, samples, schedule and budget
    for name in ("items", "samples", "sample_total", "schedule", "budget", "home_cells"):
        assert getattr(cells, name) == getattr(points, name), name


def test_without_the_switch_the_plan_is_the_release_view() -> None:
    assert fp.build_plan(inputs()).home_points is False
