"""The site's context lines (8.5 and 8.6, design section 6 under '8.3 to 8.6') through the API on
the synthetic stored run: every line with its key, value, unit, tag, source and whether it was read;
kept, so a second request reads nothing; the access and economy lines exactly productive use v2's
own features; displacement from IOM DTM round 23 by district, never zero for a district the round
did not assess; nothing of the run moving and no step starting.

Overture's places and segments are stubbed where a test needs a known layout (no network)."""

from __future__ import annotations

import json
from typing import Any

import numpy as np
import pytest
import shapely
from fastapi.testclient import TestClient
from shapely.geometry import box

from gisele.api import productive_v2
from gisele.api import site_context as sc
from gisele.api.app import create_app
from gisele.core.types import AOI, Artefact, FeatureSet, Status, Tag
from gisele.data import adapters
from gisele.data.adapters import MEMO, DataContext
from gisele.data.cache import Cache
from gisele.data.catalogue import Catalogue
from gisele.data.storage import LocalStore
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
BLOCKS = ("block1", "block2", "block3", "block4", "block5", "block6", "block7", "block8")
LINE_KEYS = {"key", "label", "value", "unit", "text", "tag", "source", "date", "available", "note"}
KM_DEG = 111.32  # km per degree of latitude, near enough for the test's distances


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("sc_data"))
    ctx.point_cache = Cache(LocalStore(tmp_path_factory.mktemp("sc_cache")))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("sc_home"))
    )
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    orch, data_ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    stored = {}
    for b in BLOCKS:
        try:
            stored[b] = orch.read(run_id, b, "output.json")
        except Exception:
            continue
    return {
        "client": client,
        "run_id": run_id,
        "orch": orch,
        "ctx": data_ctx,
        "registry": registry,
        "stored": stored,
    }


def _by_key(body: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {ln["key"]: ln for ln in body["lines"]}


def test_the_endpoint_answers_every_line_keeps_it_and_moves_nothing(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    orch, run_id, registry = env["orch"], env["run_id"], env["registry"]
    blocks = [dict(b) for b in registry.get_blocks(run_id)]

    def never(*a: Any, **k: Any) -> Any:
        raise AssertionError("the site context started a step")

    for name in ("start_run", "execute", "_step"):
        monkeypatch.setattr(orch, name, never)
    calls: list[str] = []
    lines = list(sc.LINES)

    def counted(fn: Any) -> Any:
        def inner(inp: Any) -> Any:
            calls.append(fn.__name__)
            return fn(inp)

        return inner

    monkeypatch.setattr(sc, "LINES", [counted(fn) for fn in lines])
    r = env["client"].get(f"/api/runs/{run_id}/site-context")
    assert r.status_code == 200, r.text
    body = r.json()
    keys = [ln["key"] for ln in body["lines"]]
    for want in (
        "money.mobile_money_share",
        "money.account_share",
        "money.places_10km",
        "access.tt_town_10k",
        "access.tt_town_100k",
        "access.port_km",
        "access.road_surface",
        "security.displacement",
    ):
        assert want in keys
    for ln in body["lines"]:
        assert set(ln) >= LINE_KEYS, ln
        assert ln["available"] or ln["note"], ln
    assert body["code_version"] == "site-context/1"
    assert len(calls) == len(lines)
    again = env["client"].get(f"/api/runs/{run_id}/site-context").json()
    assert again == body and len(calls) == len(lines)  # kept: no line read again
    assert {b: orch.read(run_id, b, "output.json") for b in env["stored"]} == env["stored"]
    assert [dict(b) for b in registry.get_blocks(run_id)] == blocks


def test_the_context_pass_leaves_site_intelligence_to_the_first_ask(
    env: dict[str, Any], tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The background pass no longer builds the site-intelligence answer. After the pass, the async
    ask says the answer is not stored, never a 202 that does not end, and the page's own ask
    computes it and keeps it."""
    from gisele.api import context_pass as cp
    from gisele.api import history, landchange, raster_store, run_tiles, seen

    run_id = env["run_id"]
    client, orch, ctx = env["client"], env["orch"], env["ctx"]
    monkeypatch.setattr(ctx, "cache", Cache(LocalStore(tmp_path / "new-cache")))
    monkeypatch.setattr(landchange, "land_change_view", lambda *_: {"held": "land"})
    monkeypatch.setattr(seen, "view", lambda *_: {"held": "seen"})
    monkeypatch.setattr(history, "site_history", lambda *_: ({"held": "history"}, False))
    monkeypatch.setattr(raster_store, "build", lambda *_: {"layers": []})
    monkeypatch.setattr(run_tiles, "body", lambda *_: {"layers": []})
    calls = []

    def line(_: Any) -> list[dict[str, Any]]:
        calls.append("prepared")
        return [{"key": "known.example", "value": 2, "unit": "km"}]

    monkeypatch.setattr(sc, "LINES", [line])
    url = f"/api/runs/{run_id}/site-context?async=1"
    assert client.get(url).json()["status"] == "unavailable" and calls == []
    cp.queued(orch.runs, run_id, "test")
    waiting = client.get(url)
    assert waiting.status_code == 202 and waiting.json()["eta_s"] >= 5
    record = client.app.state.context_build(run_id)
    assert record["status"] == "done" and record["failed"] == []
    assert "site_context" not in record["parts"]
    assert not orch.runs.exists(cp.part_path(run_id, "site_context"))
    assert calls == []
    after = client.get(url)
    assert after.status_code == 200 and after.json()["status"] == "unavailable"
    asked = client.get(f"/api/runs/{run_id}/site-context")
    assert asked.status_code == 200 and asked.json()["lines"][0]["unit"] == "km"
    assert calls == ["prepared"]
    assert client.get(url).json()["lines"][0]["unit"] == "km"
    assert {b: orch.read(run_id, b, "output.json") for b in env["stored"]} == env["stored"]


def test_access_and_economy_are_productive_use_v2s_own_features(env: dict[str, Any]) -> None:
    """Read through `site_features_of`, never computed again: every value equal, exactly."""
    run_id = env["run_id"]
    body = env["client"].get(f"/api/runs/{run_id}/site-context").json()
    lines = _by_key(body)
    orch, registry = env["orch"], env["registry"]
    row = registry.get_site(str(registry.get_run(run_id)["site_id"]))
    from gisele.api.app import aoi_of
    from gisele.api.productive_wiring import FOUND

    b4 = json.loads(orch.read(run_id, "block4", "output.json"))
    b4["loads"] = [u for u in b4.get("loads") or [] if u.get("status") in FOUND]
    feats, _, _, _ = productive_v2.site_features_of(
        env["ctx"],
        aoi_of(row),
        orch.read(run_id, "block2", "buildings.parquet"),
        json.dumps(b4).encode(),
    )
    for thr in ("10k", "20k", "50k", "100k"):
        f, ln = feats[f"tt_{thr}_h"], lines[f"access.tt_town_{thr}"]
        if f.value is None:
            assert not ln["available"] and ln["note"] == f.note
        else:
            assert ln["value"] == f.value and ln["unit"] == "h"
    f = feats.get("port_km")
    if f is not None and f.value is not None:
        assert lines["access.port_km"]["value"] == f.value
    for name, f in feats.items():
        if name.startswith("mass_") and f.value is not None:
            assert lines[f"economy.{name}"]["value"] == f.value


# ------------------------------------------------------------------ the lines on their own


def _aoi(iso3: str = "MOZ") -> AOI:
    geom = box(LON0 - 0.005, LAT0 - 0.005, LON0 + 0.005, LAT0 + 0.005)
    return AOI(
        geometry=shapely.geometry.mapping(geom), buffer_m=200, crs="EPSG:32736", iso3=iso3,
        hash="h" * 64,
    )  # fmt: skip


def _inputs(
    iso3: str = "MOZ",
    district: str | None = "Cidade De Xai-Xai",
    feats: dict[str, Any] | None = None,
) -> sc.Inputs:
    ctx = DataContext(public=None, catalogue=Catalogue())
    return sc.Inputs(ctx, _aoi(iso3), district, None, lambda: (feats, "no features here"))


def test_findex_reads_the_latest_year_or_says_there_is_none() -> None:
    lines = {ln["key"]: ln for ln in sc.money_shares(_inputs("MOZ"))}
    mm = lines["money.mobile_money_share"]
    assert abs(mm["value"] - 45.721) < 0.1 and mm["date"] == "2024" and mm["unit"] == "%"
    assert mm["text"].startswith("45.7% of people aged 15 and over") and "2024" in mm["text"]
    assert mm["tag"] == "proxy" and "Findex" in mm["source"]
    assert abs(lines["money.account_share"]["value"] - 54.385) < 0.1
    none = {ln["key"]: ln for ln in sc.money_shares(_inputs("XXX"))}
    assert not none["money.mobile_money_share"]["available"]
    assert none["money.mobile_money_share"]["note"] == "no Findex survey for this country"
    assert none["money.mobile_money_share"]["tag"] is None


def _places(points: list[tuple[float, str, str]]) -> Artefact[FeatureSet]:
    """Points `km` north of the site's edge, each with its category and basic category."""
    edge = LAT0 + 0.005
    geoms = np.array([shapely.Point(LON0, edge + km / KM_DEG) for km, _, _ in points], object)
    fs = FeatureSet(
        geometry=geoms,
        columns={
            "category": np.array([c for _, c, _ in points], object),
            "basic_category": np.array([b for _, _, b in points], object),
        },
    )
    from gisele.core.types import Mode, Provenance

    prov = Provenance(
        dataset_id="overture-places", version="2026-09-23.0", mode=Mode.MIRROR, tag=Tag.PROXY,
        licence="ODbL", attribution="OSM", uri="u",
    )  # fmt: skip
    return Artefact(payload=fs, provenance=(prov,))


def test_money_places_count_by_kind_and_the_nearest(monkeypatch: pytest.MonkeyPatch) -> None:
    got = _places(
        [(4.0, "bank", "bank_or_credit_union"), (9.0, "atm", "atm"), (2.0, "shop", "retail")]
    )
    monkeypatch.setattr(adapters.PLACES, "fetch", lambda *a, **k: got)
    (ln,) = sc.money_places(_inputs())
    assert ln["value"] == 2 and ln["by_kind"] == {"ATM": 1, "bank": 1}
    assert abs(ln["nearest_km"] - 4.0) < 0.1 and ln["source"] == "overture-places@2026-09-23.0"
    assert ln["text"].startswith("2 within 10 km")
    monkeypatch.setattr(adapters.PLACES, "fetch", lambda *a, **k: _places([(12.0, "atm", "atm")]))
    (none,) = sc.money_places(_inputs())
    assert none["value"] == 0 and none["available"]
    assert none["text"].startswith("none mapped within 10 km") and "few agents" in none["text"]
    gone = Artefact(
        payload=FeatureSet.empty(), provenance=(), status=Status.UNAVAILABLE, note="no extract"
    )
    monkeypatch.setattr(adapters.PLACES, "fetch", lambda *a, **k: gone)
    (missing,) = sc.money_places(_inputs())
    assert not missing["available"] and missing["note"] == "no extract"


def _segments(rows: list[tuple[float, str, str | None]]) -> Artefact[FeatureSet]:
    """East-west segments `m` metres north of the site's edge."""
    edge = LAT0 + 0.005
    geoms = np.array(
        [
            shapely.LineString(
                [(LON0 - 0.01, edge + m / 1000 / KM_DEG), (LON0 + 0.01, edge + m / 1000 / KM_DEG)]
            )
            for m, _, _ in rows
        ],
        object,
    )
    fs = FeatureSet(
        geometry=geoms,
        columns={
            "class": np.array([k for _, k, _ in rows], object),
            "surface": np.array([s for _, _, s in rows], object),
        },
    )
    return Artefact(payload=fs, provenance=())


def test_the_access_road_is_the_nearest_drivable_segment(monkeypatch: pytest.MonkeyPatch) -> None:
    got = _segments(
        [(10.0, "footway", None), (40.0, "tertiary", "dirt"), (80.0, "primary", "asphalt")]
    )
    monkeypatch.setattr(adapters.SEGMENTS, "fetch", lambda *a, **k: got)
    (ln,) = sc.road_surface(_inputs())
    assert ln["value"] == "unpaved tertiary road" and ln["text"].endswith("m from the site")
    monkeypatch.setattr(
        adapters.SEGMENTS, "fetch", lambda *a, **k: _segments([(500.0, "primary", "asphalt")])
    )
    (far,) = sc.road_surface(_inputs())
    assert far["value"] is None and far["text"] == "no mapped road within 100 m"
    assert sc._road_words("track", None) == "track"
    assert sc._road_words("primary", "asphalt") == "paved primary road"
    assert sc._road_words("residential", None) == "residential road, surface not mapped"


def test_features_missing_say_why() -> None:
    lines = sc.access_towns(_inputs(feats=None))
    assert all(not ln["available"] and ln["note"] == "no features here" for ln in lines)
    from gisele.core.block4.v2.scoring import Feature

    feats = {
        f"tt_{t}_h": Feature(
            value=None, unit="h", note="no travel-time precompute for this country"
        )
        for t in ("10k", "20k", "50k", "100k")
    }
    lines = sc.access_towns(_inputs(feats=feats))
    assert lines[0]["note"] == "no travel-time precompute for this country"
    (mass,) = sc.economy_mass(_inputs(feats=feats))
    assert not mass["available"] and mass["note"] == "no travel-time precompute for this country"
    feats["mass_cdef_10km"] = Feature(value=1234.5, unit="CCG units", tag=Tag.PROXY)
    feats["mass_nopqrs_10km"] = Feature(value=10.0, unit="CCG units", tag=Tag.PROXY)
    got = sc.economy_mass(_inputs(feats=feats))
    assert [ln["key"] for ln in got] == ["economy.mass_cdef_10km", "economy.mass_nopqrs_10km"]
    assert got[0]["value"] == 1234.5 and "within 10 km" in got[0]["label"]


def test_displacement_by_district_never_zero_for_an_unassessed_one() -> None:
    (ln,) = sc.displacement(_inputs(district="Cidade De Xai-Xai"))
    assert ln["value"] == 174 and ln["returnees"] == 0 and ln["locations"] == 1
    assert ln["tag"] == "measured" and ln["date"] == "2025-12-23" and ln["unit"] == "people"
    assert ln["text"].startswith("174 internally displaced people and 0 returnees")
    assert "IOM" in ln["source"]
    for name in ("Cidade de Pemba", "Pemba", "PEMBA"):
        (p,) = sc.displacement(_inputs(district=name))
        assert p["available"] and p["district"] == "Cidade De Pemba", name
    (no,) = sc.displacement(_inputs(district="Funhalouro"))
    assert not no["available"] and no["value"] is None
    assert no["note"] == "not assessed in DTM round 23 (not the same as no one displaced)"
    (out,) = sc.displacement(_inputs("KEN", district="Cidade De Xai-Xai"))
    assert out["note"] == "no DTM round mirrored for this country"


def test_an_unknown_run_is_404(env: dict[str, Any]) -> None:
    assert env["client"].get("/api/runs/r_nope/site-context").status_code == 404


def test_the_route_reads_the_runs_own_features_through_site_features_of(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With known features (the synthetic country has no travel-time cells), each access and
    economy line carries its feature's value exactly, and the features are asked for with the
    run's own twin and block 4 output, as productive use v2's preview reads them."""
    from gisele.core.block4.v2.scoring import Feature

    feats = {
        "tt_10k_h": Feature(value=1.25, unit="h", tag=Tag.PROXY, sources=("productive-cells",)),
        "tt_20k_h": Feature(value=2.5, unit="h", tag=Tag.PROXY),
        "tt_50k_h": Feature(value=3.75, unit="h", tag=Tag.PROXY),
        "tt_100k_h": Feature(value=None, unit="h", note="no town of 100,000 within reach"),
        "port_km": Feature(value=412.3, unit="km", tag=Tag.PROXY, sources=("afts-ports",)),
        "mass_ghijklm_25km": Feature(value=987.654, unit="CCG units", tag=Tag.PROXY),
    }
    asked: list[tuple[bytes, bytes]] = []

    def spy(ctx: Any, aoi: Any, twin: bytes, b4: bytes, pins: Any = ()) -> Any:
        asked.append((twin, b4))
        return feats, None, [], []

    monkeypatch.setattr(productive_v2, "site_features_of", spy)
    monkeypatch.setattr(sc, "CODE_VERSION", "site-context/test")  # a fresh key, not the kept one
    run_id = env["run_id"]
    lines = _by_key(env["client"].get(f"/api/runs/{run_id}/site-context").json())
    assert lines["access.tt_town_10k"]["value"] == 1.25
    assert lines["access.tt_town_10k"]["text"] == "1.2 h by road to a town of 10,000 or more"
    assert lines["access.tt_town_10k"]["source"] == "productive-cells"
    assert lines["access.tt_town_50k"]["value"] == 3.75
    assert not lines["access.tt_town_100k"]["available"]
    assert lines["access.tt_town_100k"]["note"] == "no town of 100,000 within reach"
    assert lines["access.port_km"]["value"] == 412.3
    assert lines["economy.mass_ghijklm_25km"]["value"] == 987.654
    (twin, b4), *_ = asked
    assert twin == env["orch"].read(run_id, "block2", "buildings.parquet")
    assert (
        json.loads(b4)["tariff_usd_kwh"]
        == json.loads(env["orch"].read(run_id, "block4", "output.json"))["tariff_usd_kwh"]
    )


# ------------------------------------------------------------------


def _art(payload: dict[str, Any] | None, note: str = "no mirror") -> Artefact[Any]:
    from gisele.core.types import Mode, Provenance

    if payload is None:
        return Artefact(payload=None, provenance=(), status=Status.UNAVAILABLE, note=note)
    prov = Provenance(
        dataset_id="d", version="v1", mode=Mode.MIRROR, tag=Tag.PROXY, licence="l",
        attribution="a", uri="u",
    )  # fmt: skip
    return Artefact(payload=payload, provenance=(prov,))


TOWERS_NONE = {
    "nearest_km": 166.5, "nearest_radio": "LTE", "within": {"5": 0, "10": 0},
    "by_radio": {"5": {"GSM": 0, "LTE": 0}, "10": {"GSM": 0, "LTE": 0}},
    "cells_in_country": 786, "radii_km": [5.0, 10.0], "version": "2026-10-28",
}  # fmt: skip


def test_towers_say_no_tower_mapped_never_no_signal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sc.si, "towers", lambda *a: _art(TOWERS_NONE))
    (ln,) = sc.towers(_inputs())
    assert ln["value"] == 0 and ln["nearest_km"] == 166.5 and ln["date"] == "2026-10-28"
    assert ln["text"].startswith("no tower mapped within 10 km; the nearest 166.5 km away")
    assert "786 cells in Mozambique" in ln["text"] and "cannot say whether" in ln["text"]
    assert "no signal" not in ln["text"]
    near = {**TOWERS_NONE, "nearest_km": 2.0, "nearest_radio": "GSM", "within": {"5": 3, "10": 7},
            "by_radio": {"5": {"GSM": 3}, "10": {"GSM": 6, "LTE": 1}}}  # fmt: skip
    monkeypatch.setattr(sc.si, "towers", lambda *a: _art(near))
    (ln,) = sc.towers(_inputs())
    assert ln["value"] == 7 and ln["text"].startswith("7 cells mapped within 10 km (6 GSM, 1 LTE)")
    monkeypatch.setattr(sc.si, "towers", lambda *a: _art(None, "no opencellid mirror for MOZ yet"))
    (ln,) = sc.towers(_inputs())
    assert not ln["available"] and ln["note"] == "no opencellid mirror for MOZ yet"


def test_the_gsm_meter_row_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """The field plan's GSM-meter row stays off until a coverage source exists, whatever the towers
    line reads."""
    assert sc.PARAMS["gsm_meter_check"].value is False
    monkeypatch.setattr(sc.si, "towers", lambda *a: _art(TOWERS_NONE))
    assert sc.field_checks({"lines": sc.towers(_inputs())}) == []


def test_the_field_plan_asks_for_the_signal_past_the_gsm_distance_when_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gisele.core.params import param

    monkeypatch.setitem(sc.PARAMS, "gsm_meter_check", param(True, None, "on for the test"))

    def answer(payload: dict[str, Any] | None) -> dict[str, Any]:
        monkeypatch.setattr(sc.si, "towers", lambda *a: _art(payload))
        return {"lines": sc.towers(_inputs())}

    (check,) = sc.field_checks(answer(TOWERS_NONE))
    assert check["id"] == "mobile_signal" and "166.5 km" in check["why"]
    assert "5 km a GSM meter is taken to need (placeholder)" in check["why"]
    assert sc.PARAMS["gsm_meter_km"].tag.value == "default"
    close = {**TOWERS_NONE, "nearest_km": 3.0, "within": {"5": 1, "10": 1}}
    assert sc.field_checks(answer(close)) == []
    assert sc.field_checks(answer(None)) == []  # no mirror is no reason to send anyone
    assert sc.field_checks({}) == []


def test_health_water_and_projects_lines(monkeypatch: pytest.MonkeyPatch) -> None:
    health = {
        "motorised": {"median": 3.0, "min": 3.0, "max": 3.0, "cells": 1},
        "walking": None,
        "version": "202001",
    }
    monkeypatch.setattr(sc.si, "health_travel", lambda *a: _art(health))
    mot, walk = sc.health(_inputs())
    assert mot["key"] == "access.health_motorised" and mot["value"] == 3.0 and mot["unit"] == "min"
    assert mot["text"].startswith("3 min by motorised transport to the nearest health care")
    assert not walk["available"] and "no value at this site" in walk["note"]
    water = {
        "nearest_km": 102.4, "nearest_tech": "Hand Pump", "nearest_reported": "2019-05-16",
        "rings": {"1": {"points": 0, "reported_working": 0, "by_tech": {}},
                  "5": {"points": 0, "reported_working": 0, "by_tech": {}}},
        "points_in_country": 3672, "radii_km": [1.0, 5.0], "version": "2026-10-28",
    }  # fmt: skip
    monkeypatch.setattr(sc.si, "water_points", lambda *a: _art(water))
    (w,) = sc.water(_inputs())
    assert w["value"] == 0 and w["text"].startswith("no water point reported to WPdx within 5 km")
    assert w["text"].endswith(
        "WPdx holds 3,672 points for Mozambique, so this cannot say whether the site has a "
        "water point"
    )
    near = {
        "aid": "A1", "title": "MZ-Social Protection project", "reporting": "World Bank",
        "status": "finalisation", "start": "2019-01-01", "end": "2024-12-31", "sector": "16010",
        "km": 6.6, "link": "https://d-portal.org/x",
    }  # fmt: skip
    proj = {
        "rings": {
            "10": {"activities": 10, "by_status": {}},
            "25": {"activities": 12, "by_status": {}},
        },
        "nearest": [near], "kept_rows": 1, "rows_in_box": 2, "radii_km": [10.0, 25.0],
        "version": "2026-10-28",
    }  # fmt: skip
    monkeypatch.setattr(sc.si, "projects", lambda *a: _art(proj))
    (p,) = sc.projects(_inputs())
    assert p["value"] == 12 and p["nearest"][0]["aid"] == "A1"
    assert "10 within 10 km" in p["text"] and "2019-01-01 to 2024-12-31, 6.6 km" in p["text"]


def test_the_plan_carries_a_context_check_as_an_observation() -> None:
    from gisele.core.block11 import plan as fp

    inp = fp.FieldPlanInputs(
        site_id="s", households_by_section={}, connections=1.0,
        context_checks=[{"id": "mobile_signal", "item": "Mobile signal at the site",
                         "why": "no cell", "field_check": "Check it", "sets": "metering"}],
    )  # fmt: skip
    (item,) = fp.context_items(inp)
    assert item.id == "context:mobile_signal" and item.kind == "observation"
    assert item.team_days == 0.0 and item.form == "key_informant" and item.method == "Check it"
    assert (
        fp.context_items(fp.FieldPlanInputs(site_id="s", households_by_section={}, connections=1.0))
        == []
    )


def test_a_field_plan_built_while_the_sites_inputs_failed_to_read_is_not_kept(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read there that fails falls back to an answer without them, so the plan that carries it
    goes out unkept; the next whole build is kept."""
    import sys

    from gisele.data.storage import StoreError

    client, orch, run_id = env["client"], env["orch"], env["run_id"]
    monkeypatch.setenv("GISELE_GIT_SHA", "c" * 40)
    reads: list[str] = []
    real_read = orch.read

    def flaky(rid: str, step: str, *parts: str) -> bytes:
        if sys._getframe(1).f_code.co_name == "_productive_inputs":  # the site's inputs
            reads.append(step)
            if len(reads) == 1:
                raise StoreError("a read that timed out once")
        return bytes(real_read(rid, step, *parts))

    monkeypatch.setattr(orch, "read", flaky)
    url = f"/api/runs/{run_id}/fieldplan"
    assert client.get(url).status_code == 200 and len(reads) == 1  # the fallback, unkept
    assert client.get(url).status_code == 200 and len(reads) > 1  # built again, whole
    whole = len(reads)
    assert client.get(url).status_code == 200 and len(reads) == whole  # the kept copy
