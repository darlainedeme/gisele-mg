"""Public facilities from official lists, on the synthetic site with Mozambique's two lists in its
catalogue: the twin places the listed school and health unit before any tag or footprint rule,
tagged with their list and its year; block 3 scales their placeholders by classrooms and class; a
listed point with no footprint near stays on the map and out of the load; the user's edit still
wins."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.012, LAT0 - 0.012, LON0 + 0.012, LAT0 + 0.012)


@pytest.fixture(scope="module")
def run() -> tuple[TestClient, str, str]:
    MEMO.clear()
    tmp = Path(tempfile.mkdtemp(prefix="official_"))
    ctx = synthetic.build(tmp / "data", official=True)
    client = TestClient(create_app(profile="test", ctx=ctx, home=tmp / "home"))
    site = client.post(
        "/api/sites",
        json={"geometry": shapely.geometry.mapping(SITE), "name": "village", "auto_run": False},
    ).json()["site"]["site_id"]
    run_id = client.post("/api/runs", json={"site_id": site, "params": {}}).json()["run_id"]
    wait_finished(client.app.state.services()[0], run_id)  # type: ignore[attr-defined]
    return client, run_id, site


def _table(client: TestClient, run_id: str) -> dict[str, list[Any]]:
    """The twin's building table, as blocks 3 to 7 read it."""
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    body = orch.read(run_id, "block2", "buildings.parquet")
    table = pq.read_table(pa.BufferReader(body))
    cols: dict[str, list[Any]] = table.drop_columns(["geometry", "bbox"]).to_pydict()
    return cols


def test_the_lists_place_their_facilities_first(run: tuple[TestClient, str, str]) -> None:
    client, run_id, _ = run
    twin = client.get(f"/api/runs/{run_id}/blocks/block2").json()
    t = _table(client, run_id)
    row = {bid: k for k, bid in enumerate(t["id"])}
    # the school listed 15 m from the tagged school's footprint goes on that footprint
    k = row["b0000"]
    assert t["class"][k] == "public" and t["subtype"][k] == "school"
    assert t["class_rule"][k] == "official:ingd"
    assert t["class_source"][k].startswith("ingd-schools@")
    assert t["classrooms"][k] == 8.0
    assert t["facility_class"][k] == "primary, complete (EP1 and EP2)"
    # the health unit on an untagged footprint, whatever its size said before
    health = [i for i, r in enumerate(t["class_rule"]) if r == "official:misau"]
    assert len(health) == 1
    h = health[0]
    assert t["subtype"][h] == "health" and t["households"][h] == 0
    assert t["facility_class"][h] == "Centro de Saúde Rural I"
    assert t["class_source"][h].startswith("misau-health-facilities@")
    # the summary: tagged proxy, with each list's year, and a unit built since not in it
    v = twin["summary"]["official_facilities"]
    assert v["value"] == 2 and v["tag"] == "proxy"
    assert "(2017)" in v["note"] and "(2022)" in v["note"]
    assert "built since" in v["note"]
    lists = {c["kind"]: c for c in twin["official"]}
    assert lists["health"]["vintage"] == "2017" and lists["health"]["placed"] == 1
    assert lists["school"]["placed"] == 1 and lists["school"]["no_footprint"] == 1
    assert twin["audit"]["official:ingd"] == 1 and twin["audit"]["official:misau"] == 1
    # the corner school with no footprint near stays on the map, from its list
    fac = client.get(f"/api/runs/{run_id}/layers/block2/facilities").json()
    loose = [
        f["properties"]
        for f in fac["features"]
        if f["properties"].get("from") == "official list, no footprint"
    ]
    assert [p["id"] for p in loose] == ["ingd-test00000002"]
    assert loose[0]["source"].startswith("ingd-schools@")


def test_block3_scales_the_listed_facilities(run: tuple[TestClient, str, str]) -> None:
    client, run_id, _ = run
    bundle = client.get(f"/api/runs/{run_id}/blocks/block3").json()["bundles"]["central"]
    listed = {f["kind"]: f for f in bundle["listed_facilities"]}
    # The school's building is lit with a line within the drop distance, and by default the whole
    # community is treated as unelectrified, so it carries its load
    assert sorted(listed) == ["health", "school"]
    assert listed["school"]["kwh_day"] == pytest.approx(8.0)
    assert listed["school"]["basis"] == "8 classrooms against 4"
    assert listed["health"]["kwh_day"] == pytest.approx(27.6)
    assert listed["health"]["basis"].startswith(
        "Centro de Saúde Rural I, 27.6 kWh/day, medium confidence; IRENA Tables 4.9 and 4.10"
    )
    assert listed["health"]["tag"] == "default"
    assert listed["health"]["source"].startswith("misau-health-facilities@")
    assert "from official lists" in bundle["public_kwh_day"]["note"]
    # the drawer lists the match distance under the community page
    rows = {r["key"]: r for r in client.get(f"/api/runs/{run_id}/assumptions").json()["rows"]}
    assert rows["block2.official_match_m"]["value"] == 100.0


def test_a_served_facility_stays_out_with_the_switch_off(run: tuple[TestClient, str, str]) -> None:
    """With 'Treat the whole community as unelectrified' off, the school's building, lit with
    an OSM-mapped line within the drop distance, is served and stays out of the load, as any
    served facility does (its classrooms: tests/core/test_block3.py)."""
    client, _, site = run
    params = {"assumptions": {"block2.whole_community_unelectrified": "off"}}
    off = client.post("/api/runs", json={"site_id": site, "params": params}).json()["run_id"]
    wait_finished(client.app.state.services()[0], off)  # type: ignore[attr-defined]
    t = _table(client, off)
    k = t["id"].index("b0000")
    assert t["served"][k] and t["served_by"][k] == "osm_line"
    bundle = client.get(f"/api/runs/{off}/blocks/block3").json()["bundles"]["central"]
    assert sorted(f["kind"] for f in bundle["listed_facilities"]) == ["health"]


def test_the_users_edit_still_wins(run: tuple[TestClient, str, str]) -> None:
    client, _, site = run
    params = {"overrides": {"b0000": {"klass": "commercial", "subtype": "shop"}}}
    again = client.post("/api/runs", json={"site_id": site, "params": params}).json()["run_id"]
    wait_finished(client.app.state.services()[0], again)  # type: ignore[attr-defined]
    t = _table(client, again)
    k = t["id"].index("b0000")
    assert t["class"][k] == "commercial" and t["class_rule"][k] == "manual"
