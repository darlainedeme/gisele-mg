"""The community's demand by class and end use conserves the stored loads to the bit,
never fails a run, reads the facility records and serves the release view."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow.compute as pc
import pytest
from fastapi.testclient import TestClient

from gisele.api import demand_breakdown as db
from gisele.api import demand_day as dd
from gisele.api.household_types import BASKETS, COOLING
from gisele.api.runner import RunParams, _draws, _load_8760, _profile_8760
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.block4.productive import run_productive
from gisele.core.canonical import canonical_json
from gisele.core.pins import Pin
from gisele.data.storage import NotFound, StoreError
from tests.core.test_block3 import OFFER, _archetypes, _village
from tests.core.test_block3_cooking import ON, _persons
from tests.core.test_block4 import _inputs
from tests.fixtures import example
from tests.fixtures.golden import client_on

BUNDLES = ("low", "central", "high")
# a heavy case: full electric cooking at the subsidised preset
HEAVY = {
    **ON,
    "block3.ecooking_case": "full_electric_mixed",
    "block3.ecooking_takeup_preset": "subsidised_epc",
}
FACILITIES_ON = {"block3.all_public_facilities": True}
CASES: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "default": ({}, {}),
    "cooking, everyone from year 3": ({**ON, "block3.everyone_connects_from_year": 3}, {}),
    "cooking, income lag": (ON, {}),
    "heavy cooking": (HEAVY, {}),
    # finding 8: the household entrepreneurs on (lever 2 at 5%)
    "entrepreneurs": ({}, {"block4.lever2_share": 0.05}),
    "all public facilities": (FACILITIES_ON, {}),
}


def _demand(assumptions: dict[str, Any], *, archetypes: bool = True, n: int = 24) -> Any:
    return run_demand(
        DemandInputs(
            site_id="s",
            aoi_hash="h",
            buildings=_village(n),
            offer=OFFER,
            draws=8,
            bundles=BUNDLES,
            archetypes=_archetypes() if archetypes else None,
            assumptions=assumptions,
            income_monthly={b: {"b0000": 20.0} for b in BUNDLES} if assumptions == ON else None,
            persons_per_household=_persons(),
            pins=(Pin(kind="school", count=2, source="synthetic field visit"),),
        )
    )


def _write(demand: Any, block4: dict[str, Any]) -> dict[str, Any]:
    """Both writers as the runner calls them, around loads they leave unchanged."""
    old = (canonical_json(demand), _profile_8760(demand), _draws(demand))
    files3 = db.write_demand(demand)
    assert old == (canonical_json(demand), _profile_8760(demand), _draws(demand))
    productive = run_productive(_inputs(assumptions=block4))
    # a seasonal business, its annual energy kept, as the real writer does
    productive.seasonal = [
        {
            "day": {y: d * 0.2 for y, d in productive.hourly.items()},
            "factors": np.array([0.5] * 6 + [1.5] * 6),
        }
    ]
    state = SimpleNamespace(
        params=RunParams(),
        results={"block3": SimpleNamespace(files={"profile_8760.parquet": old[1]})},
    )
    before = canonical_json(productive)
    load = _load_8760(state, productive)
    output = json.loads(old[0])
    rows = output["bundles"]["central"]["buildings"]
    where = {r["id"]: (34.7 + i * 0.0005, -24.0) for i, r in enumerate(rows)}
    files4 = db.write_community(
        productive,
        load,
        old[1],
        files3[db.END_USE_FILE],
        files3.get(db.SHAPES_FILE),
        output,
        where,
    )
    assert before == canonical_json(productive)
    assert load == _load_8760(state, productive)
    return {
        "demand": demand,
        "output": old[0],
        "profile": old[1],
        "files3": files3,
        "files4": files4,
        "load": load,
        "productive": productive,
    }


@pytest.fixture(scope="module", params=list(CASES))
def report(request: pytest.FixtureRequest) -> dict[str, Any]:
    b3, b4 = CASES[request.param]
    return {"case": request.param, **_write(_demand(b3), b4)}


def _stored(r: dict[str, Any]) -> db.Stored:
    summary = json.loads(r["files4"][db.SUMMARY_FILE])
    return db.Stored(
        r["profile"],
        r["load"],
        json.loads(r["files3"][db.END_USE_FILE]),
        r["files3"].get(db.SHAPES_FILE),
        summary["entrepreneurs_day_kw"],
    )


def _rows(t: Any, year: int, bundle: str | None = None) -> Any:
    mask = pc.equal(t["year"], year)
    if bundle is not None:
        mask = pc.and_(mask, pc.equal(t["bundle"], bundle))
    return t.filter(mask)


def test_every_hour_year_and_horizon_conserves_the_stored_load(report: dict[str, Any]) -> None:
    summary = json.loads(report["files4"][db.SUMMARY_FILE])
    assert summary["status"] == "available", summary
    assert set(summary["bundles"]) == set(BUNDLES)
    stored = _stored(report)
    profile, load = db.table(report["profile"]), db.table(report["load"])
    for bundle in BUNDLES:
        rows = summary["bundles"][bundle]["by_year"]
        for row in rows:
            y = row["year"]
            h = stored.hours(bundle, y)
            p, q = _rows(profile, y, bundle), _rows(load, y)
            total = db.array(p, "p50_kw") + db.array(q, "productive_kw")
            np.testing.assert_array_equal(h["total"], total)
            if bundle == "central":
                # the run's bundle: exactly the load Supply serves
                served = db.array(q, "residential_public_kw") + db.array(q, "productive_kw")
                np.testing.assert_array_equal(h["total"], served)
            for name in ("classes", "end_uses"):
                parts = np.stack(list(h[name].values()))
                assert np.isfinite(parts).all() and np.all(parts >= 0)
                np.testing.assert_array_equal(parts.sum(axis=0), total)
                np.testing.assert_array_equal(parts[::-1].sum(axis=0), total)
            np.testing.assert_array_equal(
                h["parts"][db.BUSINESSES] + h["parts"][db.ENTREPRENEURS],
                h["classes"][dd.PRODUCTIVE],
            )
            assert row["total_kwh"] == total.sum()
            for name in ("by_class_kwh", "by_end_use_kwh"):
                assert sum(row[name].values()) == row["total_kwh"]
            parts_sum = sum(row["productive_use_parts_kwh"].values())
            assert parts_sum == row["by_class_kwh"][dd.PRODUCTIVE]
        across = summary["bundles"][bundle]["across_years"]
        assert across["total_kwh"] == sum(r["total_kwh"] for r in rows)
        for name in ("by_class_kwh", "by_end_use_kwh"):
            assert sum(across[name].values()) == across["total_kwh"]


def test_cooking_keeps_its_stored_value_and_the_split_its_estimate(report: dict[str, Any]) -> None:
    stored = _stored(report)
    profile = db.table(report["profile"])
    for bundle in BUNDLES:
        h = stored.hours(bundle, 2)
        p = _rows(profile, 2, bundle)
        if "p50_cooking_kw" in p.column_names:
            np.testing.assert_array_equal(h["classes"][db.COOKING], db.array(p, "p50_cooking_kw"))
        else:
            assert not h["classes"][db.COOKING].any()
        # the households' end uses add up to the households and follow the estimate's shares
        uses = sum(h["end_uses"][k] for k in db.HOUSEHOLD_USES)
        np.testing.assert_array_equal(uses, h["classes"][db.HOUSEHOLDS])
        est = stored.estimates(bundle, 2)
        k = db.HOUSEHOLD_USES.index("lighting")
        on = est[k] > 0
        share = h["end_uses"]["lighting"][on] / h["classes"][db.HOUSEHOLDS][on]
        np.testing.assert_allclose(share, (est[k] / sum(est))[on], rtol=1e-5)
        assert not h["end_uses"][db.UNALLOCATED].any()


@pytest.mark.parametrize("ratio", [1.0, 2.0, 50.0])
def test_heavy_cooking_against_the_rest_never_fails_the_split(ratio: float) -> None:
    """Finding 1: the float32 rounding of a large cooking load broke the old check; the check
    now allows each stored value its own float32 spacing."""
    rng = np.random.default_rng(13)
    rest = rng.lognormal(1, 2, db.HOURS)
    res64, pub64, cook64 = rest * 0.7, rest * 0.3, rest * ratio

    def f32(x: np.ndarray) -> np.ndarray:
        return x.astype(np.float32).astype(np.float64)

    p50, res, cook = f32(res64 + pub64 + cook64), f32(res64), f32(cook64)
    prod = f32(rng.lognormal(0, 2, db.HOURS))
    est = list(rng.dirichlet(np.ones(len(db.HOUSEHOLD_USES)), db.HOURS).T)
    h = db.split(p50, res, cook, prod, np.zeros(db.HOURS), est)
    np.testing.assert_array_equal(h["classes"][db.COOKING], cook)
    for name in ("classes", "end_uses"):
        np.testing.assert_array_equal(sum(h[name].values()), p50 + prod)


def test_the_heavy_cooking_run_stores_its_breakdown(report: dict[str, Any]) -> None:
    """The heavy case: cooking well over the rest of the load in many hours, and the
    breakdown is stored."""
    if report["case"] != "heavy cooking":
        pytest.skip("the heavy cooking case")
    p = db.table(report["profile"])
    cook = db.array(p, "p50_cooking_kw")
    assert (cook > 2 * (db.array(p, "p50_kw") - cook)).any()
    assert json.loads(report["files4"][db.SUMMARY_FILE])["status"] == "available"


def test_a_reporting_failure_is_stored_with_its_reason_never_raised() -> None:
    ones, zeros = np.ones(24), np.zeros(24)
    with pytest.raises(ValueError, match="reconcile"):
        db.split(ones, ones * 2, zeros, zeros, zeros, [ones])

    def broken() -> dict[str, bytes]:
        raise ValueError("demand components do not reconcile to the stored load")

    got = json.loads(db.guarded(db.SUMMARY_FILE, broken)[db.SUMMARY_FILE])
    assert got["status"] == "not_stored" and "reconcile" in got["reason"]
    # block 4 passes block 3's own failure on rather than computing
    files = db.write_community(None, b"", b"", db.encode(db.not_stored("no basis")), None, {}, {})
    assert json.loads(files[db.SUMMARY_FILE]) == db.not_stored("no basis")
    assert not db.partition(zeros, [zeros], db.quantum(zeros))[0].any()


def test_hours_of_use_weigh_the_split_and_cooling_keeps_to_its_months() -> None:
    """Finding 7: weighed by RAMP's hours of use, tier 5's home is no longer 83% appliances,
    and cooling has its share only in its regime's cooling months."""
    for tier, basket in BASKETS.items():
        for name, _, _ in basket:
            assert 0 < db.typical_hours(tier, name) <= 24
        for name, _, _ in COOLING[tier]:
            assert name in db.COOLING_SHARE[tier]
    assert db.fridge_hours() == pytest.approx(12.3266, abs=1e-4)
    months, record = db.level_shares(500.0, "OM")
    june, january = months[5], months[0]
    assert june["cooling"] == 0 and january["cooling"] > 0
    total = 240 + 1036.857 + 1725.73 + 500
    assert june["appliances"] == pytest.approx(1036.857 / total, abs=1e-4)
    assert june["refrigeration"] == pytest.approx(1725.73 / total, abs=1e-4)
    assert june["lighting"] == pytest.approx(240 / total, abs=1e-4)
    assert all(sum(m.values()) == pytest.approx(1.0) for m in months)
    iron = next(r for r in record if r["appliance"] == "iron")
    assert iron["hours_day"] == pytest.approx(0.5 * 2 / 7, abs=1e-4)
    fan = next(r for r in record if r["appliance"] == "fan")
    assert fan["months"] == [1, 2, 3, 10, 11, 12] and fan["hours_day"]["12"] == 5.0
    # no cooling regime, no cooling; all year, every month cools
    assert all(m["cooling"] == 0 for m in db.level_shares(500.0, "NC")[0])
    assert all(m["cooling"] > 0 for m in db.level_shares(500.0, "AY")[0])
    assert db.level_shares(25.0, "AY")[0][0] == db.level_shares(25.0, "NC")[0][0]


def test_placeholder_shapes_leave_the_households_unallocated_and_say_why() -> None:
    r = _write(_demand({}, archetypes=False, n=12), {})
    basis = json.loads(r["files3"][db.END_USE_FILE])
    assert basis["allocated"] is False and basis["unallocated_reason"] == db.PLACEHOLDER_REASON
    h = _stored(r).hours("central", 1)
    np.testing.assert_array_equal(h["end_uses"][db.UNALLOCATED], h["classes"][db.HOUSEHOLDS])
    summary = json.loads(r["files4"][db.SUMMARY_FILE])
    assert summary["end_use_estimate"]["unallocated_reason"] == db.PLACEHOLDER_REASON


def test_entrepreneurs_on_are_their_own_part_of_productive_use(report: dict[str, Any]) -> None:
    """Finding 8: with lever 2 on, the household entrepreneurs carry load, counted once."""
    if report["case"] != "entrepreneurs":
        pytest.skip("the entrepreneurs case")
    summary = json.loads(report["files4"][db.SUMMARY_FILE])
    year5 = summary["bundles"]["central"]["by_year"][4]
    parts = year5["productive_use_parts_kwh"]
    assert parts[db.ENTREPRENEURS] > 0 and parts[db.BUSINESSES] > 0
    day = report["productive"].hourly_by_group["5"]["household businesses"]
    assert parts[db.ENTREPRENEURS] == pytest.approx(365 * float(np.sum(day)), rel=1e-9)
    assert parts[db.BUSINESSES] + parts[db.ENTREPRENEURS] == year5["by_class_kwh"][dd.PRODUCTIVE]


def test_facility_years_read_item_6s_records_on_their_unrounded_shapes(
    report: dict[str, Any],
) -> None:
    """The demand step owns the facility records; the breakdown keeps only the shapes they name, and
    a facility's year is the public load's own arithmetic."""
    demand = report["demand"]
    if report["case"] != "all public facilities":
        assert not demand.facility_loads and db.FACILITY_SHAPES_FILE not in report["files3"]
        return
    assert demand.facility_loads
    assert set(demand.facility_shapes) == {r.profile for r in demand.facility_loads}
    shapes = report["files3"][db.FACILITY_SHAPES_FILE]
    total = np.zeros(db.HOURS)
    for r in demand.facility_loads:
        hours = db.facility_hours(r.model_dump(mode="json"), shapes)
        np.testing.assert_array_equal(hours, r.kwh_day * 365.0 * demand.facility_shapes[r.profile])
        total += hours
    np.testing.assert_allclose(total, demand.series["central"]["public"], rtol=1e-12, atol=1e-12)


def test_the_surface_conserves_each_class_and_counts_its_customers(report: dict[str, Any]) -> None:
    basis = json.loads(report["files4"][db.SURFACE_FILE])
    summary = json.loads(report["files4"][db.SUMMARY_FILE])
    assert basis["cells"] and basis["cell_m"] == 100 and basis["tag"] == "proxy"
    assert all(c["customers"] >= c["homes"] for c in basis["cells"])
    assert "building_id" not in report["files4"][db.SURFACE_FILE].decode()
    for bundle in BUNDLES:
        for row in summary["bundles"][bundle]["by_year"][:3]:
            geo = db.surface(basis, summary, bundle, row["year"], protect=False)
            cells = [f["properties"] for f in geo["features"]]
            assert not any(c["few_buildings"] for c in cells)
            for k in db.CLASSES:
                got = sum(c["by_class_kwh"][k] for c in cells) + geo["unlocated"]["by_class_kwh"][k]
                assert got == row["by_class_kwh"][k]
            # the school pins have no place
            assert geo["unlocated"]["by_class_kwh"][db.PUBLIC] > 0


def test_the_release_view_blanks_squares_of_few_homes() -> None:
    """Finding 4: from the release a square with fewer than 3 homes (or, with none, fewer than 3
    customers) shows no figures, and the guard holds back the smallest others until the hidden
    squares hold 3."""
    zero = dict.fromkeys(db.SURFACE_KEYS, 0.0)
    shape = [(1, 1, db.HOUSEHOLDS, 1.0), (5, 5, db.HOUSEHOLDS, 5.0), (3, 3, db.HOUSEHOLDS, 3.0)]
    shape.append((4, 0, db.PUBLIC, 4.0))
    cells = [
        {
            "cell": [n, 0],
            "bounds": [0, 0, 1, 1],
            "customers": c,
            "homes": h,
            "weights": {"b": {**zero, k: w}},
        }
        for n, (c, h, k, w) in enumerate(shape)
    ]
    loose = {"customers": 0, "homes": 0, "weights": {"b": dict(zero)}}
    basis = {"cells": cells, "unlocated": loose, "cell_m": 100, "tag": "proxy"}
    classes = {db.HOUSEHOLDS: 9.0, db.COOKING: 0.0, db.PUBLIC: 4.0, dd.PRODUCTIVE: 0.0}
    parts = dict.fromkeys(db.PRODUCTIVE_PARTS, 0.0)
    uses = {**dict.fromkeys(db.HOUSEHOLD_USES, 0.0), "lighting": 1.0}
    figures = db.figures(13.0, classes, parts, uses)
    summary = {"bundles": {"b": {"by_year": [{"year": 1, **figures}]}}}
    shown = db.surface(basis, summary, "b", 1, protect=False)["features"]
    assert [f["properties"]["few_buildings"] for f in shown] == [False] * 4
    props = [f["properties"] for f in db.surface(basis, summary, "b", 1, protect=True)["features"]]
    assert [p["why"] for p in props] == ["few", None, "held", None]
    assert all(p["total_kwh"] is None for p in props if p["few_buildings"])
    assert props[1]["by_class_kwh"][db.HOUSEHOLDS] == pytest.approx(5.0)
    assert props[3]["by_class_kwh"][db.PUBLIC] == pytest.approx(4.0)


def test_served_words_carry_the_tag_names_and_no_storage_terms(report: dict[str, Any]) -> None:
    """Finding 9: tags as the page reads them, and no storage format in served text."""
    basis = json.loads(report["files3"][db.END_USE_FILE])
    summary = json.loads(report["files4"][db.SUMMARY_FILE])
    assert basis["tag"] == summary["end_use_estimate"]["tag"] == "proxy"
    for text in (report["files3"][db.END_USE_FILE], report["files4"][db.SUMMARY_FILE]):
        words = text.decode()
        for term in ("float32", "float64", "P50", "block 3", "block 4", "base tier"):
            assert term not in words
    for r in report["demand"].facility_loads:
        assert r.tag.value in ("default", "proxy", "user")


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return client_on(
        tmp_path_factory.mktemp("breakdown_data"), tmp_path_factory.mktemp("breakdown_home")
    )


def _serve(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, r: dict[str, Any]
) -> dict[tuple[str, ...], bytes]:
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]
    stored: dict[tuple[str, ...], bytes] = {("block3", k): v for k, v in r["files3"].items()}
    stored |= {("block4", k): v for k, v in r["files4"].items()}
    stored[("block3", "output.json")] = r["output"]
    stored[("block3", "profile_8760.parquet")] = r["profile"]
    stored[("block4", "load_8760.parquet")] = r["load"]

    def read(run: str, *parts: str) -> bytes:
        if parts not in stored:
            raise NotFound("absent")
        return stored[parts]

    monkeypatch.setattr(orch, "read", read)
    monkeypatch.setattr(registry, "get_run", lambda _: {"params": {}})
    return stored


def test_one_prefix_serves_every_view_for_any_bundle(
    client: TestClient, report: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 3: the day, the years, the hours, the map and the facilities under one prefix,
    with one set of classes, for any bundle as the day serves; finding 6: the day and the
    facilities' days by default, a year's hours on request."""
    if report["case"] != "all public facilities":
        pytest.skip("one case serves every route")
    stored = _serve(client, monkeypatch, report)
    before = dict(stored)
    day = client.get("/api/runs/r/demand/day").json()
    assert day["version"] == dd.VERSION == 2 and day["breakdown"]["status"] == "available"
    for key in ("year1", "year5"):
        parts = day["breakdown"]["productive_use_parts"][key]
        assert set(parts) == set(db.PRODUCTIVE_PARTS)
        assert set(day["breakdown"]["end_uses"][key]) == set(db.END_USES)
        if dd.PRODUCTIVE in day["years"][key]:
            got = np.add(parts[db.BUSINESSES], parts[db.ENTREPRENEURS])
            np.testing.assert_allclose(got, day["years"][key][dd.PRODUCTIVE], atol=2e-6)
    n_years = len(_stored(report).years("central"))
    for bundle in BUNDLES:
        years = client.get("/api/runs/r/demand/years", params={"bundle": bundle}).json()
        assert years["status"] == "available" and years["classes"] == list(db.CLASSES)
        assert len(years["by_year"]) == n_years
        got = client.get("/api/runs/r/demand/hours", params={"bundle": bundle, "year": 5}).json()
        assert len(got["total_kw"]) == db.HOURS and set(got["by_class_kw"]) == set(db.CLASSES)
        summed = np.sum(list(got["by_class_kw"].values()), axis=0)
        np.testing.assert_array_equal(summed, got["total_kw"])
        uses = client.get(
            "/api/runs/r/demand/hours", params={"bundle": bundle, "year": 5, "view": "end_uses"}
        ).json()
        assert set(uses["by_end_use_kw"]) == set(db.END_USES) and "by_class_kw" not in uses
        geo = client.get("/api/runs/r/demand/surface", params={"bundle": bundle, "year": 5})
        assert geo.json()["features"]
    assert client.get("/api/runs/r/demand/hours", params={"year": 0}).status_code == 422
    assert (
        client.get("/api/runs/r/demand/hours", params={"year": 1, "view": "x"}).status_code == 422
    )
    assert client.get("/api/runs/r/demand/years", params={"bundle": "x"}).status_code == 422
    assert client.get("/api/runs/r/demand/surface", params={"year": 99}).status_code == 422
    facilities = client.get("/api/runs/r/demand/facilities").json()["facilities"]
    assert facilities and all(len(f["daily_kw"]) == 24 and "hourly_kw" not in f for f in facilities)
    one = client.get(f"/api/runs/r/demand/facilities/{facilities[0]['id']}/hours").json()
    assert len(one["hourly_kw"]) == db.HOURS
    assert one["annual_kwh"] == pytest.approx(facilities[0]["kwh_day"] * 365, rel=1e-9)
    assert client.get("/api/runs/r/demand/facilities/nowhere/hours").status_code == 404
    assert stored == before
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    monkeypatch.setattr(orch, "read", lambda *a: (_ for _ in ()).throw(StoreError("down")))
    assert client.get("/api/runs/r/demand/years").status_code == 503


def test_the_release_view_serves_no_building_id_for_a_facility(
    client: TestClient, report: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Finding 4: from the release the facility routes name no building of the twin, and the
    squares apply the few-homes rule."""
    if report["case"] != "all public facilities":
        pytest.skip("the facilities case")
    _serve(client, monkeypatch, report)
    granular = client.get("/api/runs/r/demand/facilities").json()["facilities"]
    assert any(f.get("building_id") for f in granular)
    assert not any(
        f["properties"]["few_buildings"]
        for f in client.get("/api/runs/r/demand/surface").json()["features"]
    )
    monkeypatch.setenv("GISELE_VIEW", "release")
    released = client.get("/api/runs/r/demand/facilities").json()["facilities"]
    assert all("building_id" not in f for f in released)
    assert [f["id"] for f in released] == [f"facility-{n}" for n in range(1, len(released) + 1)]
    hours = client.get("/api/runs/r/demand/facilities/facility-1/hours").json()
    assert len(hours["hourly_kw"]) == db.HOURS
    geo = client.get("/api/runs/r/demand/surface").json()
    assert geo["rule"] == db.RELEASE_RULE
    assert any(f["properties"]["few_buildings"] for f in geo["features"])


def test_the_classes_route_and_the_facility_route_agree(
    client: TestClient, report: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each facility says where its hourly shape comes from, never measured, the same in
    `/demand/facilities` and `/demand/classes`, and the classes answer gives each service level's
    basket from the run's end-use file. Nothing stored moves."""
    if report["case"] != "all public facilities":
        pytest.skip("the facilities case")
    stored = _serve(client, monkeypatch, report)
    before = dict(stored)
    facilities = client.get("/api/runs/r/demand/facilities").json()["facilities"]
    assert facilities
    for f in facilities:
        assert f["shape_source"]["measured"] is False
        assert f["shape_source"]["source"] == f["profile_source"]
        assert f["shape_source"]["words"]
    out = client.get("/api/runs/r/demand/classes").json()
    pub = out["public"]["facilities"]
    assert [f["id"] for f in pub] == [f["id"] for f in facilities]
    assert [f["kwh_day"] for f in pub] == [f["kwh_day"] for f in facilities]
    assert [f["shape_source"] for f in pub] == [f["shape_source"] for f in facilities]
    assert [f["day_kw"] for f in pub] == [f["daily_kw"] for f in facilities]
    basket = json.loads(report["files3"][db.END_USE_FILE])
    levels = out["households"]["levels"]
    assert [lv["level"] for lv in levels] == list(basket["levels"])
    for lv in levels:
        got = [(a["appliance"], a["units"], a["hours_day"]) for a in lv["appliances"]]
        want = [
            (a["appliance"], a["units"], a["hours_day"]) for a in basket["appliances"][lv["level"]]
        ]
        assert got == want
    assert stored == before


def test_item_6_off_says_the_facility_days_are_not_kept(
    client: TestClient, report: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    if report["case"] != "default":
        pytest.skip("the default case")
    _serve(client, monkeypatch, report)
    got = client.get("/api/runs/r/demand/facilities").json()
    assert got == db.not_stored(db.FACILITIES_NOT_STORED)


def test_an_older_run_is_not_stored_and_its_payloads_unchanged(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run with no breakdown of its own, here one that stored its affordability step alone:
    every new route says so, and the stored payloads of both lenses stay byte for byte."""
    stored = {
        (f"affordability@{lens}", "output.json"): example.raw(f"blocks/affordability@{lens}")
        for lens in ("planner", "investor")
    }
    before = dict(stored)
    orch, _, registry = client.app.state.services()  # type: ignore[attr-defined]

    def read(run: str, *parts: str) -> bytes:
        if parts not in stored:
            raise NotFound("absent")
        return stored[parts]

    monkeypatch.setattr(orch, "read", read)
    monkeypatch.setattr(registry, "get_run", lambda _: {"params": {}})
    for route in ("years", "hours?year=1", "surface", "facilities"):
        assert client.get(f"/api/runs/r/demand/{route}").json()["status"] == "not_stored"
    for lens, subsidy in (("planner", 320.59), ("investor", 1561.06)):
        after = client.get(f"/api/runs/r/blocks/affordability@{lens}").json()
        assert after["at_affordable"]["gap"]["subsidy"]["pv_per_connection_usd"] == subsidy
    assert stored == before
