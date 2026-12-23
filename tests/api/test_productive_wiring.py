"""Productive use v2 sized into the run, on the synthetic site (offline): the switch's four modes
reach block 4, its 8760 and the run key; "off" is today's run."""

from __future__ import annotations

import io
import json
from collections import Counter

import pyarrow.parquet as pq
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.api.productive_wiring import FOUND
from gisele.api.runner import RunParams
from gisele.core.types import Mode
from gisele.data.adapters import MEMO, PRODUCTIVE_V2_DATASETS
from gisele.data.catalogue import CatalogueEntry
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("wire_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("wire_home"))
    return TestClient(app)


@pytest.fixture(scope="module")
def site_id(client: TestClient) -> str:
    r = client.post("/api/sites", json={"geometry": shapely.geometry.mapping(SITE), "name": "w"})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run"]["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    return str(r.json()["site"]["site_id"])


# The pump rule and v2's wiring on the preset list: the population plan off
POP_OFF = {"block4.population_productive": False}


def _run(client: TestClient, site_id: str, mode: str) -> str:
    # productive use v2's wiring on the preset list: the population plan off
    params = {"productive_v2": mode, "assumptions": POP_OFF}
    r = client.post("/api/runs", json={"site_id": site_id, "params": params})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    return rid


def _b4(client: TestClient, rid: str) -> tuple[dict, float]:
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    out = json.loads(orch.read(rid, "block4", "output.json"))
    t = pq.read_table(io.BytesIO(orch.read(rid, "block4", "load_8760.parquet")))
    return out, float(sum(t.column("productive_kw").to_pylist()))


def test_the_default_is_on() -> None:
    assert RunParams().productive_v2 == "on"


def test_none_has_no_productive_load(client: TestClient, site_id: str) -> None:
    out, kw = _b4(client, _run(client, site_id, "none"))
    assert out["loads"] == [] and kw == 0.0
    assert out["parameters"]["productive_v2"]["value"] == "none"


def test_found_only_keeps_the_activities_found(client: TestClient, site_id: str) -> None:
    off, _ = _b4(client, _run(client, site_id, "off"))
    found, _ = _b4(client, _run(client, site_id, "found_only"))
    assert all(ld["status"] in FOUND for ld in found["loads"])
    assert len(found["loads"]) == sum(ld["status"] in FOUND for ld in off["loads"])
    assert "productive_v2" not in off["parameters"]  # off is block 4 as before


def test_on_adds_only_strong_candidates_on_routable_points(
    client: TestClient, site_id: str
) -> None:
    out, kw = _b4(client, _run(client, site_id, "on"))
    cands = [ld for ld in out["loads"] if ld["status"] == "candidate_v2"]
    for ld in cands:
        assert ld["building_id"] is not None and ld["daily_kwh_year1"] > 0
        assert "strong band" in ld["rule"]
    users = [y["users"]["p50"] for y in out["by_year"]]
    assert all(u == len(out["loads"]) for u in users)
    assert kw >= 0.0


def test_found_only_drops_the_modelled_load_and_keeps_the_residential_day(
    client: TestClient, site_id: str
) -> None:
    """The found activities alone: block 4's expected baseline and new entrepreneurs leave (they
    were kept by a share of 1 before), totals read year 5 as block 4's do, and the residential day
    is block 3's, untouched."""
    off, _ = _b4(client, _run(client, site_id, "off"))
    found, _ = _b4(client, _run(client, site_id, "found_only"))
    k_off = [y["kwh"]["p50"] for y in off["by_year"]]
    k_found = [y["kwh"]["p50"] for y in found["by_year"]]
    assert all(f <= o + 1e-6 for f, o in zip(k_found, k_off, strict=True))
    if sum(y["new_entrepreneurs"]["p50"] for y in off["by_year"]) > 0:
        assert sum(k_found) < sum(k_off)
    assert found["kwh_year"]["value"] == pytest.approx(k_found[min(4, len(k_found) - 1)], rel=1e-3)
    for k, v in off["daily_profile_kw"].items():
        if not k.endswith("_productive"):
            assert found["daily_profile_kw"][k] == v


def test_on_adds_the_candidates_flat_over_the_years(client: TestClient, site_id: str) -> None:
    found, _ = _b4(client, _run(client, site_id, "found_only"))
    on, _ = _b4(client, _run(client, site_id, "on"))
    gap = [
        o["kwh"]["p50"] - f["kwh"]["p50"]
        for o, f in zip(on["by_year"], found["by_year"], strict=True)
    ]
    assert max(gap) - min(gap) < 1e-3  # one unit each from year 1, no ramp


def test_users_by_type_are_the_list_the_run_sizes(client: TestClient, site_id: str) -> None:
    """v3 corrections 8b: with v2 sized in, block 4's by-type counts are its loads by type,
    one each, without the new entrepreneurs the run no longer sizes; with v2 off they stay
    block 4's own."""
    on, _ = _b4(client, _run(client, site_id, "on"))
    counts = Counter(ld["type_id"] for ld in on["loads"])
    assert on["users_by_type"] == {k: float(v) for k, v in counts.items()}
    assert "new_entrepreneurs" not in on["users_by_type"]
    y5 = on["by_year"][min(4, len(on["by_year"]) - 1)]
    assert sum(on["users_by_type"].values()) == y5["users"]["p50"]
    off, _ = _b4(client, _run(client, site_id, "off"))
    assert "new_entrepreneurs" in off["users_by_type"]


def test_an_irrigation_case_is_one_pump_to_a_building_over_the_field_edge(
    client: TestClient, site_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A strong irrigation candidate whose case sizes six pumps is no longer one 4.5 kW load on the
    building nearest the field-edge point. Each pump is its own connection, at the case's per-pump
    rating and a sixth of the day, on the potential customers nearest the field edge, one to a
    building. Block 4 prints 21 there."""
    from gisele.api import productive_v2 as pv
    from gisele.api import productive_wiring as pw

    original = pv.compute
    shape_kw = [0.0] * 6 + [0.75 * 6] * 8 + [0.0] * 10  # six pumps, 8 hours a day

    def with_irrigation(*args: object, **kwargs: object) -> dict:
        out = dict(original(*args, **kwargs))  # type: ignore[arg-type]
        out["candidates"] = [
            *out.get("candidates", []),
            {
                "activity_id": "irrigation_pump",
                "name": "Irrigation pump",
                "gates_passed": True,
                "score": 0.9,
                "placement": {"rule": "field_edge", "lon": LON0, "lat": LAT0},
            },
        ]
        out["loads"] = [
            *out.get("loads", []),
            {"activity_id": "irrigation_pump", "daily_kwh": sum(shape_kw), "kw": shape_kw},
        ]
        out["business_cases"] = [
            *out.get("business_cases", []),
            {
                "activity_id": "irrigation_pump",
                "status": "computed",
                "peak_kw": 4.5,
                "count_supported": 6.0,
                "production": 3.6,
                "daily_kwh": sum(shape_kw),
            },
        ]
        return out

    monkeypatch.setattr(pv, "compute", with_irrigation)
    r = client.post(
        "/api/runs",
        json={
            "site_id": site_id,
            "params": {"productive_v2": "on", "seed": 105, "assumptions": POP_OFF},
        },
    )
    assert r.status_code == 200, r.text
    rid = str(r.json()["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    rows = {b["block"]: b for b in client.get(f"/api/runs/{rid}").json()["blocks"]}
    assert rows["block4"]["status"] == "done", rows["block4"].get("error")
    out, _ = _b4(client, rid)
    pumps = [ld for ld in out["loads"] if ld["type_id"] == "irrigation_pump"]
    assert 1 <= len(pumps) <= 6
    assert len({ld["building_id"] for ld in pumps}) == len(pumps)  # one pump to a building
    for ld in pumps:
        assert ld["rated_kw"] == 0.75 and ld["three_phase"] is False
        assert abs(ld["daily_kwh_year1"] - sum(shape_kw) / 6) < 1e-9
        assert "one of the case's 6 pumps" in ld["rule"] and "" in ld["rule"]
    note = out["parameters"]["productive_v2"]["note"]
    assert f"irrigation_pump: {len(pumps)} of the case's 6 pumps placed" in note
    # the case counts once among the candidates, however many pumps it placed
    others = len([ld for ld in out["loads"] if ld["status"] == "candidate_v2"]) - len(pumps)
    assert f"; {others + 1} v2 candidates in the strong band" in note
    # the key, printed only where an irrigation case is placed; this case names no days, so it runs
    # every day as before
    assert out["code_version"] == "block4/28"
    assert pw.SPREAD == ("irrigation_pump",)
    # the pumps are irrigation points apart from the connections
    points = out["irrigation_points"]
    assert points["points"] == len(pumps)
    assert points["label"] == f"{len(pumps)} irrigation points on field-edge buildings"
    assert points["season"]["irrigation_pump"]["days"] == 365


def test_an_irrigation_case_runs_on_its_own_days_before_planting(
    client: TestClient, site_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The days end the day before the calendar zone's planting, and every in-season month's day
    carries the case's daily kWh."""
    from gisele.api import productive_v2 as pv

    original = pv.compute
    shape_kw = [0.0] * 6 + [0.75 * 6] * 8 + [0.0] * 10  # six pumps, 8 hours a day: 36 kWh
    daily = sum(shape_kw)

    def with_irrigation(*args: object, **kwargs: object) -> dict:
        out = dict(original(*args, **kwargs))  # type: ignore[arg-type]
        out["candidates"] = [
            *out.get("candidates", []),
            {"activity_id": "irrigation_pump", "name": "Irrigation pump", "gates_passed": True,
             "score": 0.9, "placement": {"rule": "field_edge", "lon": LON0, "lat": LAT0}},
        ]  # fmt: skip
        out["loads"] = [
            *out.get("loads", []),
            {"activity_id": "irrigation_pump", "daily_kwh": daily, "kw": shape_kw},
        ]
        out["business_cases"] = [
            *out.get("business_cases", []),
            {"activity_id": "irrigation_pump", "status": "computed", "peak_kw": 4.5,
             "count_supported": 6.0, "production": 3.6, "daily_kwh": daily,
             "kwh_year": daily * 150, "inputs": [{"name": "days_year", "value": 150.0}]},
        ]  # fmt: skip
        return out

    monkeypatch.setattr(pv, "compute", with_irrigation)
    r = client.post(
        "/api/runs",
        json={
            "site_id": site_id,
            "params": {"productive_v2": "on", "seed": 150, "assumptions": POP_OFF},
        },
    )
    assert r.status_code == 200, r.text
    rid = str(r.json()["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    out, _ = _b4(client, rid)
    pumps = [ld for ld in out["loads"] if ld["type_id"] == "irrigation_pump"]
    share = len(pumps) / 6
    assert pumps and out["irrigation_points"]["points"] == len(pumps)
    se = out["irrigation_points"]["season"]["irrigation_pump"]
    assert se["days"] == 150 and se["planting_months"][0] in range(1, 13)
    # each pump keeps the case's daily kWh on an irrigation day, and its working-day rating
    assert all(abs(ld["daily_kwh_year1"] - daily / 6) < 1e-9 for ld in pumps)
    assert all(ld["rated_kw"] == 0.75 for ld in pumps)
    # the year is the case's 150 days, not 365
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    cases = json.loads(orch.read(rid, "block4", "business_cases.json"))
    row = next(x for x in cases["kwh_by_activity"]["1"] if x["id"] == "candidate:irrigation_pump")
    assert abs(row["kwh"] - daily * 150 * share) < 1e-6
    assert "its case's 150 days a year only" in out["parameters"]["productive_v2"]["note"]
    # with productive seasonality on (the default), the irrigation day is a seasonal part
    note = out["parameters"]["productive_seasonality"]["note"]
    assert "irrigation pump (v2:irrigation_pump)" in note


# last: it adds a made-up v2 catalogue entry to the module's shared context
def test_v2_datasets_enter_the_key_only_when_on(
    client: TestClient, site_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    orch, ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    from gisele.api.runner import aoi_of

    aoi = aoi_of(registry.get_site(site_id))
    cat = orch.catalogue_digest(aoi)
    on, off = RunParams(), RunParams(productive_v2="off")
    k_on, k_off = orch.run_key(aoi, on, cat), orch.run_key(aoi, off, cat)
    assert k_on != k_off
    # the wiring's version moves the keys with v2 on, never "off"
    from gisele.api import productive_wiring

    monkeypatch.setattr(productive_wiring, "WIRING_VERSION", "test")
    assert orch.run_key(aoi, off, cat) == k_off
    assert orch.run_key(aoi, on, cat) != k_on
    monkeypatch.undo()
    assert orch.run_key(aoi, on, cat) == k_on
    from gisele.api.productive_v2 import v2_catalogue

    v2cat = v2_catalogue(ctx)
    for ds in sorted(PRODUCTIVE_V2_DATASETS)[:1]:
        v2cat.add(
            CatalogueEntry(
                dataset_id=ds,
                version="test-wiring",
                iso3=aoi.iso3,
                mode=Mode.MIRROR,
                uri=f"test://{ds}",
                format="parquet",
                licence="CC-BY-4.0",
                attribution="test",
            )
        )
    assert orch.catalogue_digest(aoi) == cat  # the shared snapshot never sees v2
    assert orch.run_key(aoi, off, cat) == k_off  # off: today's key
    assert orch.run_key(aoi, on, cat) != k_on  # on: v2's data are in the key
