"""A study of several outlines keeps every part through the pipeline.

The page sent one id. This is the engine's side: a site made of three parts keeps all three in its
stored outline and its card's area (block 0), in its buildings (block 2) and in its network (block
7). On the investor's view, where the connection cost cap is on, a part may be left out as too
costly to reach. It is then listed building by building with that reason, never dropped without a
word. Read only: no step, key or stored output changes."""

from __future__ import annotations

import json
from typing import Any

import pytest
import shapely
import shapely.geometry as sg
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
H = 0.0028  # each part's half side, degrees (about 300 m)
# one square on each of the synthetic village's three clusters, 500 to 800 m apart, all
# within block 7's reach of each other
CENTRES = [(LON0, LAT0), (LON0 + 0.012, LAT0 + 0.006), (LON0 - 0.01, LAT0 - 0.008)]
PARTS = [shapely.box(x - H, y - H, x + H, y + H) for x, y in CENTRES]
SITE = shapely.MultiPolygon(PARTS)


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("parts_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("parts_home"))
    )
    r = client.post("/api/sites", json={"geometry": sg.mapping(SITE), "name": "Three parts"})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run"]["run_id"])
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    row = wait_finished(orch, rid)
    assert row.get("status") == "done", row
    return {"client": client, "orch": orch, "rid": rid, "site": r.json()}


def _layer(run: dict[str, Any], step: str, name: str) -> list[Any]:
    fc = json.loads(run["orch"].read(run["rid"], step, "layers", f"{name}.json"))
    return [sg.shape(f["geometry"]) for f in fc.get("features") or []]


def _per_part(geoms: list[Any]) -> list[int]:
    return [sum(1 for g in geoms if g.intersects(p)) for p in PARTS]


def test_the_site_keeps_every_part_and_its_whole_area(run: dict[str, Any]) -> None:
    """Block 0: the stored outline holds the three parts, and the card's area is theirs
    together, not the largest's."""
    from pyproj import Geod

    sid = run["orch"].registry.get_run(run["rid"])["site_id"]
    site = run["client"].get(f"/api/sites/{sid}").json()
    geom = site["geometry"]
    shape = sg.shape(json.loads(geom) if isinstance(geom, str) else geom)
    assert len(getattr(shape, "geoms", [shape])) == 3
    # the parts as drawn, to the store's coordinate precision
    assert shape.symmetric_difference(SITE).area < 1e-4 * SITE.area
    geod = Geod(ellps="WGS84")
    each = [abs(geod.geometry_area_perimeter(p)[0]) / 1e6 for p in PARTS]
    card = site["site"]["area_km2"]["value"]
    # the card's area is the three parts' together, not the largest's
    assert card == pytest.approx(sum(each), rel=1e-3)
    assert card > 2.5 * max(each)


def test_the_buildings_come_from_every_part_and_none_from_outside(run: dict[str, Any]) -> None:
    """Block 2: each part's buildings are read, and none from between the parts."""
    buildings = _layer(run, "block2", "buildings")
    centres = [g.centroid for g in buildings]
    per = [sum(1 for c in centres if p.contains(c)) for p in PARTS]
    assert all(n > 0 for n in per), per
    assert sum(per) == len(centres)


def test_the_network_reaches_every_part_on_the_planners_view(run: dict[str, Any]) -> None:
    """Block 7 on the planner's view (no connection cost cap): service drops and the
    backbone in each of the three parts."""
    assert all(n > 0 for n in _per_part(_layer(run, "block7@planner", "drops")))
    assert all(n > 0 for n in _per_part(_layer(run, "block7@planner", "backbone")))


def test_a_part_the_investor_leaves_out_is_listed_with_its_reason(run: dict[str, Any]) -> None:
    """On the investor's view the connection cost cap is on: a part may be left out, but
    every building of every part is then either connected or listed as not connected,
    with the cap's reason and its cost per connection."""
    drops = _per_part(_layer(run, "block7@investor", "drops"))
    out = json.loads(run["orch"].read(run["rid"], "block7@investor", "output.json"))
    listed = out.get("not_connected") or []
    assert all(r["reason"] == "not connected: too costly to reach" for r in listed)
    assert all(r.get("cost_per_connection_usd") is not None for r in listed)
    left = [sg.Point(r["lon"], r["lat"]) for r in listed]
    for k, part in enumerate(PARTS):
        if drops[k] == 0:
            # a part with no drop: its buildings are listed, not lost
            assert any(part.contains(p) for p in left), k
