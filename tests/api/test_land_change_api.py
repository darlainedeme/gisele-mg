"""The Land cover tab's land-cover change and crops through the API on the synthetic site: shares by
year and tree cover lost from the two keyless rasters, kept after the first read, the crops on
productive use v2's own catchment, and nothing of the run moving. The raster readers are stubs (no
network in CI)."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterator
from typing import Any

import numpy as np
import pyarrow as pa
import pytest
import shapely
import shapely.ops
from fastapi.testclient import TestClient

from gisele.api import productive_v2 as pv
from gisele.api.app import create_app
from gisele.core.types import RasterWindow
from gisele.data import landchange as dl
from gisele.data.adapters import MEMO
from gisele.data.cache import Cache
from gisele.data.storage import LocalStore
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


class Io:
    """Impact Observatory, as one window per tile and year: rangeland in 2017, the west
    half of every pixel row turned to crops from 2018 on. As the real tiles read, a tile's
    window holds nodata outside its own latitude band (`raster.read_window`), so the 10 km
    ring, which crosses 24 degrees south, reads each pixel from one tile only."""

    def __init__(self) -> None:
        self.calls = 0
        self.fail = False

    def __call__(
        self, boxes: dict[str, tuple[float, float, float, float]], tiles: list[tuple[str, int]]
    ) -> Iterator[tuple[str, int, RasterWindow]]:
        self.calls += 1
        if self.fail:
            raise ConnectionError("no answer")
        for tile, epsg in tiles:
            x0, y0, x1, y1 = boxes[tile]
            w, h = int(np.ceil((x1 - x0) / 10)) + 1, int(np.ceil((y1 - y0) / 10)) + 1
            outside = _rows_outside(tile, epsg, x0, y1, w, h)
            for year in dl.IO_YEARS:
                data = np.full((h, w), 11, dtype=np.uint8)
                if year > 2017:
                    data[:, : w // 2] = 5
                data[outside] = dl.IO_NODATA
                t = (10.0, 0.0, float(x0), 0.0, -10.0, float(y1))
                yield tile, year, RasterWindow(data, t, f"EPSG:{epsg}", 0.0)


def _rows_outside(tile: str, epsg: int, x0: float, y1: float, w: int, h: int) -> np.ndarray:
    """The window's pixel rows whose centre lies outside the tile's latitude band."""
    import pyproj

    from gisele.core.landchange import utm_band

    to_wgs = pyproj.Transformer.from_crs(f"EPSG:{epsg}", "EPSG:4326", always_xy=True)
    ys = y1 - 10.0 * (np.arange(h) + 0.5)
    _, lats = to_wgs.transform(np.full(h, x0 + 5.0 * w), ys)
    return np.array([utm_band(float(lat)) != tile[-1] for lat in lats])


def hansen(bounds: tuple[float, float, float, float]) -> tuple[str, RasterWindow, RasterWindow]:
    """Hansen, all tree cover in 2000, half of it lost in 2010."""
    px = 0.00025
    x0, y0, x1, y1 = bounds
    w, h = int(np.ceil((x1 - x0) / px)) + 1, int(np.ceil((y1 - y0) / px)) + 1
    t = (px, 0.0, x0, 0.0, -px, y1)
    loss = np.zeros((h, w), dtype=np.uint8)
    loss[: h // 2] = 10
    return (
        "10S_030E",
        RasterWindow(np.full((h, w), 90, dtype=np.uint8), t, "EPSG:4326", None),
        RasterWindow(loss, t, "EPSG:4326", None),
    )


def glad(bounds: tuple[float, float, float, float]) -> tuple[str, list[tuple[int, RasterWindow]]]:
    """GLAD, dense short vegetation in 2000, the north half cropland from 2005 on."""
    px = 0.00025
    x0, y0, x1, y1 = bounds
    w, h = int(np.ceil((x1 - x0) / px)) + 1, int(np.ceil((y1 - y0) / px)) + 1
    t = (px, 0.0, x0, 0.0, -px, y1)
    out = []
    for year in dl.GLAD_YEARS:
        data = np.full((h, w), 22, dtype=np.uint8)
        if year > 2000:
            data[: h // 2] = 244
        out.append((year, RasterWindow(data, t, "EPSG:4326", None)))
    return "10S_030E", out


def spam_table() -> pa.Table:
    """MapSPAM cells around the site: maize and cassava, one cell far outside 10 km."""
    lons = [LON0, LON0 + 1 / 12, LON0 + 1.0]
    lats = [LAT0, LAT0, LAT0]
    return pa.table(
        {"lon": lons, "lat": lats, "maize_t": [100.0, 50.0, 999.0], "cassava_t": [200.0, 0.0, 0.0]}
    )


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("lc_data"))
    ctx.point_cache = Cache(LocalStore(tmp_path_factory.mktemp("lc_cache")))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("lc_home"))
    )
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    orch, _ctx, _registry = client.app.state.services()  # type: ignore[attr-defined]
    wait_finished(orch, r.json()["run"]["run_id"])
    # productive use v2's live preview: the population plan answers an empty request with the run's
    # stored evidence, so the crops are read beside a run with it off
    site_id = r.json()["site"]["site_id"]
    params = {"assumptions": {"block4.population_productive": False}}
    off = client.post("/api/runs", json={"site_id": site_id, "params": params})
    assert off.status_code == 200, off.text
    run_id = off.json()["run_id"]
    wait_finished(orch, run_id)
    return {"client": client, "run_id": run_id, "orch": orch}


@pytest.fixture
def stubs(monkeypatch: pytest.MonkeyPatch) -> Io:
    io = Io()
    monkeypatch.setattr(dl, "io_windows", io)
    monkeypatch.setattr(dl, "hansen_windows", hansen)
    monkeypatch.setattr(dl, "glad_windows", glad)
    real = pv._extract_table

    def extract(ctx: Any, dataset: str, iso3: str | None, fname: str | None = None) -> Any:
        if dataset == "mapspam-2020":
            return spam_table(), "mapspam-2020@test"
        return real(ctx, dataset, iso3, fname)

    monkeypatch.setattr(pv, "_extract_table", extract)
    return io


def fresh_cache(env: dict[str, Any], tmp_path: Any) -> Any:
    _, ctx, _ = env["client"].app.state.services()
    kept = ctx.point_cache
    ctx.point_cache = Cache(LocalStore(tmp_path))
    return ctx, kept


def test_land_use_by_year_and_tree_cover_lost(
    env: dict[str, Any], stubs: Io, tmp_path: Any
) -> None:
    ctx, kept = fresh_cache(env, tmp_path)
    try:
        body = env["client"].get(f"/api/runs/{env['run_id']}/land-change").json()
    finally:
        ctx.point_cache = kept
    lu = body["land_use"]
    assert lu["available"] and lu["years"] == list(dl.IO_YEARS)
    assert lu["polygon"]["2017"]["rangeland"] == 1.0 and lu["polygon"]["2017"]["crops"] == 0.0
    for y in lu["years"]:
        assert sum(lu["polygon"][str(y)].values()) == pytest.approx(1.0, abs=1e-5)
        assert sum(lu["ring"][str(y)].values()) == pytest.approx(1.0, abs=1e-5)
    assert 0.3 < lu["polygon"]["2024"]["crops"] < 0.7
    assert lu["dataset"] == {"id": "io-lulc-annual", "version": "v02-2017-2024"}
    assert lu["provenance"][0]["licence"] == "CC-BY-4.0"
    tl = body["tree_loss"]
    assert tl["available"] and tl["tile"] == "10S_030E"
    p = tl["polygon"]
    assert p["tree_cover_2000_ha"] > 0
    assert p["loss_total_ha"] == pytest.approx(sum(p["loss_ha"].values()), abs=1e-3)
    assert p["loss_ha"]["2010"] == pytest.approx(p["loss_total_ha"])
    assert 0.3 < p["loss_total_ha"] / p["tree_cover_2000_ha"] < 0.7
    assert body["ring_m"] == 2000.0
    g = body["land_use_since_2000"]
    assert g["available"] and g["years"] == [2000, 2005, 2010, 2015, 2020]
    assert g["polygon"]["2000"]["dense short vegetation"] == 1.0
    assert 0.3 < g["polygon"]["2020"]["cropland"] < 0.7
    for y in g["years"]:
        assert sum(g["polygon"][str(y)].values()) == pytest.approx(1.0, abs=1e-5)
    assert g["dataset"] == {"id": "glad-glclu", "version": "GLCLU2000-2020-v2"}
    assert g["provenance"][0]["licence"] == "CC-BY-4.0"
    # both maps read crops on about half the polygon in 2020: no gap of 10 points
    assert body["maps_disagree"]["year"] == 2020
    assert body["maps_disagree"]["threshold_pp"] == 10.0
    assert all(abs(c["gap_pp"]) >= 10 for c in body["maps_disagree"]["classes"])


def test_rings_at_2_5_and_10_km_and_what_became_what(
    env: dict[str, Any], stubs: Io, tmp_path: Any
) -> None:
    """The stub turns the west half of every row from rangeland to crops after 2017."""
    ctx, kept = fresh_cache(env, tmp_path)
    try:
        body = env["client"].get(f"/api/runs/{env['run_id']}/land-change").json()
    finally:
        ctx.point_cache = kept
    assert body["rings_m"] == [2000.0, 5000.0, 10000.0]
    lu = body["land_use"]
    assert list(lu["rings"]) == ["0 to 2 km", "2 to 5 km", "5 to 10 km"]
    # the first ring is the 2 km ring the card already showed, share for share
    assert lu["rings"]["0 to 2 km"] == lu["ring"]
    for ring in lu["rings"].values():
        assert set(ring) == {str(y) for y in dl.IO_YEARS}
        assert ring["2017"]["rangeland"] == 1.0
        for y in lu["years"]:
            assert sum(ring[str(y)].values()) == pytest.approx(1.0, abs=1e-5)
        assert 0.3 < ring["2024"]["crops"] < 0.7
    tr = lu["transitions"]
    assert tr["first_year"] == 2017 and tr["last_year"] == 2024
    flows = {(r["from"], r["to"]): r["area_ha"] for r in tr["polygon"]}
    assert set(flows) == {("rangeland", "rangeland"), ("rangeland", "crops")}
    # the polygon's pixels, 10 m on a side: its area, within the pixels its edge cuts
    site_ha = float(shapely.ops.transform(_utm(), SITE).area) / 1e4
    assert sum(flows.values()) == pytest.approx(site_ha, rel=0.03)
    # what became crops is the 2024 share of crops, in hectares
    assert flows[("rangeland", "crops")] / sum(flows.values()) == pytest.approx(
        lu["polygon"]["2024"]["crops"], abs=0.01
    )
    assert list(tr["rings"]) == list(lu["rings"])
    # each ring's flows grow with the ring's area: 0-2, 2-5 and 5-10 km
    areas = [sum(r["area_ha"] for r in rows) for rows in tr["rings"].values()]
    assert areas[0] < areas[1] < areas[2]
    for rows in tr["rings"].values():
        assert rows == sorted(rows, key=lambda r: (-r["area_ha"], r["from"], r["to"]))


def _utm() -> Any:
    import pyproj

    from gisele.core.geometry import utm_epsg

    c = SITE.centroid
    return pyproj.Transformer.from_crs(
        "EPSG:4326", f"EPSG:{utm_epsg(c.x, c.y)}", always_xy=True
    ).transform


def test_the_crops_within_10_km_as_a_map_layer(
    env: dict[str, Any], stubs: Io, tmp_path: Any
) -> None:
    ctx, kept = fresh_cache(env, tmp_path)
    try:
        crops = env["client"].get(f"/api/runs/{env['run_id']}/land-change").json()["crops"]
    finally:
        ctx.point_cache = kept
    layer = crops["layer"]
    assert layer["type"] == "FeatureCollection" and layer["cell_deg"] == pytest.approx(1 / 12)
    feats = layer["features"]
    assert len(feats) == 2
    by_lon = sorted(feats, key=lambda f: f["geometry"]["coordinates"][0][0][0])
    home, east = by_lon
    assert home["properties"]["t_yr"] == 300.0
    assert home["properties"]["top_crops"] == [
        {"crop": "cassava", "t_yr": 200.0},
        {"crop": "maize", "t_yr": 100.0},
    ]
    assert east["properties"]["top_crops"] == [{"crop": "maize", "t_yr": 50.0}]
    for f in feats:
        ring = f["geometry"]["coordinates"][0]
        assert ring[0] == ring[-1] and len(ring) == 5
        assert ring[1][0] - ring[0][0] == pytest.approx(1 / 12, abs=1e-6)
        assert 0 < f["properties"]["share_in_catchment"] <= 1
    # the table's tonnage is the cells' production times the share counted
    maize = sum(
        next((c["t_yr"] for c in f["properties"]["top_crops"] if c["crop"] == "maize"), 0.0)
        * f["properties"]["share_in_catchment"]
        for f in feats
    )
    by = {r["crop"]: r["t_yr"] for r in crops["rows"]}
    assert maize == pytest.approx(by["maize"], abs=0.2)


def test_the_crops_are_productive_use_v2s_catchment(
    env: dict[str, Any], stubs: Io, tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    # productive use v2 keeps a site's features and its answers: start both empty so its
    # preview reads the same MapSPAM table as the endpoint
    monkeypatch.setattr(pv, "_SITE", OrderedDict())
    monkeypatch.setattr(pv, "_CACHE", OrderedDict())
    ctx, kept = fresh_cache(env, tmp_path)
    try:
        crops = env["client"].get(f"/api/runs/{env['run_id']}/land-change").json()["crops"]
        v2 = env["client"].post(
            f"/api/runs/{env['run_id']}/productive_v2", json={"pins": [], "overrides": {}}
        )
    finally:
        ctx.point_cache = kept
    assert crops["available"] and crops["radius_km"] == 10 and crops["tag"] == "proxy"
    # share-alike data: MapSPAM's licence and IFPRI's attribution go with the tonnages
    assert crops["licence"] == "CC-BY-SA-4.0"
    assert crops["attribution"].startswith("International Food Policy Research Institute")
    by = {r["crop"]: r["t_yr"] for r in crops["rows"]}
    assert set(by) == {"maize", "cassava"}  # the far cell is outside the catchment
    assert v2.status_code == 200, v2.text
    feats = v2.json()["features"]
    maize = feats["maize_t_10km"]
    assert by["maize"] == pytest.approx(float(maize["value"]), abs=0.05)
    assert by["cassava"] == pytest.approx(float(feats["cassava_t_10km"]["value"]), abs=0.05)


def test_the_second_request_is_served_from_the_cache(
    env: dict[str, Any], stubs: Io, tmp_path: Any
) -> None:
    ctx, kept = fresh_cache(env, tmp_path)
    try:
        env["client"].get(f"/api/runs/{env['run_id']}/land-change")
        env["client"].get(f"/api/runs/{env['run_id']}/land-change")
        assert stubs.calls == 1
        keys = [q.parent.name for q in tmp_path.rglob("artefact.json")]
        # land use from each map and tree loss
        assert len(keys) == 3 and all(len(k) == 64 for k in keys)
    finally:
        ctx.point_cache = kept


def test_a_source_that_does_not_answer_is_said_and_the_rest_loads(
    env: dict[str, Any], stubs: Io, tmp_path: Any
) -> None:
    ctx, kept = fresh_cache(env, tmp_path)
    try:
        stubs.fail = True
        body = env["client"].get(f"/api/runs/{env['run_id']}/land-change").json()
    finally:
        ctx.point_cache = kept
    assert not body["land_use"]["available"]
    assert "not reached" in body["land_use"]["note"]
    assert body["tree_loss"]["available"] and body["crops"]["available"]
    assert body["land_use_since_2000"]["available"] and body["maps_disagree"] is None
    assert len(list(tmp_path.rglob("artefact.json"))) == 2  # a failed read is not kept


def test_the_endpoint_runs_no_step_and_moves_nothing(
    env: dict[str, Any], stubs: Io, tmp_path: Any
) -> None:
    orch, rid = env["orch"], env["run_id"]
    before = {b: orch.read(rid, b, "output.json") for b in ("block1", "block2", "block4", "block5")}

    def refuse(*a: Any, **k: Any) -> Any:
        raise AssertionError("the land-change endpoint asked for a step")

    ctx, kept = fresh_cache(env, tmp_path)
    try:
        with pytest.MonkeyPatch.context() as m:
            m.setattr(orch, "start_run", refuse)
            r = env["client"].get(f"/api/runs/{rid}/land-change")
    finally:
        ctx.point_cache = kept
    assert r.status_code == 200
    assert {b: orch.read(rid, b, "output.json") for b in before} == before


def test_an_unknown_run_is_404(env: dict[str, Any]) -> None:
    assert env["client"].get("/api/runs/r_nope/land-change").status_code == 404
