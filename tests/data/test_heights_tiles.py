"""Open Buildings 2.5D Temporal's tile index: the bucket's Earth Engine manifests read without a
key, a zone's tiles across S2 cells, and the chunks under the footprints only. No network: the
listing and manifests are served by a stub."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from gisele.data import heights as dh


def manifest(prefix: str, origins: list[tuple[float, float]], size: int = 25000) -> dict[str, Any]:
    return {
        "uriPrefix": f"gs://{dh.BUCKET}/v1/geotiffs/{prefix}",
        "tilesets": [
            {
                "id": "a0",
                "sources": [
                    {
                        "uris": [f"_2023_06_30/tile_{i}.tif"],
                        "affineTransform": {
                            "scaleX": 0.5,
                            "translateX": x,
                            "scaleY": -0.5,
                            "translateY": y,
                        },
                        "dimensions": {"width": size, "height": size},
                    }
                    for i, (x, y) in enumerate(origins)
                ],
            }
        ],
    }


NAMES = [
    "v1/manifests/19_EPSG_32737_2023_06_30.json",
    "v1/manifests/1f_EPSG_32737_2023_06_30.json",
    "v1/manifests/19_EPSG_32736_2023_06_30.json",
    "v1/manifests/19_EPSG_32737_2022_06_30.json",
]
MANIFESTS = {
    NAMES[0]: manifest("19a", [(500000.0, 8500000.0)]),
    NAMES[1]: manifest("1fb", [(512500.0, 8500000.0)]),
    NAMES[2]: manifest("19c", [(300000.0, 8500000.0)]),
}


@pytest.fixture
def stub(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    asked: list[str] = []

    def get_json(url: str, params: dict[str, str] | None = None) -> Any:
        asked.append(url)
        if url == dh.LISTING_URL:
            if params and params.get("pageToken"):
                return {"items": [{"name": n} for n in NAMES[2:]]}
            return {"items": [{"name": n} for n in NAMES[:2]], "nextPageToken": "p2"}
        return MANIFESTS[url.removeprefix(dh.BASE_URL)]

    monkeypatch.setattr(dh, "_get_json", get_json)
    dh.manifest_names.cache_clear()
    dh.tiles.cache_clear()
    yield asked
    dh.manifest_names.cache_clear()
    dh.tiles.cache_clear()


def test_one_epoch_of_the_listing_across_pages(stub: list[str]) -> None:
    assert dh.manifest_names() == tuple(sorted(NAMES[:3]))


def test_a_zones_tiles_across_s2_cells_with_their_extent_and_url(stub: list[str]) -> None:
    tiles = dh.tiles(32737)
    assert [(t.x0, t.y0, t.x1, t.y1) for t in tiles] == [
        (500000.0, 8487500.0, 512500.0, 8500000.0),
        (512500.0, 8487500.0, 525000.0, 8500000.0),
    ]
    assert tiles[0].url == f"{dh.BASE_URL}v1/geotiffs/19a_2023_06_30/tile_0.tif"
    assert all(t.epsg == 32737 for t in tiles)
    dh.tiles(32737)
    assert sum(u == dh.LISTING_URL for u in stub) == 2  # two pages, read once


def test_only_the_chunks_under_a_footprint_are_read() -> None:
    tile = dh.Tile(32737, 500000.0, 8487500.0, 512500.0, 8500000.0, "u")
    step = dh.CHUNK_PX * dh.PIXEL_M
    near_corner = (500010.0, 8499980.0, 500020.0, 8499990.0)
    across = (500000.0 + step - 5, 8499980.0, 500000.0 + step + 5, 8499990.0)
    assert dh.chunks([tile], [near_corner]) == [
        (tile, (500000.0, 8500000.0 - step, 500000.0 + step, 8500000.0))
    ]
    assert len(dh.chunks([tile], [across])) == 2
    assert dh.chunks([tile], [(0.0, 0.0, 1.0, 1.0)]) == []
    assert dh.chunks([tile], []) == []


def test_the_last_chunk_is_clipped_to_the_tile() -> None:
    tile = dh.Tile(32737, 0.0, 0.0, 600.0, 600.0, "u")
    cells = [c for _, c in dh.chunks([tile], [(590.0, 1.0, 599.0, 9.0)])]
    assert cells == [(512.0, 0.0, 600.0, 88.0)]
