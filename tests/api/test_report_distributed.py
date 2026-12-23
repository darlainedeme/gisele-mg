"""A copy of the report to hand out, the portfolio zip's: households only as aggregate cells,
facilities and businesses by building, no individual home on any map. The Report tab's downloads are
this copy too; its preview on screen keeps every building."""

from __future__ import annotations

import math
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import report as rp
from gisele.api import report_figs as figs
from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.api.test_report import (
    LAT0,
    LON0,
    SITE,
    homestead_buildings,
    homestead_outputs,
    outputs,
    run_data,
)
from tests.fixtures import synthetic
from tests.fixtures.pdf import needs_pdf
from tests.fixtures.runs import wait_finished


def _spy(monkeypatch: pytest.MonkeyPatch, name: str) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    real = getattr(figs, name)

    def spy(d: dict[str, Any], *a: Any) -> str:
        seen.update(d)
        return str(real(d, *a))

    monkeypatch.setattr(figs, name, spy)
    return seen


def test_homes_become_cells_at_their_mean_chance() -> None:
    dy = rp.CELL_M / 110_574.0
    # a lattice corner near the fixture's site, so the homes' cells are known
    y0 = math.floor(LAT0 / dy) * dy
    dx = rp.CELL_M / (111_320.0 * math.cos(math.radians(y0)))
    x0 = math.floor(LON0 / dx) * dx
    to_m = (rp.CELL_M / dx, rp.CELL_M / dy)

    def home(dx_m: float, dy_m: float) -> Any:
        # a 1 m footprint centred dx_m east and dy_m north of the lattice corner
        x, y = x0 + dx_m / to_m[0], y0 + dy_m / to_m[1]
        h = 0.5 / to_m[0], 0.5 / to_m[1]
        return shapely.box(x - h[0], y - h[1], x + h[0], y + h[1])

    homes = [(home(10, 10), 0.2), (home(60, 40), 0.6), (home(250, 10), 0.9)]
    cells = rp.home_cells(homes)
    # the first two share the lattice's cell, the third is two cells east
    assert len(cells) == 2
    assert [round(p, 6) for _, p in cells] == [0.4, 0.9]
    for cell, _ in cells:
        x0c, y0c, x1c, y1c = cell.bounds
        assert (x1c - x0c) * to_m[0] == pytest.approx(rp.CELL_M, rel=1e-6)
        assert (y1c - y0c) * to_m[1] == pytest.approx(rp.CELL_M, rel=1e-6)
        # no cell is any home's own footprint
        assert all(not cell.equals(g) for g, _ in homes)
    assert rp.home_cells([]) == []


def test_the_grid_origin_is_a_lattice_line_never_a_home() -> None:
    dy = rp.CELL_M / 110_574.0
    pts = [(LON0 + 0.00037, LAT0 + 0.00041), (LON0 + 0.0021, LAT0 + 0.0013)]
    grid = rp.cell_grid(pts)
    assert grid is not None
    (x0, y0, dx, dy_got), cells = grid
    assert dy_got == dy
    assert x0 not in {x for x, _ in pts} and y0 not in {y for _, y in pts}
    # whole numbers of steps from the equator and the prime meridian
    assert y0 / dy == pytest.approx(round(y0 / dy), abs=1e-6)
    assert x0 / dx == pytest.approx(round(x0 / dx), abs=1e-6)
    # every point in a cell, none west or south of the origin
    assert all(i >= 0 and j >= 0 for i, j in cells)
    assert sum(len(ks) for ks in cells.values()) == len(pts)
    # a few metres' move inside the cells changes neither the origin nor the cells
    i0, j0 = next(iter(cells))
    cx, cy = x0 + (i0 + 0.5) * dx, y0 + (j0 + 0.5) * dy
    moved = rp.cell_grid([(cx, cy), pts[1]])
    assert moved is not None and moved[0] == grid[0] and list(moved[1]) == list(cells)
    # a point on a line is its own lattice line, and floating point never sends it west
    for v, step in ((y0, dy), (x0, dx), (-y0, dy), (0.0, dx)):
        line = rp.lattice_line(v, step)
        assert line <= v and v - line < step


def test_a_distributed_map_frames_lattice_cells_never_a_footprint() -> None:
    """A distributed copy frames the buildings' lattice cells instead; the screen copy keeps the
    footprints."""
    dy = rp.CELL_M / 110_574.0
    cx, cy = LON0 + 0.00123, LAT0 + 0.00077
    home = shapely.box(cx - 5e-5, cy - 5e-5, cx + 5e-5, cy + 5e-5)
    blds = [{"id": "b1", "geom": home, "households": 1}]
    on_screen = run_data(outputs(), cache={"buildings": blds}).focus()
    assert on_screen == pytest.approx(home.bounds)
    shared = run_data(outputs(), cache={"buildings": blds}, distributed=True).focus()
    assert shared is not None
    grid = rp.cell_grid([(cx, cy)])
    assert grid is not None
    (x0, y0, dx, _), _cells = grid
    # one lattice cell, its corners on the lattice, and the home inside it
    assert shared == pytest.approx((x0, y0, x0 + dx, y0 + dy))
    assert shared[0] <= cx < shared[2] and shared[1] <= cy < shared[3]
    # the padded frame the map prints keeps the cell's midpoint, not the home's
    padded = figs.pad_bounds(shared)
    mid = ((padded[0] + padded[2]) / 2, (padded[1] + padded[3]) / 2)
    assert mid == pytest.approx((x0 + dx / 2, y0 + dy / 2))
    assert mid != pytest.approx((cx, cy), abs=1e-6)


def test_the_demand_map_draws_households_in_cells_and_facilities_by_building(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blds = homestead_buildings()
    whole = _spy(monkeypatch, "buildings_map")
    rp.community(rp.Doc(), run_data(homestead_outputs(), cache={"buildings": blds}))
    full = dict(whole)
    seen = _spy(monkeypatch, "buildings_map")
    section = rp.community(
        rp.Doc(), run_data(homestead_outputs(), cache={"buildings": blds}, distributed=True)
    )
    # the households: cells, never a building's footprint
    footprints = [b["geom"] for b in blds]
    assert seen["households"] and len(seen["households"]) <= len(full["households"])
    for cell, _ in seen["households"]:
        assert not any(cell.equals(g) for g in footprints)
    # the school, its other building and the shop by building; nothing else drawn
    drawn = {k for k, v in seen["groups"].items() if v}
    assert drawn == {figs.INSTITUTION, figs.INSTITUTION_PART, figs.PRODUCTIVE}
    # the legend's counts are the whole twin's, as in the Report tab
    assert seen["notes"] == full["notes"]
    assert "100 m cells" in "".join(section.body)


def test_the_other_maps_draw_no_building(monkeypatch: pytest.MonkeyPatch) -> None:
    blds = homestead_buildings()
    d = run_data(homestead_outputs(), cache={"buildings": blds}, distributed=True)
    assert d.footprints() == []
    assert len(run_data({}, cache={"buildings": blds}).footprints()) == len(blds)

    site = _spy(monkeypatch, "site_map")
    rp.executive(rp.Doc(), d)
    assert site["buildings"] == []

    def point(i: int) -> dict[str, Any]:
        return {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [LON0, LAT0]},
            "properties": {"id": f"b{i}"},
        }

    layers = {
        ("block7@planner", "drops"): [point(1), point(9)],
        ("block7@planner", "backbone"): [
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[LON0, LAT0], [LON0 + 1e-3, LAT0]],
                },
                "properties": {"conductor": "ABC 4x16", "feeder": 0},
            }
        ],
    }
    outs = {
        **homestead_outputs(),
        "block7@planner": {"status": "computed", "lengths": {"cable_total_m": {"value": 111.0}}},
    }
    net = _spy(monkeypatch, "network_map")
    section = rp.network(
        rp.Doc(),
        run_data(
            outs,
            layer=lambda step, name: (
                {"type": "FeatureCollection", "features": layers[(step, name)]}
                if (step, name) in layers
                else None
            ),
            cache={"buildings": blds},
            distributed=True,
        ),
    )
    assert net["buildings"] == {} and net["drops"] == [] and net["no_buildings"] is True
    assert net["lines_by_type"], "the network itself is drawn"
    assert "the buildings it connects" not in "".join(section.body)


def test_the_field_plan_map_leaves_out_points_that_can_be_homes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = {
        "points": [
            {"lon": LON0, "lat": LAT0, "kind": k}
            for k in ("plot", "route", "unreachable", "business", "building", "existing_line")
        ],
        "samples": [],
        "budget": {},
    }
    kinds: list[str] = []
    real = figs.points_map

    def spy(d: dict[str, Any], k: Any) -> str:
        kinds.extend(p[2] for p in d["points"])
        assert d["buildings"] == []
        return str(real(d, k))

    monkeypatch.setattr(figs, "points_map", spy)
    rp.field_plan(rp.Doc(), run_data({}, fieldplan=plan, distributed=True))
    assert sorted(kinds) == ["business", "existing_line", "plot", "route"]


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("dist_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("dist_home"))
    return TestClient(app)


@needs_pdf
def test_the_zip_takes_the_distributed_copy_and_the_report_tab_does_not(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # the release view (the release switch, `gisele.api.release`): the protections
    monkeypatch.setenv("GISELE_VIEW", "release")
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    html, pdf = client.app.state.zip_fetch(run_id, "planner")  # type: ignore[attr-defined]
    page = html.decode()
    assert pdf[:4] == b"%PDF"
    assert "The households in 100 m cells" in page
    # the copy names its households by 100 m cell (v8 M01)
    assert "The study polygon, its households by 100 m cell and the designed network." in page
    tab = client.get(f"/api/runs/{run_id}/report.html").text
    # the printed page keeps every building; the screen's maps over it show the households in cells
    # whatever the copy
    printed = rp.MAP_ATTR.sub("", tab)
    assert "Buildings by what they are" in printed and "100 m cells" not in printed
    assert " data-map='" in tab and " data-map='" not in page
    assert "The study polygon, its buildings and the designed network." in tab


@needs_pdf
def test_the_report_tabs_downloads_are_the_copy_to_hand_out_and_its_preview_is_not(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The release view (the release switch)."""
    monkeypatch.setenv("GISELE_VIEW", "release")
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    preview = client.get(f"/api/runs/{run_id}/report.html").text
    printed_preview = rp.MAP_ATTR.sub("", preview)  # its screen maps aside
    assert "Buildings by what they are" in printed_preview
    assert "100 m cells" not in printed_preview
    download = client.get(f"/api/runs/{run_id}/report.html", params={"download": "true"})
    assert download.headers["content-disposition"].startswith("attachment")
    assert "The households in 100 m cells" in download.text
    assert (
        "The study polygon, its households by 100 m cell and the designed network." in download.text
    )
    printed: list[str] = []
    real = rp.render_pdf

    def spy(page: str) -> Any:
        printed.append(page)
        return real(page)

    monkeypatch.setattr(rp, "render_pdf", spy)
    pdf = client.get(f"/api/runs/{run_id}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert printed and "The households in 100 m cells" in printed[0]
    assert "The study polygon, its buildings and the designed network." not in printed[0]


@needs_pdf
def test_until_the_release_the_downloads_are_the_preview_s_page(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The granular view, the default until the release: the report's download, its PDF and the
    zip's page are the preview's page, every building drawn, no household folded into cells."""
    monkeypatch.delenv("GISELE_VIEW", raising=False)
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    download = client.get(f"/api/runs/{run_id}/report.html", params={"download": "true"})
    assert download.headers["content-disposition"].startswith("attachment")
    page = rp.MAP_ATTR.sub("", download.text)
    assert "Buildings by what they are" in page
    assert "The households in 100 m cells" not in page
    assert "The study polygon, its buildings and the designed network." in page
    printed: list[str] = []
    real = rp.render_pdf

    def spy(page: str) -> Any:
        printed.append(page)
        return real(page)

    monkeypatch.setattr(rp, "render_pdf", spy)
    pdf = client.get(f"/api/runs/{run_id}/report.pdf")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    assert printed and "The households in 100 m cells" not in printed[0]
    assert "The study polygon, its buildings and the designed network." in printed[0]
    html, _ = client.app.state.zip_fetch(run_id, "planner")  # type: ignore[attr-defined]
    assert "The households in 100 m cells" not in html.decode()
    assert "Buildings by what they are" in html.decode()
