"""Two runs side by side: the pure comparison on made-up outputs, then the endpoint on two runs of
the synthetic site with different offers."""

from __future__ import annotations

from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.compare import assumption_differences, compare, pick, snapshot_differences
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


def test_pick_reads_values_bands_and_counts() -> None:
    out = {"a": {"value": 3.0}, "b": {"band": {"p10": 1, "p50": 2, "p90": 3}}, "l": [1, 2]}
    assert pick(out, ("a",)) == 3.0
    assert pick(out, ("b",)) == 2
    assert pick(out, ("l", "#")) == 2
    assert pick(out, ("missing", "x")) is None
    assert pick(None, ("a",)) is None


def test_assumptions_and_snapshot_differences() -> None:
    pa = {"seed": 1, "assumptions": {"block9.x": 0.5}}
    pb = {"seed": 1, "assumptions": {"block9.x": 0.7, "block6.y": 2}}
    diff = assumption_differences(pa, pb)
    assert [d["key"] for d in diff] == ["assumptions.block6.y", "assumptions.block9.x"]
    da = [{"dataset_id": "wpop", "version": "1"}, {"dataset_id": "osm", "version": "a"}]
    db = [{"dataset_id": "wpop", "version": "2"}, {"dataset_id": "osm", "version": "a"}]
    assert snapshot_differences(da, db) == [{"dataset_id": "wpop", "a": ["1"], "b": ["2"]}]
    assert snapshot_differences(da, da) == []


def test_compare_rows_by_lens_with_the_difference() -> None:
    outs: dict[tuple[str, str], dict[str, Any]] = {
        ("A", "block2"): {"summary": {"households": {"value": 100}}},
        ("B", "block2"): {"summary": {"households": {"value": 150}}},
        ("A", "block6@planner"): {"sizes": {"pv_kwp": {"value": 20.0}}},
        ("B", "block6@planner"): {"sizes": {"pv_kwp": {"value": 30.0}}},
        # a run from before the lenses were branches stores the step unsuffixed
        ("A", "block6"): {"sizes": {"pv_kwp": {"value": 99.0}}},
        ("A", "block1"): {"flags": [{"key": "flood", "state": "yes"}, {"key": "x", "state": "no"}]},
    }
    run_a = {"run_id": "A", "site_id": "s", "params": {"seed": 1}, "code_version": "c"}
    run_b = {"run_id": "B", "site_id": "s", "params": {"seed": 2}, "code_version": "c"}
    c = compare(run_a, run_b, lambda r, s: outs.get((r, s)), lambda r: [])
    rows = {(r["label"], r["lens"]): r for r in c["rows"]}
    hh = rows[("Households", None)]
    assert (hh["a"], hh["b"], hh["diff"], hh["rel"]) == (100, 150, 50.0, 0.5)
    pv = rows[("PV", "planner")]
    assert (pv["a"], pv["b"], pv["diff"]) == (20.0, 30.0, 10.0)
    # neither run holds the investor branch: the unsuffixed step answers (a run from before)
    assert (rows[("PV", "investor")]["a"], rows[("PV", "investor")]["b"]) == (99.0, None)
    assert c["same_site"] and c["same_code"] and c["same_snapshot"]
    assert c["assumption_differences"] == [{"key": "seed", "a": 1, "b": 2}]
    assert c["flags"] == {"a": ["flood"], "b": []}


def test_the_lv_cable_per_service_drop_reads_a_run_stored_before_the_rename() -> None:
    """Block 7's LV cable over the service drops is `per_service_drop_m` since block7/25; a run
    stored before keeps `per_connection_m`, the same number."""
    new = {"lengths": {"per_service_drop_m": {"value": 15.15}}}
    old = {"lengths": {"per_connection_m": {"value": 14.0}}}
    outs = {("A", "block7@planner"): new, ("B", "block7@planner"): old}
    run = {"site_id": "s", "params": {}, "code_version": "c"}
    a, b = {**run, "run_id": "A"}, {**run, "run_id": "B"}
    c = compare(a, b, lambda r, st: outs.get((r, st)), lambda r: [])
    rows = {(r["label"], r["lens"]): r for r in c["rows"]}
    drop = rows[("LV cable per service drop", "planner")]
    assert (drop["a"], drop["b"]) == (15.15, 14.0)
    assert not any(r["label"] == "Cable per connection" for r in c["rows"])


def test_a_pair_on_different_solar_years_is_flagged() -> None:
    """Compare says which solar year each run sized on, and flags a pair whose years differ."""
    pvgis = {
        "resource": {
            "solar_source": {
                "source": "pvgis",
                "label": "PVGIS 5.3, PVGIS-SARAH3",
                "version": "5.3-PVGIS-SARAH3",
                "dataset": "PVGIS-SARAH3",
                "tag": "measured",
            }
        }
    }
    older = {
        "resource": {
            "source": "pvgis",
            "database": "PVGIS-SARAH3",
            "annual_kwh_per_kwp": {"sources": ["pvgis@5.3-PVGIS-SARAH3"]},
        }
    }
    nasa = {
        "resource": {
            "solar_source": {
                "source": "nasa-power",
                "label": "NASA POWER, hourly 2023",
                "version": "hourly-2023",
                "dataset": "NASA POWER hourly-2023",
                "tag": "proxy",
            }
        }
    }
    run = {"site_id": "s", "params": {}, "code_version": "c"}
    a, b, c = {**run, "run_id": "A"}, {**run, "run_id": "B"}, {**run, "run_id": "C"}
    outs = {("A", "block5"): pvgis, ("B", "block5"): older, ("C", "block5"): nasa}
    same = compare(a, b, lambda r, st: outs.get((r, st)), lambda r: [])
    assert same["solar"]["same"] is True
    assert same["solar"]["b"]["label"] == "PVGIS 5.3, PVGIS-SARAH3"
    assert same["solar"]["b"]["tag"] == "measured"
    differ = compare(a, c, lambda r, st: outs.get((r, st)), lambda r: [])
    assert differ["solar"]["same"] is False
    assert (differ["solar"]["a"]["tag"], differ["solar"]["b"]["tag"]) == ("measured", "proxy")


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("cmp_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("cmp_home"))
    return TestClient(app)


def test_the_endpoint_compares_two_stored_runs(client: TestClient) -> None:
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    r = client.post("/api/sites", json={"geometry": shapely.geometry.mapping(SITE), "name": "c"})
    assert r.status_code == 200, r.text
    site_id, a = r.json()["site"]["site_id"], r.json()["run"]["run_id"]
    wait_finished(orch, a)
    offer = {"tariff_usd_per_kwh": 0.14, "connection_fee_usd": 25.0}
    r = client.post("/api/runs", json={"site_id": site_id, "params": {"offer": offer}})
    b = r.json()["run_id"]
    wait_finished(orch, b)
    c = client.get(f"/api/compare?a={a}&b={b}")
    assert c.status_code == 200, c.text
    body = c.json()
    assert body["same_site"] and body["same_snapshot"]
    assert body["solar"]["same"] and body["solar"]["a"]["source"] == "pvgis"
    assert any(d["key"].startswith("offer.") for d in body["assumption_differences"])
    hh = next(x for x in body["rows"] if x["label"] == "Households")
    assert hh["a"] == hh["b"] and hh["a"] is not None  # the offer leaves the twin alone
    assert {x["lens"] for x in body["rows"]} == {None, "planner", "investor"}
    assert client.get(f"/api/compare?a={a}&b=r_nope").status_code == 404
