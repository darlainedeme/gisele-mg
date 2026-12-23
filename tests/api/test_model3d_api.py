"""The 3D village view's reads through the API on the synthetic site: a height for every stored
footprint, measured where the raster reads one and at the storey convention where it does not, the
ground from block 5's elevation model as a Terrarium PNG, both kept, and nothing of the run moving.

The Open Buildings 2.5D reader is replaced by a stub (no network in CI); the DEM is the
synthetic site's own mirror.
"""

from __future__ import annotations

import json
import struct
import zlib
from typing import Any

import numpy as np
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.core.types import RasterWindow
from gisele.data import heights as dh
from gisele.data import resource
from gisele.data.adapters import MEMO
from gisele.data.cache import Cache
from gisele.data.storage import LocalStore
from tests.fixtures import synthetic
from tests.fixtures.runs import wait_finished

LON0, LAT0 = synthetic.LON0, synthetic.LAT0
SITE = shapely.box(LON0 - 0.01, LAT0 - 0.01, LON0 + 0.01, LAT0 + 0.01)


class Reader:
    """A stand-in for Open Buildings 2.5D: one window over every box, at 2 m pixels,
    reading `value` (or raising, to be the bucket not answering)."""

    def __init__(self) -> None:
        self.calls = 0
        self.value = 5.0
        self.fail = False

    def __call__(self, boxes: list[tuple[float, float, float, float]], epsg: int) -> Any:
        self.calls += 1
        if self.fail:
            raise ConnectionError("no answer")
        b = np.asarray(boxes)
        x0, y0, x1, y1 = b[:, 0].min(), b[:, 1].min(), b[:, 2].max(), b[:, 3].max()
        w, h = int(np.ceil((x1 - x0) / 2)) + 1, int(np.ceil((y1 - y0) / 2)) + 1
        data = np.full((h, w), self.value, dtype=np.float32)
        tile = dh.Tile(epsg, x0, y0, x1, y1, "https://example.invalid/tile.tif")
        yield (
            tile,
            RasterWindow(
                data, (2.0, 0.0, float(x0), 0.0, -2.0, float(y1)), f"EPSG:{epsg}", dh.MISSING
            ),
        )


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("m3_data"))
    ctx.point_cache = Cache(LocalStore(tmp_path_factory.mktemp("m3_cache")))
    client = TestClient(
        create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("m3_home"))
    )
    r = client.post(
        "/api/sites", json={"name": "test site", "geometry": shapely.geometry.mapping(SITE)}
    )
    assert r.status_code == 200, r.text
    run_id = r.json()["run"]["run_id"]
    orch, _ctx, registry = client.app.state.services()  # type: ignore[attr-defined]
    wait_finished(orch, run_id)
    layer = json.loads(orch.read(run_id, "block2", "layers", "buildings.json"))
    return {
        "client": client,
        "run_id": run_id,
        "orch": orch,
        "registry": registry,
        "layer": layer,
        "stored": {b: orch.read(run_id, b, "output.json") for b in ("block1", "block2", "block5")},
    }


@pytest.fixture
def reader(monkeypatch: pytest.MonkeyPatch) -> Reader:
    r = Reader()
    monkeypatch.setattr(dh, "windows", r)
    return r


def test_every_footprint_gets_a_measured_height_where_the_raster_reads_one(
    env: dict[str, Any], reader: Reader
) -> None:
    body = env["client"].get(f"/api/runs/{env['run_id']}/model3d").json()
    h = body["heights"]
    ids = [str(f["properties"]["id"]) for f in env["layer"]["features"]]
    assert h["available"] and h["ids"] == ids and len(ids) > 0
    assert h["height_m"] == [5.0] * len(ids) and all(h["measured"])
    assert h["counts"] == {"total": len(ids), "measured": len(ids), "fallback": 0}
    assert h["tags"] == {"measured": "proxy", "fallback": "default"}
    assert h["dataset"] == {
        "id": "open-buildings-25d-temporal",
        "version": "v1-2023-06-30",
        "epoch": "2023-06-30",
    }
    assert h["provenance"][0]["licence"] == "CC-BY-4.0 and ODbL-1.0"


def test_the_second_request_is_served_from_the_cache(
    env: dict[str, Any], reader: Reader, tmp_path: Any
) -> None:
    _, ctx, _ = env["client"].app.state.services()
    kept = ctx.point_cache
    ctx.point_cache = Cache(LocalStore(tmp_path))
    try:
        env["client"].get(f"/api/runs/{env['run_id']}/model3d")
        assert reader.calls == 1
        reader.value = 9.0  # a raster that changed would show if it were read again
        body = env["client"].get(f"/api/runs/{env['run_id']}/model3d").json()
        assert reader.calls == 1 and set(body["heights"]["height_m"]) == {5.0}
        # the key: dataset, version, what the heights were read for, code version
        keys = [p.parent.name for p in tmp_path.rglob("artefact.json")]
        assert len(keys) == 2 and all(len(k) == 64 for k in keys)  # the heights and the ground
    finally:
        ctx.point_cache = kept


def test_the_raster_unreachable_draws_every_building_at_the_convention(
    env: dict[str, Any], reader: Reader, tmp_path: Any
) -> None:
    _, ctx, _ = env["client"].app.state.services()
    kept = ctx.point_cache
    ctx.point_cache = Cache(LocalStore(tmp_path))  # an empty cache, so the read is tried
    try:
        reader.fail = True
        h = env["client"].get(f"/api/runs/{env['run_id']}/model3d").json()["heights"]
        assert not h["available"] and "measured heights unavailable" in h["note"]
        assert set(h["height_m"]) == {3.0} and not any(h["measured"])
        assert h["counts"]["fallback"] == h["counts"]["total"]
        # nothing kept: the next request reads the raster again
        reader.fail = False
        h = env["client"].get(f"/api/runs/{env['run_id']}/model3d").json()["heights"]
        assert h["available"] and set(h["height_m"]) == {5.0}
    finally:
        ctx.point_cache = kept


def decode_png(data: bytes) -> np.ndarray:
    """The RGB pixels of the PNG `model3d.terrarium_png` writes (8 bit, filter 0)."""
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    pos, idat, w, h = 8, b"", 0, 0
    while pos < len(data):
        (n,) = struct.unpack(">I", data[pos : pos + 4])
        kind, body = data[pos + 4 : pos + 8], data[pos + 8 : pos + 8 + n]
        if kind == b"IHDR":
            w, h = struct.unpack(">II", body[:8])
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    raw = np.frombuffer(zlib.decompress(idat), dtype=np.uint8).reshape(h, 1 + 3 * w)
    assert (raw[:, 0] == 0).all()
    return raw[:, 1:].reshape(h, w, 3)


def test_the_ground_is_block_5s_elevation_model_as_terrarium(
    env: dict[str, Any], reader: Reader
) -> None:
    t = env["client"].get(f"/api/runs/{env['run_id']}/model3d").json()["terrain"]
    assert t["available"] and t["exaggeration"] == 1.5
    assert t["dataset"] == {"id": resource.DEM.id, "version": resource.DEM_VERSION}
    w, s, e, n = t["bounds"]
    sx0, sy0, sx1, sy1 = SITE.bounds
    assert w < sx0 and s < sy0 and e > sx1 and n > sy1  # the site, padded
    png = env["client"].get(t["image"])
    assert png.status_code == 200 and png.headers["content-type"] == "image/png"
    rgb = decode_png(png.content).astype(float)
    z = rgb[..., 0] * 256 + rgb[..., 1] + rgb[..., 2] / 256 - 32768
    assert abs(z.min() - t["min_m"]) < 0.1 and abs(z.max() - t["max_m"]) < 0.1


def test_nothing_of_the_run_moves(env: dict[str, Any], reader: Reader) -> None:
    orch, run_id = env["orch"], env["run_id"]
    blocks = [dict(b) for b in env["registry"].get_blocks(run_id)]
    env["client"].get(f"/api/runs/{run_id}/model3d")
    env["client"].get(f"/api/runs/{run_id}/model3d/terrain.png")
    assert {b: orch.read(run_id, b, "output.json") for b in env["stored"]} == env["stored"]
    assert [dict(b) for b in env["registry"].get_blocks(run_id)] == blocks


def test_an_unknown_run_is_404(env: dict[str, Any]) -> None:
    assert env["client"].get("/api/runs/r_nope/model3d").status_code == 404
    assert env["client"].get("/api/runs/r_nope/model3d/terrain.png").status_code == 404


def test_content_is_read_only_and_partial(
    env: dict[str, Any], reader: Reader, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No step runs, a missing bill leaves other pieces intact."""
    orch = env["orch"]

    def forbidden(*args: Any, **kwargs: Any) -> None:
        pytest.fail("the model must not run a step")

    monkeypatch.setattr(orch, "start_run", forbidden)
    monkeypatch.setattr(orch, "_step", forbidden)
    monkeypatch.setattr(orch, "_run_block", forbidden)
    url = f"/api/runs/{env['run_id']}/model3d?lens=planner"
    body = env["client"].get(url).json()
    assert {"heights", "terrain", "poles", "plant", "labels", "donut"} <= body.keys()
    assert all(body[k]["available"] for k in ("poles", "plant", "labels", "donut"))
    if body["donut"]["available"]:
        d = body["donut"]
        assert sum(s["kwh"] for s in d["slices"]) == pytest.approx(d["load_kwh"], rel=0.001)
        assert all(s["source"] and s["tag"] for s in d["slices"])
    read = orch.read

    def missing_bill(run: str, block: str, *parts: str) -> bytes:
        raw = read(run, block, *parts)
        if block.startswith("block7") and parts == ("output.json",):
            out = json.loads(raw)
            out.pop("bill", None)
            return json.dumps(out).encode()
        return raw

    monkeypatch.setattr(orch, "read", missing_bill)
    partial = env["client"].get(url).json()
    assert partial["poles"] == {"available": False, "note": "not stored"}
    for key in ("plant", "labels", "donut"):
        assert partial[key] == body[key]


def test_stored_energy_categories_and_labels() -> None:
    """Explicit design-year accounting, stable labels and fallback."""
    from gisele.api.model3d_content import donut_view, labels_view

    bundle = {
        "buildings": [
            {"id": "school", "customer_class": "public/school", "kwh_day": 6},
            {"id": "home", "customer_class": "residential", "kwh_day": 1},
        ],
        "by_year": [{"year": 6, "residential_kwh": {"p50": 100}, "public_kwh": 20}],
    }
    b4 = {
        "loads": [
            {
                "id": "shop",
                "building_id": "home",
                "activity": "unknown",
                "lon": 1,
                "lat": 2,
                "daily_kwh_year1": 10,
            }
        ],
        "by_year": [{"year": 6, "kwh": {"p50": 80}}],
    }
    b6 = {
        "design_year": 6,
        "energy_kwh": {
            "load": {"value": 240},
            "load_at_meters": {"value": 200},
            "safety_margin": {"value": 20},
            "network_losses": {"value": 20},
        },
    }
    donut = donut_view(bundle, b4, b6)
    assert sum(s["kwh"] for s in donut["slices"]) == pytest.approx(240, rel=0.001)
    assert all(s["source"] and s["tag"] for s in donut["slices"])
    buildings = {
        "features": [
            {
                "properties": {"id": "school"},
                "geometry": shapely.geometry.mapping(shapely.box(0, 0, 1, 1)),
            }
        ]
    }
    labels = labels_view(bundle["buildings"], b4["loads"], buildings)
    assert len(labels["items"]) == 2
    assert labels == labels_view(
        list(reversed(bundle["buildings"])), list(reversed(b4["loads"])), buildings
    )
    assert next(r for r in labels["items"] if r["id"] == "shop")["icon"] == "generic"
