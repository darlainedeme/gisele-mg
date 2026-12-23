"""Every productive activity the run assumes will start, in one table: the table's origins, counts
and kWh from the stored cases file, and the route over a real synthetic run. Read-only: the route
writes nothing."""

from __future__ import annotations

from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import productive_activities as pa
from gisele.api import productive_cases as pc
from gisele.api.app import create_app
from gisele.api.productive_wiring import CASES_FILE
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


def _row(kind: str, key: str, units: int | None, kwh: float) -> dict[str, Any]:
    return {
        "id": f"{kind}:{key}",
        "key": key,
        "name": key.title(),
        "kind": kind,
        "units": units,
        "kwh": kwh,
    }


def _cases(item12: bool = True) -> dict[str, Any]:
    year5 = [
        _row("found", "shop", 3, 400.0),
        _row("candidate", "feed_mill", 1, 8000.0),
        _row("candidate", "shop", 18, 7900.0),
        {
            **_row("entrepreneurs", "new_entrepreneurs", 48, 5600.0),
            "name": "Household entrepreneurs (lever 2)",
        },
    ]
    cases: dict[str, Any] = {
        "kwh_by_activity": {"1": [_row("found", "shop", 3, 390.0)], "5": year5},
        "cases": [
            {"activity_id": "feed_mill", "in_run": {"candidate": 1, "found": 0}, "in_run_year": 5},
            {"activity_id": "shop", "in_run": {"candidate": 18, "found": 3}, "in_run_year": 5},
        ],
    }
    if item12:
        cases["population_productive"] = {
            "machines": {"by_activity": {"feed_mill": 1}, "source": "https://example/ruling"},
            "mix_sources": {"shop": "AMDA 2024 p. 61: 15 commercial users per 100 households"},
            "entrepreneurs_note": "They come only from shop-like places.",
        }
    return cases


BLOCK4 = {
    "loads": [
        {"type_id": "shop", "status": "existing", "rule": "mapped shop, OSM shop=*"},
        {"type_id": "shop", "status": "existing", "rule": "mapped shop, OSM shop=*"},
        {"type_id": "mill", "status": "candidate_v2", "rule": "not a found load"},
    ]
}


def test_each_origin_has_its_rows_counts_kwh_and_source() -> None:
    t = pa.table(_cases(), BLOCK4)
    assert t["year"] == 5 and t["cards_year"] == 5 and t["item12"] is True
    by = {(r["origin"], r["activity"]): r for r in t["rows"]}
    assert set(by) == {
        ("found", "shop"),
        ("screen", "feed_mill"),
        ("plan", "shop"),
        ("households", "new_entrepreneurs"),
    }
    assert by[("found", "shop")]["count"] == 3
    assert by[("found", "shop")]["rules"] == ["mapped shop, OSM shop=*"]
    assert by[("found", "shop")]["found_from"] == [
        {"status": "existing", "words": pa.FOUND_FROM["existing"], "count": 2}
    ]
    assert by[("plan", "shop")]["found_from"] is None
    assert by[("screen", "feed_mill")]["source"].endswith("(https://example/ruling)")
    assert by[("plan", "shop")]["source"].startswith("AMDA 2024")
    assert by[("households", "new_entrepreneurs")]["name"] == pa.HOUSEHOLDS_NAME
    assert t["total"] == {"count": 70, "kwh_year": 21900.0}
    assert t["by_origin"]["plan"] == {"count": 18, "kwh_year": 7900.0}
    # the table and the Business cases cards show the same counts
    assert by[("screen", "feed_mill")]["card"] == {"in_run": 1, "year": 5}
    assert by[("plan", "shop")]["card"] == {"in_run": 18, "year": 5}
    assert by[("found", "shop")]["card"] == {"in_run": 3, "year": 5}
    held_not = by[("households", "new_entrepreneurs")]["card"]
    assert held_not["in_run"] is None and "counted, not costed" in held_not["note"]


def test_no_internal_name_in_what_the_page_reads() -> None:
    t = pa.table(_cases(), BLOCK4)
    words = " ".join(str(r[k]) for r in t["rows"] for k in ("name", "origin_words", "source"))
    for internal in ("lever", "v2:", "population:", "candidate_v2", "block4"):
        assert internal not in words


def test_each_row_carries_its_catalogue_sector_or_says_why_not() -> None:
    """G3's map colours by sector with a legend matching the table: the catalogue's words as they
    are; none for household businesses or an activity the catalogue lacks, each with its reason in
    words."""
    sectors = {"shop": "Trade and services", "feed_mill": "Agro-processing"}
    t = pa.table(_cases(), BLOCK4, sectors=sectors)
    by = {(r["origin"], r["activity"]): r for r in t["rows"]}
    assert by[("found", "shop")]["sector"] == "Trade and services"
    assert by[("plan", "shop")]["sector"] == "Trade and services"
    assert by[("screen", "feed_mill")]["sector"] == "Agro-processing"
    for r in t["rows"]:
        assert (r["sector"] is None) == (r["sector_note"] is not None)
    hh = by[("households", "new_entrepreneurs")]
    assert hh["sector"] is None and hh["sector_note"] == pa.SECTOR_HOUSEHOLDS
    # an activity the catalogue lacks, and a catalogue that could not be read
    lacking = pa.table(_cases(), BLOCK4, sectors={"shop": "Trade and services"})
    mill = next(r for r in lacking["rows"] if r["activity"] == "feed_mill")
    assert mill["sector"] is None and mill["sector_note"] == pa.SECTOR_NOT_IN_CATALOGUE
    unread = pa.table(_cases(), BLOCK4)
    assert all(r["sector"] is None for r in unread["rows"])
    assert {r["sector_note"] for r in unread["rows"]} == {
        pa.SECTOR_NOT_READ,
        pa.SECTOR_HOUSEHOLDS,
    }


def test_without_item12_every_candidate_is_the_resource_screens() -> None:
    t = pa.table(_cases(item12=False), BLOCK4)
    assert t["item12"] is False
    candidates = [r for r in t["rows"] if r["origin"] not in ("found", "households")]
    assert {r["activity"] for r in candidates} == {"feed_mill", "shop"}
    assert {r["origin"] for r in candidates} == {"screen"}


def test_a_year_is_chosen_and_one_the_run_does_not_hold_is_refused() -> None:
    t = pa.table(_cases(), BLOCK4, year=1)
    assert t["year"] == 1 and [r["activity"] for r in t["rows"]] == ["shop"]
    with pytest.raises(ValueError, match="years 1 to 5"):
        pa.table(_cases(), BLOCK4, year=9)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("activities_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("activities_home"))
    return TestClient(app)


@pytest.fixture(scope="module")
def run_id(client: TestClient) -> str:
    r = client.post("/api/sites", json={"geometry": shapely.geometry.mapping(SITE), "name": "a"})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run"]["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    return rid


def test_the_route_reads_the_stored_cases_file(client: TestClient, run_id: str) -> None:
    out = client.get(f"/api/runs/{run_id}/productive/activities").json()
    stored = pc.stored(client.app.state.services()[0].read(run_id, "block4", CASES_FILE))  # type: ignore[attr-defined]
    if stored is None:
        assert out == {"stored": False}
        return
    year = str(out["year"])
    assert out["total"]["kwh_year"] == pytest.approx(
        sum(float(r["kwh"]) for r in stored["kwh_by_activity"][year]), abs=0.5
    )
    for row in out["rows"]:
        if row["card"]["year"] == out["year"]:
            assert row["card"]["in_run"] == row["count"]
        # every row has its sector or says why not (the synthetic site's catalogue is read)
        assert (row["sector"] is None) == bool(row["sector_note"])
        if row["origin"] != "households":
            assert row["sector"], row
    assert out["catalogue"]["read"].startswith("productive use v2 catalogue")


def test_the_route_refuses_a_year_and_an_unknown_run(client: TestClient, run_id: str) -> None:
    base = client.get(f"/api/runs/{run_id}/productive/activities").json()
    bad = client.get(f"/api/runs/{run_id}/productive/activities?year=99")
    assert bad.status_code == (422 if base.get("stored") else 200)
    assert client.get("/api/runs/r_nope/productive/activities").status_code == 404
