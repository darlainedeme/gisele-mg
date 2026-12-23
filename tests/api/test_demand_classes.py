"""Each customer class's appliances in one answer: the document over fixed inputs and the package
tables, and the routes over a real synthetic run. Read-only: the routes write nothing."""

from __future__ import annotations

import json
from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api import demand_classes as dc
from gisele.api import productive_v2 as pv2
from gisele.api.app import create_app
from gisele.data import adapters
from gisele.data.adapters import MEMO
from tests.fixtures import example, synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)

END_USES = {
    "levels": ["25 W", "50 W"],
    "appliances": {
        "25 W": [
            {
                "appliance": "lamp",
                "units": 3,
                "rated_w": 3,
                "end_use": "lighting",
                "hours_day": 4,
                "months": None,
            }
        ],
        "50 W": [
            {
                "appliance": "radio",
                "units": 1,
                "rated_w": 5,
                "end_use": "media",
                "hours_day": 3,
                "months": [1, 2, 3],
            }
        ],
    },
    "basket_source": "a basket source",
    "method": "a method",
    "tag": "proxy",
}

BLOCK3 = {
    "bundles": {
        "central": {
            "level_shares": {"25 W": 0.6, "50 W": 0.4},
            "daily_by_class_kw": {
                "year1": {"households, 25 W": [0.1] * 24},
                "year5": {
                    "households, 25 W": [0.2] * 24,
                    "households, 50 W": [0.3] * 24,
                    "public, school": [0.25] * 16 + [0.0] * 8,
                },
            },
            "public_facilities": 1,
            "listed_facilities": [
                {
                    "id": "f1",
                    "kind": "school",
                    "name": "A school",
                    "kwh_day": 4.0,
                    "basis": "placeholder per school",
                    "source": "a list",
                    "tag": "default",
                }
            ],
            "public_kwh_day": {"note": "placeholder facility energies", "value": 4.0},
        }
    },
    "load_shapes": {
        "levels": {"25 W": "HH_OM_F3_T1", "50 W": "HH_OM_F3_T2"},
        "facilities": {"school/medium": "SCH_T1"},
        "source": "ramp-archetypes@1.0.0",
        "licence": "CC-BY-4.0",
    },
}

BLOCK4 = {
    "loads": [
        {"type_id": "retail_shop", "status": "existing"},
        {"type_id": "retail_shop", "status": "existing"},
        {"type_id": "milling", "status": "candidate_v2"},
    ],
    "calibration": {"types": {"retail_shop": {"daily_kwh_calibrated": 0.5}}},
}


def _row(kind: str, key: str, units: int | None) -> dict[str, Any]:
    return {"id": f"{kind}:{key}", "key": key, "name": key, "kind": kind, "units": units}


CASES = {
    "kwh_by_activity": {
        "1": [_row("found", "shop", 2)],
        "5": [
            _row("found", "shop", 2),
            _row("candidate", "hammer_mill", 1),
            _row("candidate", "not_an_activity", 1),
            _row("entrepreneurs", "new_entrepreneurs", 10),
        ],
    }
}

RECORDS = [
    {
        "id": "facility-1",
        "kind": "school",
        "label": "A school",
        "kwh_day": 4.0,
        "daily_kw": [0.1] * 24,
        "profile": "SCH_T1",
        "profile_source": "RAMP archetypes, Stevanato 2026 (ramp-archetypes@1.0.0)",
        "profile_url": "https://example/ramp",
        "energy_basis": "placeholder per school",
        "energy_source": "a source",
        "source": "a list",
        "tag": "default",
    },
    {
        "id": "facility-2",
        "kind": "market",
        "label": "A market",
        "kwh_day": 2.0,
        "daily_kw": [0.05] * 24,
        "profile": "REopt:FlatLoad_16_7",
        "profile_source": "REopt.jl v0.19.0, FlatLoad_16_7 operating schedule (Apache-2.0)",
        "profile_url": "https://example/reopt",
        "energy_basis": "placeholder per market",
        "source": "a list",
        "tag": "default",
    },
]


@pytest.fixture(scope="module")
def tables() -> tuple[Any, str]:
    cat, _, _ = pv2.tables(None)
    v0, _ = pv2._table_text(None, adapters.PRODUCTIVE_TYPES)
    return cat, v0


def _doc(tables: tuple[Any, str], **kw: Any) -> dict[str, Any]:
    cat, v0 = tables
    args: dict[str, Any] = {
        "end_uses": END_USES,
        "block3": BLOCK3,
        "block4": BLOCK4,
        "cases": CASES,
        "cat": cat,
        "v0_csv": v0,
        "small_shares": {"retail_shop": 0.6, "tailoring": 0.4},
        "facility_records": RECORDS,
    }
    args.update(kw)
    return dc.document(**args)


def test_households_give_each_appliance_and_say_what_is_not_held(tables: Any) -> None:
    h = _doc(tables)["households"]
    assert h["held"] is True and h["source"] == "a basket source"
    by = {lv["level"]: lv for lv in h["levels"]}
    lamp = by["25 W"]["appliances"][0]
    assert (lamp["appliance"], lamp["units"], lamp["rated_w"], lamp["hours_day"]) == (
        "lamp",
        3,
        3,
        4,
    )
    assert lamp["months"] == "not held"
    assert lamp["time_of_day"] is None and lamp["time_of_day_note"].startswith("not held")
    assert by["50 W"]["appliances"][0]["months"] == [1, 2, 3]
    assert by["25 W"]["share_of_households"] == 0.6
    assert by["50 W"]["day_kw"] == [0.3] * 24
    assert by["25 W"]["shape"] == "HH_OM_F3_T1"
    assert h["shape_source"]["measured"] is False
    assert h["shape_source"]["source"] == "ramp-archetypes@1.0.0"


def test_a_year_without_a_kept_day_says_which_years_are_kept(tables: Any) -> None:
    out = _doc(tables, year=3)
    assert out["days_held_for"] == [1, 5]
    level = out["households"]["levels"][0]
    assert level["day_kw"] is None
    assert "year 1 and year 5" in level["day_note"]
    # year 1 holds the 25 W level's day but not the 50 W level's
    by = {lv["level"]: lv for lv in _doc(tables, year=1)["households"]["levels"]}
    assert by["25 W"]["day_kw"] == [0.1] * 24
    assert by["50 W"]["day_kw"] is None and by["50 W"]["day_note"].startswith("not held")


def test_productive_rows_follow_the_years_activities(tables: Any) -> None:
    acts = _doc(tables)["productive"]["activities"]
    assert [(a["kind"], a["activity"]) for a in acts] == [
        ("found", "shop"),
        ("candidate", "hammer_mill"),
        ("candidate", "not_an_activity"),
        ("entrepreneurs", "new_entrepreneurs"),
    ]
    found, mill, unknown, homes = acts
    shop = found["types"][0]
    assert shop["type"] == "retail_shop" and "freezer" in shop["appliances"]
    assert shop["time_of_day"] == "07-21" and len(shop["day_shape"]) == 24
    assert shop["daily_kwh_in_run"] == 0.5 and "calibration" in shop["daily_kwh_note"]
    assert mill["parameters"]["rated_kw"]["central"] == 7.5
    assert mill["parameters"]["rated_kw"]["source"].startswith("HB22")
    assert mill["time_of_day"] and len(mill["day_shape"]) == 24
    assert "not measured" in mill["day_shape_note"]
    assert unknown["note"].startswith("not held")
    assert [t["type"] for t in homes["small_types"]] == ["retail_shop", "tailoring"]
    assert homes["small_types"][1]["share"] == 0.4
    assert homes["small_types"][1]["daily_kwh_note"].startswith("the type table's value")


def test_a_run_without_its_activity_list_says_so(tables: Any) -> None:
    p = _doc(tables, cases=None)["productive"]
    assert p["held"] is False and p["note"].startswith("not held")
    assert _doc(tables, end_uses=None)["households"]["note"].startswith("not held")


def test_public_facilities_carry_energy_basis_and_where_the_shape_comes_from(
    tables: Any,
) -> None:
    pub = _doc(tables)["public"]
    assert pub["line"] == dc.PUBLIC_LINE
    school, market = pub["facilities"]
    assert school["appliances"] == dc.PUBLIC_APPLIANCES_NOT_HELD
    assert school["basis"] == "placeholder per school" and school["source"] == "a source"
    assert school["shape_source"]["words"] == dc.SHAPE_BORROWED
    assert "assumed operating schedule" in market["shape_source"]["words"]
    assert market["source"] == "a list"  # no energy source: the record's own source
    for f in (school, market):
        assert f["shape_source"]["measured"] is False and f["day_kw"]


def test_without_facility_records_each_kind_gives_its_day_and_shapes(tables: Any) -> None:
    """The default path (each facility's record is kept only with its switch on): the listed
    facilities with their energy, and each kind's day with where its shape comes from."""
    pub = _doc(tables, facility_records=None)["public"]
    (f,) = pub["facilities"]
    assert f["kind"] == "school" and f["kwh_day"] == 4.0 and f["day_kw"] is None
    assert f["day_note"].startswith("not held per facility")
    assert f["shape_source"]["profile"] == "SCH_T1"
    assert f["shape_source"]["source"] == "ramp-archetypes@1.0.0"
    (school,) = pub["kinds"]
    assert school["kind"] == "school" and school["kwh_day"] == 4.0
    assert school["day_kw"] == [0.25] * 16 + [0.0] * 8
    assert [s["shape_source"]["words"] for s in school["shapes"]] == [dc.SHAPE_BORROWED]
    assert pub["count"] == 1 and pub["facilities_note"] is None
    # year 3: the kinds' days are kept for years 1 and 5 only, and the answer says so
    (k3,) = _doc(tables, facility_records=None, year=3)["public"]["kinds"]
    assert k3["day_kw"] is None and "year 1 and year 5" in k3["day_note"]


def test_a_placeholder_kind_names_no_published_source(tables: Any) -> None:
    """A run with admin and religious buildings on block 3's placeholder days, health
    on two RAMP archetypes by class, and more public buildings than listed ones."""
    block3 = json.loads(json.dumps(BLOCK3))
    central = block3["bundles"]["central"]
    central["daily_by_class_kw"]["year5"].update(
        {"public, admin": [1.0] * 24, "public, health": [0.5] * 24}
    )
    central["public_facilities"] = 5
    central["listed_facilities"].append(
        {"id": "h1", "kind": "health", "name": "A post", "kwh_day": 1.9, "basis": "a class"}
    )
    central["listed_facilities"].append(
        {
            "id": "h2",
            "kind": "health",
            "name": "A centre",
            "kwh_day": 8.334,
            "basis": "Centro de Saúde Rural II, 8.334 kWh/day, medium confidence",
        }
    )
    block3["load_shapes"]["facilities"] = {
        "admin/small": "placeholder:admin",
        "health: Posto de Saúde": "HF_T1",
        "health: Centro de Saúde Rural II": "HF_T2",
        "school/medium": "SCH_T1",
    }
    pub = _doc(tables, block3=block3, facility_records=None)["public"]
    kinds = {k["kind"]: k for k in pub["kinds"]}
    assert set(kinds) == {"admin", "health", "school"}
    (admin,) = kinds["admin"]["shapes"]
    assert admin["shape_source"]["words"] == dc.PLACEHOLDER_SHAPE
    assert admin["shape_source"]["source"] == dc.NO_PUBLISHED_SOURCE
    # A placeholder kind's shape reads "not yet sourced", tagged default
    assert "not yet sourced" in admin["shape_source"]["words"]
    assert "not yet sourced" in admin["shape_source"]["source"]
    assert admin["shape_source"]["tag"] == "default"
    assert {s["shape_source"]["tag"] for s in kinds["health"]["shapes"]} == {"proxy"}
    assert kinds["admin"]["kwh_day"] == 24.0
    assert [s["shape_source"]["profile"] for s in kinds["health"]["shapes"]] == ["HF_T1", "HF_T2"]
    post, centre = (f for f in pub["facilities"] if f["kind"] == "health")
    # a basis that names no class leaves the facility on its kind's shapes; one that opens
    # with its class takes that class's shape
    assert post["shape_source"]["words"] == "one of its kind's shapes"
    assert centre["shape_source"]["profile"] == "HF_T2"
    assert pub["count"] == 5 and pub["facilities_note"].startswith("3 of the 5 public buildings")


def test_every_appliance_without_a_time_of_day_says_why(tables: Any) -> None:
    out = _doc(tables)
    rows: list[dict[str, Any]] = [a for lv in out["households"]["levels"] for a in lv["appliances"]]
    for act in out["productive"]["activities"]:
        rows += act.get("types") or act.get("small_types") or []
        if act["kind"] == "candidate" and "parameters" in act:
            rows.append(act)
    assert rows
    for r in rows:
        assert r.get("time_of_day") or r.get("time_of_day_note"), r


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("classes_data"))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("classes_home"))
    return TestClient(app)


@pytest.fixture(scope="module")
def run_id(client: TestClient) -> str:
    r = client.post("/api/sites", json={"geometry": shapely.geometry.mapping(SITE), "name": "c"})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run"]["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    return rid


def test_the_route_reads_the_runs_files(client: TestClient, run_id: str) -> None:
    r = client.get(f"/api/runs/{run_id}/demand/classes")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["stored"] is True and out["year"] == 5
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    stored = json.loads(orch.read(run_id, "block3", "output.json"))
    shares = stored["bundles"]["central"]["level_shares"]
    if out["households"]["held"]:
        for lv in out["households"]["levels"]:
            assert lv["share_of_households"] == shares.get(lv["level"])
    assert out["public"]["line"] == dc.PUBLIC_LINE
    assert out["tables"]["catalogue"].startswith("productive use v2 catalogue")


def test_the_facility_route_carries_each_shape_source(client: TestClient, run_id: str) -> None:
    out = client.get(f"/api/runs/{run_id}/demand/facilities").json()
    if out.get("status") != "available":
        pytest.skip("the synthetic run keeps no facility record")
    for f in out["facilities"]:
        assert f["shape_source"]["measured"] is False
        assert f["shape_source"]["source"] == f["profile_source"]


def test_the_route_refuses_a_year_and_an_unknown_run(client: TestClient, run_id: str) -> None:
    base = client.get(f"/api/runs/{run_id}/demand/classes").json()
    bad = client.get(f"/api/runs/{run_id}/demand/classes?year=99")
    assert bad.status_code == (422 if base["productive"]["held"] else 200)
    assert client.get("/api/runs/r_nope/demand/classes").status_code == 404


def test_a_computed_day_fills_each_facility_and_the_kinds_rest(tables: Any) -> None:
    block3 = json.loads(json.dumps(BLOCK3))
    central = block3["bundles"]["central"]
    kind_day = central["daily_by_class_kw"]["year5"]["public, school"]
    listed = [f for f in central["listed_facilities"] if f["kind"] == "school"]
    assert listed
    own = [round(v * 0.25, 6) for v in kind_day]
    computed = {str(f["id"]): (own, "SCH_T1") for f in listed}
    pub = _doc(tables, block3=block3, facility_records=None, computed_days=computed)["public"]
    (school,) = (k for k in pub["kinds"] if k["kind"] == "school")
    mine = [f for f in pub["facilities"] if f["kind"] == "school"]
    for f in mine:
        assert f["day_kw"] == own and f["day_note"] is None
        assert f["day_basis"] == dc.FACILITY_DAY_BASIS
        assert f["shape_source"]["profile"] == "SCH_T1" and f["shape_source"]["tag"] == "proxy"
    summed = [sum(f["day_kw"][h] for f in mine) + school["others"]["day_kw"][h] for h in range(24)]
    assert summed == pytest.approx(kind_day, abs=1e-5)
    # without a computed day the answer says it is not held, as before
    plain = _doc(tables, block3=block3, facility_records=None)["public"]
    assert all(f["day_kw"] is None for f in plain["facilities"])
    assert all("others" not in k for k in plain["kinds"])


def test_facility_days_scale_each_shape_by_its_daily_energy() -> None:
    """Each facility's day holds its own kWh a day, on its own shape; with no archetype
    library, block 3's placeholder day, named as such."""
    bundle = {
        "listed_facilities": [
            {"id": "b1", "kind": "school", "kwh_day": 6.0},
            {"id": "b9", "kind": "school", "kwh_day": 2.0},
        ],
        "pinned_facilities": [{"id": "pin:1", "kind": "health", "kwh_day": 4.0}],
    }
    cols = {"id": ["b1", "b2"], "size_class": ["medium", "small"], "facility_class": [None, None]}
    out = dc.facility_days(bundle, cols, None, by_class=False)
    assert set(out) == {"b1", "pin:1"}  # b9 is not among block 2's buildings
    assert sum(out["b1"][0]) == pytest.approx(6.0, rel=1e-4)
    assert sum(out["pin:1"][0]) == pytest.approx(4.0, rel=1e-4)
    assert out["b1"][1] == "placeholder:school"


@pytest.fixture(scope="module")
def listed_run(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str]:
    """The synthetic village with Mozambique's official lists: listed facilities, so the
    route rebuilds their days."""
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("listed_data"), official=True)
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("listed_home"))
    )
    r = client.post("/api/sites", json={"geometry": shapely.geometry.mapping(SITE), "name": "l"})
    assert r.status_code == 200, r.text
    rid = str(r.json()["run"]["run_id"])
    wait_finished(client.app.state.services()[0], rid)  # type: ignore[attr-defined]
    return client, rid


def test_the_route_rebuilds_each_listed_facilitys_day_to_the_kinds_day(
    listed_run: tuple[TestClient, str],
) -> None:
    client, rid = listed_run
    pub = client.get(f"/api/runs/{rid}/demand/classes").json()["public"]
    with_day = [f for f in pub["facilities"] if f.get("day_kw") is not None]
    assert with_day, pub["facilities"]
    for f in with_day:
        assert sum(f["day_kw"]) == pytest.approx(float(f["kwh_day"]), rel=1e-3)
    for k in pub["kinds"]:
        if k["day_kw"] is None or "others" not in k:
            continue
        mine = [f for f in with_day if f["kind"] == k["kind"]]
        total = [sum(f["day_kw"][h] for f in mine) + k["others"]["day_kw"][h] for h in range(24)]
        # the rows add up to block 3's own day for the kind
        assert total == pytest.approx(k["day_kw"], abs=1e-4), k["kind"]


def _rows_add_up(pub: dict[str, Any]) -> int:
    """Returns how many kinds it summed."""
    with_day = [f for f in pub["facilities"] if f.get("day_kw") is not None]
    for f in with_day:
        assert sum(f["day_kw"]) == pytest.approx(float(f["kwh_day"]), rel=1e-3), f["id"]
        assert f["day_basis"] == dc.FACILITY_DAY_BASIS
    summed = 0
    for k in pub["kinds"]:
        if k["day_kw"] is None or "others" not in k:
            continue
        mine = [f for f in with_day if f["kind"] == k["kind"]]
        total = [sum(f["day_kw"][h] for f in mine) + k["others"]["day_kw"][h] for h in range(24)]
        assert total == pytest.approx(k["day_kw"], abs=1e-4), k["kind"]
        summed += 1
    return summed


def test_the_listed_days_use_the_shapes_the_run_read(listed_run: tuple[TestClient, str]) -> None:
    """Condition 1: each shape is the RAMP release block 3 recorded for the run, named in the
    row's shape source, and the rows add up."""
    client, rid = listed_run
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    recorded = json.loads(orch.read(rid, "block3", "output.json"))["load_shapes"]["source"]
    pub = client.get(f"/api/runs/{rid}/demand/classes").json()["public"]
    assert _rows_add_up(pub) >= 1
    for f in pub["facilities"]:
        if f.get("day_kw") is not None and f["shape_source"]["tag"] == "proxy":
            assert f["shape_source"]["source"] == recorded


def test_a_run_on_another_ramp_release_keeps_each_day_not_held(
    listed_run: tuple[TestClient, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A server reading a newer RAMP release than the run's never rebuilds the run's days
    on it: each facility's day says it is not held, and the kinds keep their own day."""
    from gisele.data import archetypes as ar

    client, rid = listed_run
    monkeypatch.setattr(ar.RAMP, "version", "a-newer-release")
    pub = client.get(f"/api/runs/{rid}/demand/classes").json()["public"]
    assert pub["facilities"]
    assert all(f["day_kw"] is None and f["day_note"] for f in pub["facilities"])
    assert all("others" not in k for k in pub["kinds"])


def test_the_shapes_library_follows_what_block_3_recorded() -> None:
    current = "ramp-archetypes@1"
    assert dc.shapes_library({"source": None}, current) == "placeholder"
    assert dc.shapes_library({"source": current}, current) == "ramp"
    assert dc.shapes_library({"source": "ramp-archetypes@0"}, current) is None
    assert dc.shapes_library({}, current) is None  # no record of its shapes: not held
    assert dc.shapes_library(None, current) is None


def test_a_run_with_no_listed_facility_keeps_the_kinds_day_alone(
    client: TestClient, run_id: str
) -> None:
    """Condition 2: where the run lists and pins no facility, each kind's day is block 3's
    stored day, unchanged, with no row of other buildings."""
    orch = client.app.state.services()[0]  # type: ignore[attr-defined]
    central = json.loads(orch.read(run_id, "block3", "output.json"))["bundles"]["central"]
    assert not (central.get("listed_facilities") or central.get("pinned_facilities"))
    stored = (central.get("daily_by_class_kw") or {}).get("year5") or {}
    pub = client.get(f"/api/runs/{run_id}/demand/classes").json()["public"]
    for k in pub["kinds"]:
        assert "others" not in k
        assert k["day_kw"] == stored.get(f"public, {k['kind']}")
    assert all(f.get("day_basis") is None for f in pub["facilities"])


def test_the_recorded_answers_add_up() -> None:
    """Condition 2 on the recorded example: every facility day it carries holds its kWh, and each
    kind's rows add up to its day."""
    for year in (1, 5):
        pub = example.read(f"demand/classes?year={year}")["public"]
        _rows_add_up(pub)
        for f in pub["facilities"]:
            assert f.get("day_kw") is not None or f.get("day_note"), f["id"]
