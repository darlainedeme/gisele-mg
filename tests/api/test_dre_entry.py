"""The DRE Atlas entry mode through the API and the saved studies, on the synthetic site."""

from __future__ import annotations

from typing import Any

import pytest
import shapely
from fastapi.testclient import TestClient
from pyproj import Geod

from gisele.api import dre
from gisele.api.app import create_app
from gisele.data.adapters import MEMO
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    dre._INDEX.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("dre_data"))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("dre_home"))
    )
    return {"client": client, "orch": client.app.state.services()[0]}  # type: ignore[attr-defined]


def test_settlements_in_view_and_search(env: dict[str, Any]) -> None:
    c = env["client"]
    bbox = f"{LON0 - 0.1},{LAT0 - 0.05},{LON0 + 0.05},{LAT0 + 0.05}"
    fc = c.get(f"/api/dre/settlements?bbox={bbox}").json()
    assert {f["properties"]["geohash"] for f in fc["features"]} == {"kgbsufj9cb", "kgbsufjcv8"}
    assert fc["release"] == "2025-06-10"
    assert c.get("/api/dre/settlements?bbox=30,-27,41,-10").json().get("too_large") is True
    hits = c.get("/api/search?q=%232").json()["results"]
    assert [h["dre_id"] for h in hits] == ["kgbsufjcv8"] and hits[0]["kind"] == "dre"
    hits = c.get("/api/search?q=kgbsufj9cb").json()["results"]
    assert hits[0]["dre_id"] == "kgbsufj9cb"


def test_atlas_entry_panel_and_studies(env: dict[str, Any]) -> None:
    c, orch = env["client"], env["orch"]
    r = c.post("/api/sites", json={"dre_id": "kgbsufj9cb"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["site"]["entry_mode"] == "dre_atlas"
    assert (
        "kgbsufj9cb" in body["site"]["source_label"]
        and "as published" in body["site"]["source_label"]
    )
    run_id = body["run"]["run_id"]
    wait_finished(orch, run_id)
    p = c.get(f"/api/runs/{run_id}/dre").json()
    assert p["entry"] == "dre_atlas" and p["edited"] is False
    s = p["settlement"]
    assert s["dre_id"] == "kgbsufj9cb"
    fields = {a["field"] for a in s["attributes"] if a["status"] == "computed"}
    assert {"num_buildings", "population", "demand", "has_nightlight"} <= fields
    assert any(
        a["note"] == "not in this country's release"
        for a in s["attributes"]
        if a["status"] != "computed"
    )
    assert {r["figure"] for r in s["compare"]} >= {
        "buildings",
        "population",
        "grid_km",
        "demand_kwh_day",
    }
    assert p["atlas_rule_here"]["kwh_day"] > 0
    # the settlements the outline contains, at least half inside
    contained = p["contained"]
    assert contained["count"] == len(contained["settlements"]) >= 1
    first = contained["settlements"][0]
    assert first["dre_id"] == "kgbsufj9cb" and first["inside_share"] >= 0.5
    assert first["buildings"] == next(
        o["atlas_buildings"] for o in p["overlaps"] if o["dre_id"] == "kgbsufj9cb"
    )
    assert isinstance(first["population"], float) and first["population"] > 0
    assert {o["dre_id"] for o in p["overlaps"] if o["role"] == "site"} == {
        r["dre_id"] for r in contained["settlements"]
    }
    # an edited outline keeps the settlement as the entry, marked edited
    edited = shapely.box(LON0 - 0.005, LAT0 - 0.005, LON0 + 0.006, LAT0 + 0.006)
    r2 = c.post(
        "/api/sites",
        json={
            "dre_id": "kgbsufj9cb",
            "geometry": shapely.geometry.mapping(edited),
            "auto_run": False,
        },
    ).json()
    assert r2["site"]["source_label"].endswith("edited")
    # a drawn polygon over both settlements lists both with their inside shares (test 4)
    both = shapely.box(LON0 - 0.07, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)
    _, data_ctx, _ = c.app.state.services()  # type: ignore[attr-defined]
    ovl = dre.overlaps(data_ctx, both, "MOZ")
    assert {o["dre_id"] for o in ovl} == {"kgbsufj9cb", "kgbsufjcv8"}
    assert all(0.0 <= o["inside_share"] <= 1.0 for o in ovl)
    studies = c.get("/api/studies").json()["studies"]
    mine = [s for s in studies if s["entry_mode"] == "dre_atlas"]
    assert mine and mine[0]["site_hash"] and mine[0]["run_count"] >= 1


def test_contained_keeps_the_settlements_at_least_half_inside() -> None:
    """Request 14's rule on its own: the overlaps' "site" role, largest share first, and a
    neighbour below half left out of the count."""
    ovl = [
        {"dre_id": "a", "name": "A", "atlas_buildings": 120, "atlas_population": 610.0,
         "inside_share": 0.92, "role": "site"},
        {"dre_id": "b", "name": "B", "atlas_buildings": 40, "atlas_population": None,
         "inside_share": 0.5, "role": "site"},
        {"dre_id": "c", "name": "C", "atlas_buildings": 300, "atlas_population": 1500.0,
         "inside_share": 0.2, "role": "neighbour"},
    ]  # fmt: skip
    got = dre.contained(ovl)
    assert got["count"] == 2
    assert [(r["dre_id"], r["buildings"], r["population"]) for r in got["settlements"]] == [
        ("a", 120, 610.0),
        ("b", 40, None),
    ]
    assert dre.contained([])["count"] == 0


def test_nearby_atlas_picks_preview_and_create_the_same_union(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = env["client"]
    make = "/api/dre/study-area"
    ids = ["kgbsufj9cb", "kgbsufjcv8"]
    assert client.post(make, json={"dre_ids": ids}).status_code == 422
    assert client.post(make, json={"dre_ids": [ids[0], "missing"]}).status_code == 404
    original = dre.settlement
    second = shapely.box(LON0 + 0.019, LAT0 - 0.002, LON0 + 0.023, LAT0 + 0.002)

    def nearby(*args: Any) -> dict[str, Any] | None:
        row = original(*args)
        if row is not None and args[2] == ids[1]:
            return {**row, "geometry": second}
        return row

    monkeypatch.setattr(dre, "settlement", nearby)
    before = client.get("/api/studies").json()
    response = client.post(make, json={"dre_ids": [*ids, ids[0]]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["anchor_id"] == ids[0] and body["dre_ids"] == ids
    assert body["radius_km"] == 5 and 0 < body["settlements"][1]["distance_km"] < 5
    shape = shapely.geometry.shape(body["geometry"])
    assert len(shape.geoms) == 2 and not shape.covers(shapely.Point(LON0 + 0.015, LAT0))
    assert client.get("/api/studies").json() == before
    created = client.post(
        "/api/sites", json={"dre_ids": ids, "name": "Combined test", "auto_run": False}
    )
    assert created.status_code == 200, created.text
    assert created.json()["geometry"] == body["geometry"]
    assert created.json()["site"]["entry_mode"] == "dre_atlas"
    assert created.json()["atlas_selection"]["dre_ids"] == ids


def test_atlas_selection_applies_the_area_guard(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    huge = shapely.box(LON0 - 0.05, LAT0 - 0.05, LON0 + 0.05, LAT0 + 0.05)
    monkeypatch.setattr(dre, "settlement", lambda *_: {"row": {}, "geometry": huge})
    response = env["client"].post("/api/dre/study-area", json={"dre_ids": ["one", "two"]})
    limit = float(dre.SITE_PARAMS["area_refuse_km2"].value)
    assert response.status_code == 422 and f"{limit:g} km²" in response.json()["detail"]


def test_the_radius_is_one_parameter_both_requests_read(env: dict[str, Any]) -> None:
    from gisele.api.app import AtlasSelection, SiteRequest

    radius = dre.PARAMS["atlas_combine_radius_km"]
    assert (radius.value, radius.unit, radius.tag.value) == (5.0, "km", "default")
    for model, field in ((AtlasSelection, "radius_km"), (SiteRequest, "dre_radius_km")):
        info = model.model_fields[field]
        assert info.default == radius.value
        assert any(getattr(m, "le", None) == radius.value for m in info.metadata)
    too_far = {"dre_ids": ["kgbsufj9cb", "kgbsufjcv8"], "radius_km": radius.value + 1}
    assert env["client"].post("/api/dre/study-area", json=too_far).status_code == 422


def test_a_selection_takes_at_most_twenty_picks(env: dict[str, Any]) -> None:
    c = env["client"]
    over = ["kgbsufj9cb"] * (dre.MAX_PICKS + 1)
    assert dre.MAX_PICKS == 20
    assert c.post("/api/dre/study-area", json={"dre_ids": over}).status_code == 422
    created = c.post("/api/sites", json={"dre_ids": over, "name": "Too many", "auto_run": False})
    assert created.status_code == 422
    assert "dre_ids" in str(created.json()["detail"])


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("DRE Atlas 2025-06-10 kgbsufj9cb (Aldeia Teste), outline as published", "kgbsufj9cb"),
        ("DRE Atlas 2025-06-10 kgbsufj9cb (Aldeia Teste), outline edited", "kgbsufj9cb"),
        ("Combined DRE Atlas outlines [kgbsufj9cb (MOZ 2025-06-10)]", None),
        ("drawn.geojson", None),
        ("", None),
        (None, None),
    ],
)
def test_one_reader_of_the_atlas_id(label: str | None, expected: str | None) -> None:
    assert dre.atlas_id_of(label) == expected


def test_one_distinct_pick_is_the_single_settlement_entry(env: dict[str, Any]) -> None:
    c = env["client"]
    single = c.post("/api/sites", json={"dre_id": "kgbsufj9cb", "auto_run": False}).json()
    label = single["site"]["source_label"]
    assert dre.atlas_id_of(label) == "kgbsufj9cb" and label.endswith("as published")
    for ids in (["kgbsufj9cb"], ["kgbsufj9cb", "kgbsufj9cb"]):
        picked = c.post("/api/sites", json={"dre_ids": ids, "auto_run": False})
        assert picked.status_code == 200, picked.text
        body = picked.json()
        assert body["site"]["source_label"] == label
        assert body["geometry"] == single["geometry"]
        assert "atlas_selection" not in body
        preview = c.post("/api/dre/study-area", json={"dre_ids": ids}).json()
        assert preview["combined"] is False and preview["source_label"] == label
        assert preview["geometry"] == single["geometry"]


def _second_outline(monkeypatch: pytest.MonkeyPatch, box: Any) -> None:
    """kgbsufjcv8's outline moved to `box`, its Atlas row unchanged."""
    original = dre.settlement

    def moved(*args: Any) -> dict[str, Any] | None:
        row = original(*args)
        if row is not None and args[2] == "kgbsufjcv8":
            return {**row, "geometry": box}
        return row

    monkeypatch.setattr(dre, "settlement", moved)


_ANCHOR_BOX = (LON0 - 0.006, LAT0 - 0.006, LON0 + 0.006, LAT0 + 0.006)
_NEAR = _ANCHOR_BOX, (LON0 + 0.008, LAT0 - 0.002, LON0 + 0.012, LAT0 + 0.002)
_MID = _ANCHOR_BOX, (LON0 + 0.019, LAT0 - 0.002, LON0 + 0.023, LAT0 + 0.002)
_FAR = (
    (LON0 - 0.018, LAT0 - 0.016, LON0 - 0.008, LAT0 - 0.006),
    (LON0 + 0.010, LAT0 + 0.004, LON0 + 0.020, LAT0 + 0.014),
)


@pytest.mark.parametrize(
    ("boxes", "gap_m", "refused"),
    [(_NEAR, (150, 250), False), (_MID, (1250, 1400), False), (_FAR, (2050, 2250), True)],
    ids=["near, about 200 m", "about 1.3 km", "far, about 2.1 km"],
)
def test_a_part_beyond_block_7s_reach_is_refused_on_both_routes(
    env: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
    boxes: tuple[tuple[float, ...], tuple[float, ...]],
    gap_m: tuple[int, int],
    refused: bool,
) -> None:
    """A gap the network can join, 200 m or 1.3 km, is taken as before."""
    first, second = (shapely.box(*b) for b in boxes)
    _rows(monkeypatch, {"kgbsufj9cb": (first, None), "kgbsufjcv8": (second, None)})
    gap = dre.parts_and_gaps(
        shapely.union_all([first, second]), [first, second], [{"dre_id": "a"}, {"dre_id": "b"}]
    )[1]
    assert gap_m[0] < gap < gap_m[1]
    reach = dre.block7_reach(LON0, LAT0)["reach_m"]
    assert (gap > reach) is refused
    ids = ["kgbsufj9cb", "kgbsufjcv8"]
    c = env["client"]
    preview = c.post("/api/dre/study-area", json={"dre_ids": ids})
    created = c.post("/api/sites", json={"dre_ids": ids, "name": "Two parts", "auto_run": False})
    if refused:
        assert preview.status_code == created.status_code == 422
        assert (
            preview.json()["detail"]
            == created.json()["detail"]
            == (
                f"Location #2 is {gap / 1000:.1f} km from the rest, more than the "
                f"{reach / 1000:.1f} km Block 7 can join. {dre.GAP_REASON}"
            )
        )
        return
    assert preview.status_code == created.status_code == 200, preview.text
    body, made = preview.json(), created.json()
    assert sorted(p["dre_ids"] for p in body["parts"]) == [["kgbsufj9cb"], ["kgbsufjcv8"]]
    assert body["largest_gap_m"] == gap
    assert all(p["nearest_m"] == gap for p in body["parts"])
    assert made["atlas_selection"]["parts"] == body["parts"]
    assert made["atlas_selection"]["largest_gap_m"] == gap
    assert body["parameters"]["block7_reach_m"]["value"] == round(reach)
    assert made["geometry"] == body["geometry"]
    assert not any(dre.GAP_REASON in w for w in [*body["warnings"], *made["warnings"]])


def test_block7_reach_is_tied_to_its_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The reach is computed from block 7's two figures, never a constant of its own: the
    routing buffer network_run.py draws (read from its syntax tree) and block 7's
    `max_offroad_m`, so a change to either moves it."""
    import ast
    import inspect

    from gisele.api import network_run
    from gisele.core.block7 import network
    from gisele.core.block7.graph import RouteParams
    from gisele.core.params import param

    tree = ast.parse(inspect.getsource(network_run))
    buffers = [
        n.value.args[0].value
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and [getattr(t, "id", None) for t in n.targets] == ["area"]
        and isinstance(n.value, ast.Call)
        and isinstance(n.value.func, ast.Attribute)
        and n.value.func.attr == "buffer"
        and isinstance(n.value.args[0], ast.Constant)
    ]
    assert buffers == [dre.ROUTE_BUFFER_DEG]
    offroad = float(network.PARAMS["max_offroad_m"].value)
    assert offroad == RouteParams().max_offroad_m
    half = dre.ROUTE_BUFFER_DEG / 2
    for lon, lat in ((LON0, LAT0), (30.0, 0.0), (30.0, 12.0)):
        east = _GEOD.inv(lon - half, lat, lon + half, lat)[2]
        north = _GEOD.inv(lon, lat - half, lon, lat + half)[2]
        got = dre.block7_reach(lon, lat)
        assert got["buffer_m"] == pytest.approx(max(east, north))
        assert got["reach_m"] == pytest.approx(2 * max(east, north) + offroad)
    assert dre.block7_reach(LON0, LAT0)["reach_m"] == pytest.approx(1885, abs=2)
    monkeypatch.setitem(network.PARAMS, "max_offroad_m", param(500.0, "m", "a test's edit"))
    assert dre.block7_reach(LON0, LAT0)["reach_m"] == pytest.approx(1385, abs=2)


def test_the_widest_gap_joins_groups_of_parts() -> None:
    """Two pairs of parts 100 m apart within each pair and about 2 km between the pairs:
    every part's nearest neighbour is 100 m away, but joining them all needs the 2 km link,
    and the pair beyond it from the anchor is named."""
    step = 0.001  # about 100 m of longitude at 24 degrees south
    boxes = [
        shapely.box(LON0 + x, LAT0, LON0 + x + step, LAT0 + step)
        for x in (0.0, 2 * step, 0.022, 0.022 + 2 * step)
    ]
    picked = [{"dre_id": k, "name": k.upper()} for k in ("a", "b", "c", "d")]
    union = shapely.union_all(boxes)
    parts, gap, far = dre.parts_and_gaps(union, boxes, picked)
    assert len(parts) == 4 and all(90 < p["nearest_m"] < 115 for p in parts)
    assert 1900 < gap < 2100 and far == ["c", "d"]
    alone, none, nobody = dre.parts_and_gaps(boxes[0], boxes[:1], picked[:1])
    assert none == 0 and nobody == [] and alone[0]["nearest_m"] is None


@pytest.mark.parametrize(
    ("count", "status", "says"),
    [
        (15001, 422, "the area holds 15,001 buildings, more than the 15,000"),
        (8001, 200, "the area holds 8,001 buildings, more than 8,000"),
    ],
    ids=["refused above 15,000", "warned above 8,000"],
)
def test_the_preview_runs_creations_guards(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, count: int, status: int, says: str
) -> None:
    from gisele.api import pipeline

    _second_outline(
        monkeypatch, shapely.box(LON0 + 0.008, LAT0 - 0.002, LON0 + 0.012, LAT0 + 0.002)
    )
    monkeypatch.setattr(pipeline, "count_buildings", lambda *_: count)
    ids = ["kgbsufj9cb", "kgbsufjcv8"]
    c = env["client"]
    preview = c.post("/api/dre/study-area", json={"dre_ids": ids})
    created = c.post("/api/sites", json={"dre_ids": ids, "name": "Dense", "auto_run": False})
    assert preview.status_code == created.status_code == status, preview.text
    if status == 422:
        assert preview.json()["detail"] == created.json()["detail"]
        assert says in preview.json()["detail"]["refused"]
    else:
        assert preview.json()["buildings"] == created.json()["site"]["buildings"]["value"]
        assert preview.json()["warnings"] == created.json()["warnings"]
        assert any(says in w for w in preview.json()["warnings"])


def test_the_selection_stays_on_the_site_card(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from gisele.api.runner import aoi_of
    from gisele.core.block0.site import SiteCard

    _second_outline(
        monkeypatch, shapely.box(LON0 + 0.008, LAT0 - 0.002, LON0 + 0.012, LAT0 + 0.002)
    )
    c = env["client"]
    ids = ["kgbsufjcv8", "kgbsufj9cb"]
    made = c.post("/api/sites", json={"dre_ids": ids, "name": "Kept", "auto_run": False}).json()
    site_id = made["site"]["site_id"]
    card = c.get(f"/api/sites/{site_id}").json()["site"]
    kept = card["atlas_selection"]
    assert kept == made["atlas_selection"] == made["site"]["atlas_selection"]
    assert [(s["dre_id"], s["name"]) for s in kept["settlements"]] == [
        ("kgbsufjcv8", "Location #2"),
        ("kgbsufj9cb", "Aldeia Teste"),
    ]
    assert all(s["release"] == "2025-06-10" for s in kept["settlements"])
    assert kept["settlements"][0]["distance_km"] == 0.0 < kept["settlements"][1]["distance_km"]
    assert "CC BY 4.0" in kept["source"] and kept["anchor_id"] == "kgbsufjcv8"
    _, _, registry = c.app.state.services()  # type: ignore[attr-defined]
    row = registry.get_site(site_id)
    assert SiteCard(**row["site_card"]).source_label == card["source_label"]
    assert aoi_of(row).iso3 == "MOZ"


def test_the_panel_names_a_combined_study_from_its_anchor(env: dict[str, Any]) -> None:
    _, data_ctx, _ = env["client"].app.state.services()
    first = shapely.box(LON0 - 0.006, LAT0 - 0.006, LON0 + 0.006, LAT0 + 0.006)
    second = shapely.box(LON0 - 0.062, LAT0 - 0.002, LON0 - 0.058, LAT0 + 0.002)
    poly = shapely.union_all([first, second])
    label = f"{dre.COMBINED_LABEL} [kgbsufjcv8 (MOZ 2025-06-10), kgbsufj9cb (MOZ 2025-06-10)]"
    kept = {
        "settlements": [
            {"dre_id": "kgbsufjcv8", "name": "Location #2"},
            {"dre_id": "kgbsufj9cb", "name": "Aldeia Teste"},
        ]
    }
    cards: list[dict[str, Any]] = [
        {"source_label": label, "entry_mode": "dre_atlas", "atlas_selection": kept},
        {"source_label": label, "entry_mode": "dre_atlas"},
    ]
    panels = [dre.panel(data_ctx, "MOZ", poly, card, lambda _: None, None) for card in cards]
    for p in panels:
        assert p["entry"] == "dre_atlas_combined" and p["edited"] is False
        assert [k["dre_id"] for k in p["picks"]] == ["kgbsufjcv8", "kgbsufj9cb"]
        assert p["overlaps"][0]["dre_id"] == "kgbsufj9cb"  # the old rule's choice
        assert p["settlement"]["dre_id"] == "kgbsufjcv8"
        assert p["settlement"]["published_matches_rule"] is None
        assert sorted(p["summed"]) == ["Aldeia Teste", "Location #2"]
    assert [k["name"] for k in panels[0]["picks"]] == ["Location #2", "Aldeia Teste"]
    assert [k["name"] for k in panels[1]["picks"]] == [None, None]
    single = {"source_label": dre.single_label("2025-06-10", "kgbsufj9cb", "Aldeia Teste")}
    alone = dre.panel(data_ctx, "MOZ", first, single, lambda _: None, None)
    assert alone["entry"] == "dre_atlas" and "picks" not in alone


# ----------------------------------------------------------------
_GEOD = Geod(ellps="WGS84")
_A = shapely.box(LON0 - 0.006, LAT0 - 0.006, LON0 + 0.006, LAT0 + 0.006)  # kgbsufj9cb


def _rows(monkeypatch: pytest.MonkeyPatch, shapes: dict[str, tuple[Any, Any]]) -> None:
    """The Atlas rows of the picks named in `shapes`, each with its outline and its Atlas
    point (lon, lat), or no point (the outline's centroid then stands in)."""
    original = dre.settlement

    def rewritten(*args: Any) -> dict[str, Any] | None:
        row = original(*args)
        if row is None or args[2] not in shapes:
            return row
        outline, point = shapes[args[2]]
        fields = {k: v for k, v in row["row"].items() if k not in ("lon", "lat")}
        if point is not None:
            fields.update(lon=point[0], lat=point[1])
        return {"row": fields, "geometry": outline}

    monkeypatch.setattr(dre, "settlement", rewritten)


@pytest.fixture(scope="module")
def atlas_points_ctx(tmp_path_factory: pytest.TempPathFactory) -> Any:
    return synthetic.build(tmp_path_factory.mktemp("dre_points"), atlas_points=True)


def test_distances_run_between_the_releases_own_points(
    atlas_points_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rule's main path: a release with its own points (`lon`, `lat`) is measured
    between them, not between the outlines' centroids."""
    monkeypatch.setattr(dre, "_INDEX", {})  # this context's index, not the module's
    (lon1, lat1), (lon2, lat2) = synthetic.ATLAS_POINTS
    between_points = _GEOD.inv(lon1, lat1, lon2, lat2)[2] / 1000
    between_centres = _GEOD.inv(LON0, LAT0, LON0 - 0.06, LAT0)[2] / 1000
    assert abs(between_points - between_centres) > 0.1
    with pytest.raises(ValueError, match=f"is {between_points:.2f} km from kgbsufj9cb"):
        dre.combined_outline(atlas_points_ctx, ["MOZ"], ["kgbsufj9cb", "kgbsufjcv8"], 5.0)
    hit = dre.search(atlas_points_ctx, "kgbsufjcv8", ["MOZ"])[0]
    assert (hit["lon"], hit["lat"]) == (lon2, lat2)


@pytest.mark.parametrize(
    ("second", "n_parts", "area"),
    [
        (shapely.box(LON0 + 0.006, LAT0 - 0.006, LON0 + 0.010, LAT0 + 0.006), 1, "sum"),
        (shapely.box(LON0 + 0.004, LAT0 - 0.006, LON0 + 0.010, LAT0 + 0.006), 1, "union"),
        (shapely.box(LON0 + 0.006, LAT0 + 0.006, LON0 + 0.010, LAT0 + 0.010), 2, "sum"),
        (
            shapely.MultiPolygon(
                [
                    shapely.box(LON0 + 0.008, LAT0 - 0.002, LON0 + 0.010, LAT0),
                    shapely.box(LON0 + 0.012, LAT0, LON0 + 0.014, LAT0 + 0.002),
                ]
            ),
            3,
            "sum",
        ),
    ],
    ids=["touching along an edge", "overlapping", "touching at a corner", "a multipolygon"],
)
def test_the_union_of_outlines(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, second: Any, n_parts: int, area: str
) -> None:
    """Outlines that touch along an edge merge into one part, overlapping ones count their
    overlap once, a corner keeps two parts, and a multipolygon outline keeps its own; the
    created outline is the previewed one."""
    from gisele.core.geometry import geodesic_area_km2

    _rows(monkeypatch, {"kgbsufjcv8": (second, None)})
    ids = ["kgbsufj9cb", "kgbsufjcv8"]
    c = env["client"]
    body = c.post("/api/dre/study-area", json={"dre_ids": ids}).json()
    shape = shapely.geometry.shape(body["geometry"])
    assert shape.is_valid and len(getattr(shape, "geoms", [shape])) == len(body["parts"]) == n_parts
    summed = geodesic_area_km2(_A) + geodesic_area_km2(second)
    union = geodesic_area_km2(shapely.union_all([_A, second]))
    assert body["area_km2"] == pytest.approx(union if area == "union" else summed, abs=1e-3)
    if area == "union":
        assert body["area_km2"] < summed - 0.1  # the overlap counted once
    if n_parts > 1:
        assert body["largest_gap_m"] < 1000 and not body["warnings"]
    made = c.post("/api/sites", json={"dre_ids": ids, "name": "Union", "auto_run": False})
    assert made.status_code == 200, made.text
    assert made.json()["geometry"] == body["geometry"]


@pytest.mark.parametrize(
    ("radius_km", "status"),
    [(1.0, 422), (1.6, 200), (5.0, 200), (0.0, 422), (6.0, 422)],
)
def test_a_smaller_radius_refuses_a_farther_pick(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, radius_km: float, status: int
) -> None:
    """The radius, measured from the first pick's Atlas point to each pick's: a pick about
    1.48 km away is refused at 1 km with its distance, and taken at 1.6 or 5 km; 0 and
    anything above the parameter's 5 km are not radii."""
    anchor, point = (LON0 + 0.001, LAT0 + 0.001), (LON0 + 0.0156, LAT0 + 0.001)
    second = shapely.box(LON0 + 0.013, LAT0 - 0.002, LON0 + 0.017, LAT0 + 0.002)
    _rows(monkeypatch, {"kgbsufj9cb": (_A, anchor), "kgbsufjcv8": (second, point)})
    away = _GEOD.inv(*anchor, *point)[2] / 1000
    assert 1.4 < away < 1.6
    body = {"dre_ids": ["kgbsufj9cb", "kgbsufjcv8"], "radius_km": radius_km}
    got = env["client"].post("/api/dre/study-area", json=body)
    assert got.status_code == status, got.text
    if status == 200:
        assert got.json()["settlements"][1]["distance_km"] == round(away, 3)
    elif 0 < radius_km <= dre.COMBINE_RADIUS_KM:
        assert got.json()["detail"] == (
            f"DRE Atlas settlement kgbsufjcv8 is {away:.2f} km from kgbsufj9cb, outside the "
            f"{radius_km:g} km radius"
        )


@pytest.mark.parametrize(
    "extra",
    [
        {"dre_id": "kgbsufj9cb"},
        {"geometry": shapely.geometry.mapping(_A)},
        {"point": [LON0, LAT0]},
    ],
    ids=["dre_id", "geometry", "point"],
)
def test_a_selection_comes_alone(env: dict[str, Any], extra: dict[str, Any]) -> None:
    """`dre_ids` is the site's outline: sent with `dre_id`, a geometry or a point, 422."""
    body = {"dre_ids": ["kgbsufj9cb", "kgbsufjcv8"], "name": "Both", "auto_run": False, **extra}
    got = env["client"].post("/api/sites", json=body)
    assert got.status_code == 422 and "Atlas selection" in got.json()["detail"]
