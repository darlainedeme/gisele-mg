"""Read only, kept per (run, route, band, lens), and the study's own community never counted."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pytest
import shapely

from gisele.api import grid_corridor as gc
from gisele.data import find_sites as fsd
from gisele.data import find_sites_communities as fsc
from gisele.data import layout
from tests.fixtures import golden

KM = 1 / 111.32  # a km of latitude, in degrees


def _cols(rows: list[dict[str, Any]]) -> dict[str, np.ndarray]:
    keys = ("geohash", "village_name", "member_ids")
    out: dict[str, np.ndarray] = {}
    for k in rows[0]:
        vals = [r[k] for r in rows]
        out[k] = np.asarray(vals, dtype=object if k in keys else float)
    return out


LON, LAT = 35.0, -14.0
LINE = shapely.LineString([(LON, LAT), (LON + 0.5, LAT)])
COMMUNITIES = [
    # on the line, two members: one with the Atlas's demand, one without
    {"geohash": "a1", "village_name": "Alto", "member_ids": "a1;a2", "lon": LON + 0.25,
     "lat": LAT, "population": 1000.0, "area_km2": 0.5, "num_buildings": 200.0,
     "mv_km": 40.0, "lit_share": 0.5, "served_share": 0.1},
    # 1.5 km off the line: in the 2 km band, not the 1 km one
    {"geohash": "b1", "village_name": "Baixo", "member_ids": "b1", "lon": LON + 0.1,
     "lat": LAT + 1.5 * KM, "population": 500.0, "area_km2": 0.25, "num_buildings": 100.0,
     "mv_km": 30.0, "lit_share": 0.0, "served_share": 0.0},
    # 3 km off: only in the 5 km band
    {"geohash": "c1", "village_name": "Cima", "member_ids": "c1", "lon": LON + 0.3,
     "lat": LAT - 3 * KM, "population": 300.0, "area_km2": 0.2, "num_buildings": 60.0,
     "mv_km": 20.0, "lit_share": 1.0, "served_share": 0.2},
    # 10 km off: in no band
    {"geohash": "d1", "village_name": "Distante", "member_ids": "d1", "lon": LON + 0.2,
     "lat": LAT + 10 * KM, "population": 9000.0, "area_km2": 3.0, "num_buildings": 2000.0,
     "mv_km": 5.0, "lit_share": 1.0, "served_share": 1.0},
    # the study's own, at the line's start: kept apart, never counted
    {"geohash": "s1", "village_name": "Sede", "member_ids": "s1", "lon": LON, "lat": LAT,
     "population": 500.0, "area_km2": 0.3, "num_buildings": 120.0, "mv_km": 50.0,
     "lit_share": 0.0, "served_share": 0.0},
]  # fmt: skip
ATLAS = {
    "a1": {"demand": 30.0, "num_connections": 60, "population": 600.0, "has_nightlight": True},
    "a2": {"demand": None, "num_connections": 20, "population": 400.0, "has_nightlight": False},
    "b1": {"demand": 20.0, "num_connections": 40, "population": 500.0, "has_nightlight": False},
    "c1": {"demand": 10.0, "num_connections": 25, "population": 300.0, "has_nightlight": False},
    "s1": {"demand": 15.0, "num_connections": 30, "population": 500.0, "has_nightlight": False},
}


def _inputs(km: float, **kw: Any) -> gc.Inputs:
    cols = _cols(COMMUNITIES)
    tr = fsc.projection(cols["lon"], cols["lat"])
    base: dict[str, Any] = {
        "line": LINE,
        "route": {"key": "current", "label": "grid connection point today", "route_km": 54.0},
        "band_km": km,
        "communities": cols,
        "projection": tr,
        "atlas": ATLAS,
        "study_ids": {"s1"},
        "per_km_usd": 30000.0,
        "priced_km": 60.0,
        "grid_per_connection_usd": 17250.02,
        "minigrid_per_connection_usd": 1721.32,
        "study_connections": 100.0,
        "facilities": {
            "health": gc.Points(np.array([LON + 0.2, LON + 0.2]), np.array([LAT, LAT + 8 * KM])),
            "schools": gc.Points(np.zeros(0), np.zeros(0)),
            "productive": gc.Points(np.array([LON + 0.1, LON + 0.4]), np.array([LAT, LAT])),
        },
    }
    base.update(kw)
    return gc.Inputs(**base)


def test_the_band_counts_communities_by_their_centre_and_keeps_the_study_apart() -> None:
    got = gc.corridor(_inputs(2))
    assert got["status"] == "computed"
    # the most populous first; the study's own apart; the far one in no band
    assert [r["id"] for r in got["communities"]] == ["a1", "b1"]
    assert [r["id"] for r in got["study"]] == ["s1"]
    assert [r["id"] for r in gc.corridor(_inputs(1))["communities"]] == ["a1"]
    assert [r["id"] for r in gc.corridor(_inputs(5))["communities"]] == ["a1", "b1", "c1"]
    t = got["totals"]
    assert t["communities"] == 2 and t["population"] == 1500
    assert t["area_km2"] == 0.75 and t["density_per_km2"] == 2000
    assert t["people_per_km"] == round(1500 / 54.0)
    assert t["connections"] == 120 and t["communities_with_night_light"] == 1
    # building-weighted: (0.5 x 200 + 0 x 100) / 300
    assert t["lit_share"] == round(100 / 300, 3)
    assert t["mv_km"] == {"median": 35.0, "min": 30.0, "max": 40.0}
    # the band and the line drawn in degrees, the band around the line
    band = shapely.geometry.shape(got["geometry"]["band"])
    assert band.contains(shapely.Point(LON + 0.25, LAT)) and not band.contains(
        shapely.Point(LON + 0.2, LAT + 10 * KM)
    )
    assert got["band"]["assumption"] is True and got["band"]["choices"] == [1, 2, 5]
    # the line drawn simplified, its ends kept, and the stored km never recomputed from it
    drawn = shapely.geometry.shape(got["geometry"]["line"])
    assert drawn.coords[0] == pytest.approx((LON, LAT), abs=1e-5)
    assert got["route"]["route_km"] == 54.0


def test_a_long_winding_route_is_drawn_small() -> None:
    # 5,000 vertices zigzagging a few metres either side of a 50 km line
    xs = np.linspace(LON, LON + 0.45, 5000)
    ys = LAT + np.where(np.arange(5000) % 2, 2e-6, -2e-6)
    got = gc.corridor(_inputs(2, line=shapely.LineString(np.column_stack([xs, ys]))))
    assert len(got["geometry"]["line"]["coordinates"]) < 50
    assert len(json.dumps(got["geometry"])) < 10_000


def test_a_member_without_the_atlas_demand_is_estimated_and_flagged() -> None:
    got = gc.corridor(_inputs(2))
    alto = got["communities"][0]
    # a1's own 30 kWh, and a2's 400 people as 400 / 4.4 households x 0.34 kWh a day
    assert alto["demand_kwh_day"] == round(30.0 + 400 / 4.4 * 0.34, 2)
    assert alto["demand_estimated"] is True and alto["connections"] == 80 and alto["lit"]
    baixo = got["communities"][1]
    assert baixo["demand_kwh_day"] == 20.0 and baixo["demand_estimated"] is False
    assert got["totals"]["demand_estimated_communities"] == 1
    assert "4.4 people a household x 0.34 kWh" in got["estimates"]
    # a community no member of which the Atlas holds is estimated from its people alone
    lone = gc.corridor(_inputs(2, atlas={}))["communities"][1]
    assert lone["demand_kwh_day"] == round(500 / 4.4 * 0.34, 2) and lone["demand_estimated"]


def test_the_line_cost_is_shared_by_the_studys_share_of_the_demand() -> None:
    got = gc.corridor(_inputs(2))
    line = 30000.0 * 60.0  # block 9's priced 60 km, not the road's 54
    assert got["cost"]["line_usd"] == round(line)
    assert got["cost"]["route_km"] == 54.0 and got["cost"]["priced_km"] == 60.0
    assert got["cost"]["basis"] == gc.PRICED_NOTE
    # over everyone the line passes: the corridor's 1,500 people and the study's 500
    assert got["cost"]["per_person_usd"] == round(line / 2000)
    assert got["cost"]["per_community_usd"] == round(line / 3)
    corridor = 30.0 + 400 / 4.4 * 0.34 + 20.0
    s = got["shared"]
    assert s["study_demand_kwh_day"] == 15.0
    assert s["study_share"] == round(15.0 / (15.0 + corridor), 4)
    assert s["per_connection_usd"] == round(line * 15.0 / (15.0 + corridor) / 100.0)
    assert s["block9_grid_per_connection_usd"] == 17250.02
    assert s["block9_minigrid_per_connection_usd"] == 1721.32
    assert s["label"] == "trunk line only; no spurs, transformers or low-voltage network"
    # no study community found: no share, never a guess
    alone = gc.corridor(_inputs(2, study_ids=set()))
    assert alone["study"] == [] and alone["shared"]["study_share"] is None
    assert alone["shared"]["per_connection_usd"] is None


def test_a_community_already_at_the_grid_is_shown_apart_and_not_counted() -> None:
    # Baixo's nearest mapped MV line is 1.5 km away, inside the 2 km band's width
    rows = [dict(r, mv_osm_km=1.5 if r["geohash"] == "b1" else 30.0) for r in COMMUNITIES]
    got = gc.corridor(_inputs(2, communities=_cols(rows)))
    assert [r["id"] for r in got["communities"]] == ["a1"]
    at = got["at_grid"]
    assert at["count"] == 1 and at["population"] == 500
    assert [r["id"] for r in at["communities"]] == ["b1"] and "OpenStreetMap" in at["rule"]
    # not in the totals, the people a km, the cost per person or community, or the share
    t = got["totals"]
    assert t["communities"] == 1 and t["population"] == 1000
    assert t["people_per_km"] == round(1000 / 54.0)
    line = 30000.0 * 60.0
    assert got["cost"]["per_person_usd"] == round(line / 1500)  # Alto's 1,000 and the study's
    assert got["cost"]["per_community_usd"] == round(line / 2)
    corridor = 30.0 + 400 / 4.4 * 0.34
    assert got["shared"]["study_share"] == round(15.0 / (15.0 + corridor), 4)
    # in the 1 km band Baixo is outside the band, so it is neither counted nor at the grid
    one = gc.corridor(_inputs(1, communities=_cols(rows)))
    assert one["at_grid"]["count"] == 0 and [r["id"] for r in one["communities"]] == ["a1"]
    # gridfinder's predicted line alone never puts a community at the grid
    predicted = [dict(r, mv_osm_km=30.0, mv_km=0.1) for r in COMMUNITIES]
    assert gc.corridor(_inputs(2, communities=_cols(predicted)))["at_grid"]["count"] == 0
    # a table without the mapped distance puts none at the grid
    assert gc.corridor(_inputs(2))["at_grid"] == {
        "count": 0,
        "population": 0,
        "rule": gc.AT_GRID_RULE.format(line=gc.AT_GRID_LINES["mapped"]),
        "basis": "mapped",
        "communities": [],
    }  # fmt: skip


def test_on_the_gridfinder_route_the_predicted_line_is_the_grid() -> None:
    # Baixo is 1.5 km from gridfinder's predicted line and 40 km from any mapped one
    rows = [
        dict(r, mv_osm_km=40.0, mv_gridfinder_km=1.5 if r["geohash"] == "b1" else 30.0)
        for r in COMMUNITIES
    ]
    on_gf = gc.corridor(_inputs(2, communities=_cols(rows), at_grid_basis="mapped_or_predicted"))
    assert [r["id"] for r in on_gf["at_grid"]["communities"]] == ["b1"]
    assert on_gf["at_grid"]["basis"] == "mapped_or_predicted"
    assert "gridfinder's predicted" in on_gf["at_grid"]["rule"]
    # on the current route the same community is counted: its mapped line is far
    on_current = gc.corridor(_inputs(2, communities=_cols(rows)))
    assert on_current["at_grid"]["count"] == 0
    assert [r["id"] for r in on_current["communities"]] == ["a1", "b1"]
    assert gc.at_grid_basis("gridfinder") == "mapped_or_predicted"
    assert gc.at_grid_basis("current") == gc.at_grid_basis("hv_corridor") == "mapped"


def test_without_block9s_priced_length_the_line_is_not_priced() -> None:
    got = gc.corridor(_inputs(2, priced_km=None))
    c = got["cost"]
    assert c["line_usd"] is None and c["basis"] == gc.NO_PRICED
    assert c["per_person_usd"] is None and c["per_community_usd"] is None
    assert got["shared"]["per_connection_usd"] is None
    # the people a km stay on the road route
    assert got["totals"]["people_per_km"] == round(1500 / 54.0)


def test_a_community_whose_centre_is_inside_the_site_is_the_studys() -> None:
    site = shapely.Point(LON + 0.1, LAT + 1.5 * KM).buffer(0.002)
    got = gc.corridor(_inputs(2, study_ids=set(), site=site))
    assert [r["id"] for r in got["study"]] == ["b1"]
    # with no Atlas id given, the start's community is an ordinary one of the corridor
    assert [r["id"] for r in got["communities"]] == ["a1", "s1"]


def test_facilities_are_counts_inside_the_band_and_no_household_is_returned() -> None:
    got = gc.corridor(_inputs(2))
    assert got["facilities"]["health"] == 1 and got["facilities"]["schools"] == 0
    assert got["facilities"]["productive_places"] == 2
    assert got["facilities"]["note"] == (
        "Schools and health facilities from the national lists; businesses from Overture."
    )
    allowed = {"id", "name", "lon", "lat", "population", "area_km2", "members",
               "connections", "demand_kwh_day", "demand_estimated", "mv_km", "lit"}  # fmt: skip
    for r in got["communities"] + got["study"]:
        assert set(r) == allowed
    # nothing outlined: the communities are points, and no member's outline is returned
    assert "geometry" not in json.dumps(got["communities"])


def test_kept_answers_skip_a_partial_one() -> None:
    k = gc.Kept(size=2)
    calls: list[int] = []

    def make(partial: bool) -> Any:
        def f() -> dict[str, Any]:
            calls.append(1)
            return {"status": "computed", **({"partial": ["x"]} if partial else {})}

        return f

    k.get(("r", None, 2.0, "planner"), make(True))
    k.get(("r", None, 2.0, "planner"), make(False))
    k.get(("r", None, 2.0, "planner"), make(False))
    assert len(calls) == 2  # the partial answer was read again, the whole one kept
    k.get(("s",), make(False))
    k.get(("t",), make(False))
    k.get(("r", None, 2.0, "planner"), make(False))
    assert len(calls) == 5  # the oldest left when a third arrived


def _seed(tmp_path: Path) -> tuple[Any, str]:
    client = golden.client_on(tmp_path / "data", tmp_path / "home")
    site = golden.new_site(client)
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    run = "r_corridor"
    registry.create_run(run, site, "key", "test", "v", "unknown", 0, {}, "")
    registry.set_run_status(run, "done")
    lon0, lat0 = golden.LON0, golden.LAT0
    line = {"type": "LineString", "coordinates": [[lon0, lat0], [lon0 + 0.3, lat0]]}
    layer = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": line,
                "properties": {"key": "current", "label": "grid connection point today",
                               "route_km": 33.4},
            }
        ],
    }  # fmt: skip
    orch.runs.put_bytes(
        layout.run_file(run, "grid_route", "layers", "routes.json"), json.dumps(layer).encode()
    )
    b9 = {
        "grid_comparison": {
            "headline_distance": "current",
            "connections_year5": 120.0,
            "distances": [{"key": "current", "grid_per_connection_usd": 9000.0, "priced_km": 40.0}],
            "options": {
                "mv_line": {"per_km_with_om_pv_usd": 31594.17},
                "minigrid": {"per_connection_usd": 1500.0},
            },
        }
    }
    for lens in ("planner", "investor"):
        orch.runs.put_bytes(
            layout.run_file(run, f"block9@{lens}", "output.json"), json.dumps(b9).encode()
        )
    return client, run


def test_the_route_reads_the_stored_run_and_writes_nothing(tmp_path: Path) -> None:
    client, run = _seed(tmp_path)
    orch = client.app.state.services()[0]
    # no community table built for the country: said plainly, nothing computed
    r = client.get(f"/api/runs/{run}/grid-corridor")
    assert r.status_code == 200 and r.json()["status"] == "unavailable"
    lon0, lat0 = golden.LON0, golden.LAT0
    table = pa.table(
        {
            "geohash": ["near", "own", "far"],
            "village_name": ["Perto", "Sede", "Longe"],
            "member_ids": ["near", "own", "far"],
            "lon": [lon0 + 0.15, lon0, lon0 + 0.15],
            "lat": [lat0 + 0.5 * KM, lat0, lat0 + 20 * KM],
            "population": [800.0, 400.0, 5000.0],
            "area_km2": [0.4, 0.2, 2.0],
            "num_buildings": [150.0, 90.0, 900.0],
            "mv_km": [25.0, 30.0, 10.0],
            "lit_share": [0.2, 0.0, 1.0],
            "served_share": [0.0, 0.0, 0.5],
        }
    )
    fsd.write(orch.runs, "MOZ", table, "test-1", [], fsc.table_unit(gc.UNIT))
    fsd.MEMO.clear()
    before = sorted(orch.runs.list(layout.run_file(run, "")))
    r = client.get(f"/api/runs/{run}/grid-corridor", params={"lens": "investor"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "computed" and body["lens"] == "investor"
    assert body["route"]["key"] == "current" and body["route"]["route_km"] == 33.4
    assert body["route"]["priced_by_block9"] == "current"
    # the community whose centre is in the site is the study's, never counted
    assert [c["id"] for c in body["communities"]] == ["near"]
    assert [c["id"] for c in body["study"]] == ["own"]
    assert body["at_grid"]["count"] == 0
    assert body["cost"]["line_usd"] == round(31594.17 * 40.0)
    assert body["cost"]["route_km"] == 33.4 and body["cost"]["priced_km"] == 40.0
    assert body["shared"]["block9_grid_per_connection_usd"] == 9000.0
    assert body["shared"]["study_connections"] == 120
    assert set(body["sources"]) >= {"route", "communities", "cost"}
    # read only: the run's files are as they were
    assert sorted(orch.runs.list(layout.run_file(run, ""))) == before
    # kept in this process: the same answer again
    assert client.get(f"/api/runs/{run}/grid-corridor", params={"lens": "investor"}).json() == body
    # a key the run stores no route for, and asks the route refuses
    r = client.get(f"/api/runs/{run}/grid-corridor", params={"route": "gridfinder"})
    assert r.status_code == 200 and r.json()["status"] == "no_route"
    assert r.json()["keys"] == ["current"]
    for bad in ({"band_km": 3}, {"band_km": "x"}, {"route": "as_of"}, {"route": "nope"}):
        assert client.get(f"/api/runs/{run}/grid-corridor", params=bad).status_code == 422, bad
    assert client.get("/api/runs/r_missing/grid-corridor").status_code == 404


@pytest.mark.parametrize("km", [1, 2, 5])
def test_every_band_is_accepted(km: int) -> None:
    assert km in gc.BANDS
    assert gc.corridor(_inputs(km))["band"]["km"] == km


def test_a_block9_read_the_store_fails_is_partial_and_never_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.data.storage import StoreError

    client, run = _seed(tmp_path)
    orch = client.app.state.services()[0]
    lon0, lat0 = golden.LON0, golden.LAT0
    table = pa.table(
        {
            "geohash": ["near", "own"],
            "village_name": ["Perto", "Sede"],
            "member_ids": ["near", "own"],
            "lon": [lon0 + 0.15, lon0],
            "lat": [lat0 + 0.5 * KM, lat0],
            "population": [800.0, 400.0],
            "area_km2": [0.4, 0.2],
            "num_buildings": [150.0, 90.0],
        }
    )
    fsd.write(orch.runs, "MOZ", table, "test-2", [], fsc.table_unit(gc.UNIT))
    fsd.MEMO.clear()
    real = orch.read
    failed: list[str] = []

    def flaky(run_id: str, name: str, *rest: str) -> bytes:
        if name.startswith("block9") and not failed:
            failed.append(name)
            raise StoreError("the store did not answer")
        return bytes(real(run_id, name, *rest))

    monkeypatch.setattr(orch, "read", flaky)
    first = client.get(f"/api/runs/{run}/grid-corridor").json()
    assert first["status"] == "computed"
    assert any("block9@planner" in p for p in first["partial"])
    second = client.get(f"/api/runs/{run}/grid-corridor").json()
    assert "partial" not in second and second["cost"]["line_usd"] == round(31594.17 * 40.0)
    # the whole answer is kept: a third ask gives the same
    assert client.get(f"/api/runs/{run}/grid-corridor").json() == second
