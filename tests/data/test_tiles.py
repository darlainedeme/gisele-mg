"""PMTiles for national layers: the archive, its tiles, and the API's range serving."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import shapely
from fastapi.testclient import TestClient

from gisele.api.app import create_app
from gisele.data import tiles
from gisele.data.adapters import MEMO
from gisele.data.catalogue import CatalogueEntry
from gisele.data.mirror.tiles import grid_tiles, tile_name
from tests.fixtures import synthetic


def _lonlat_tile(z: int, lon: float, lat: float) -> tuple[int, int]:
    n = 1 << z
    x = int((lon + 180) / 360 * n)
    lat_r = np.radians(lat)
    y = int((1 - np.log(np.tan(lat_r) + 1 / np.cos(lat_r)) / np.pi) / 2 * n)
    return x, y


def test_archive_holds_lines_from_min_zoom_and_points_from_their_own(tmp_path: Path) -> None:
    line = shapely.LineString([(34.0, -24.0), (35.0, -24.2)])
    point = shapely.Point(34.5, -24.1)
    out = tmp_path / "t.pmtiles"
    summary = tiles.build_pmtiles(
        np.array([line, point], dtype=object),
        [{"id": "l1", "voltage_class": "MV", "name": None}, {"id": "p1", "feature": "substation"}],
        out,
        layer="grid",
        min_zoom=3,
        max_zoom=9,
        feature_min_zoom=np.array([3, 8]),
    )
    header = tiles.read_header(out.read_bytes())
    assert header["min_zoom"] == 3 and header["max_zoom"] == 9
    assert header["clustered"] is True
    assert summary.per_zoom[3] >= 1 and set(summary.per_zoom) == set(range(3, 10))

    x, y = _lonlat_tile(7, 34.5, -24.1)
    at7 = tiles.read_tile(out, 7, x, y)
    assert at7 is not None
    assert {f["properties"]["id"] for f in at7["grid"]["features"]} == {"l1"}
    x, y = _lonlat_tile(8, 34.5, -24.1)
    at8 = tiles.read_tile(out, 8, x, y)
    assert at8 is not None
    ids = {f["properties"]["id"] for f in at8["grid"]["features"]}
    assert "p1" in ids
    # None properties are dropped, not written as strings
    assert all("name" not in f["properties"] for f in at8["grid"]["features"])
    # a tile far from any feature is absent
    assert tiles.read_tile(out, 9, 0, 0) is None


@pytest.fixture(scope="module")
def client_and_name(tmp_path_factory: pytest.TempPathFactory) -> tuple[TestClient, str, bytes]:
    MEMO.clear()
    ctx = synthetic.build(tmp_path_factory.mktemp("tiles_data"))
    assert ctx.public is not None
    result = grid_tiles(ctx.public, "MOZ", log=lambda _m: None)
    for e in result["entries"]:
        ctx.catalogue.add(CatalogueEntry(**e))
    app = create_app(profile="test", ctx=ctx, home=tmp_path_factory.mktemp("tiles_home"))
    name = tile_name("MOZ", "v1-test")
    whole = ctx.public.get_bytes(f"tiles/{name}.pmtiles")
    return TestClient(app), name, whole


def test_config_lists_the_country_tiles(client_and_name: tuple[TestClient, str, bytes]) -> None:
    client, name, _ = client_and_name
    layers = client.get("/api/config").json()["tiles"]
    assert [t["url"] for t in layers] == [f"/api/tiles/{name}.pmtiles"]
    assert layers[0]["layer"] == "grid"


def test_tiles_are_served_by_byte_range(client_and_name: tuple[TestClient, str, bytes]) -> None:
    client, name, whole = client_and_name
    url = f"/api/tiles/{name}.pmtiles"
    r = client.get(url, headers={"Range": "bytes=0-16383"})
    assert r.status_code == 206
    end = min(16383, len(whole) - 1)
    assert r.headers["content-range"] == f"bytes 0-{end}/{len(whole)}"
    assert r.content == whole[: end + 1]
    assert r.content[:7] == b"PMTiles"
    etag = r.headers["etag"]
    r2 = client.get(url, headers={"Range": f"bytes=10-{len(whole) - 1}"})
    assert r2.status_code == 206 and r2.content == whole[10:]
    assert r2.headers["etag"] == etag
    suffix = client.get(url, headers={"Range": "bytes=-5"})
    assert suffix.status_code == 206 and suffix.content == whole[-5:]
    beyond = client.get(url, headers={"Range": f"bytes={len(whole) + 10}-"})
    assert beyond.status_code == 416
    assert beyond.headers["content-range"] == f"bytes */{len(whole)}"
    assert client.get(url).content == whole
    assert client.get("/api/tiles/..%2Fsecret.pmtiles").status_code == 404
    assert client.get("/api/tiles/nothing-here.pmtiles").status_code == 404
