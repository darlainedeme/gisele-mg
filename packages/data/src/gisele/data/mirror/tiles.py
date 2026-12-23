"""PMTiles for the national map layers.

Lines appear from zoom 3; power points from zoom 8.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import shapely

from gisele.data import geoparquet, layout, tiles
from gisele.data.catalogue import Catalogue
from gisele.data.mirror.common import Log, entry_for, upload, workdir
from gisele.data.storage import ObjectStore

POINT_MIN_ZOOM = 8
PROPS = ("id", "feature", "source", "voltage_class", "voltage_kv", "status", "name")


def tile_name(iso3: str, version: str) -> str:
    return f"grid-lines-{iso3.upper()}-{version}"


def grid_tiles(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    catalogue = Catalogue.load(store)
    grid = catalogue.current("grid-lines", iso3)
    if grid is None:
        raise RuntimeError(f"no grid-lines extract for {iso3}: run the grid mirror first")
    from gisele.data.adapters import _key_of

    table = geoparquet.read_all(store, _key_of(store, grid.uri))
    geoms = shapely.from_wkb(table.column("geometry").to_numpy(zero_copy_only=False))
    cols = {c: table.column(c).to_pylist() for c in PROPS if c in table.column_names}
    props = [{c: cols[c][i] for c in cols} for i in range(table.num_rows)]
    is_point = shapely.get_type_id(geoms) == 0
    min_zoom = np.where(is_point, POINT_MIN_ZOOM, 3)
    out = workdir() / "grid.pmtiles"
    summary = tiles.build_pmtiles(
        geoms,
        props,
        out,
        layer="grid",
        min_zoom=3,
        max_zoom=11,
        feature_min_zoom=min_zoom,
        metadata={
            "attribution": grid.attribution,
            "description": f"Grid lines and power points, {iso3}, from grid-lines {grid.version}",
            "gisele:source": f"grid-lines@{grid.version}",
        },
    )
    log(f"{summary.tiles} tiles, {summary.features} features, {summary.bytes / 1e6:.2f} MB")
    tkey = layout.tile(tile_name(iso3, grid.version))
    upload(store, tkey, out, "application/vnd.pmtiles")
    entry = entry_for(
        "grid-lines-tiles",
        grid.version,
        iso3,
        store,
        tkey,
        out,
        "pmtiles",
        "EPSG:3857",
        grid.bbox,
        notes="vector tiles of the grid-lines extract, layer 'grid', zoom 3 to 11",
        extra={"layer": "grid", "tiles": summary.tiles, "per_zoom": summary.per_zoom},
    )
    return {"entries": [entry.model_dump(mode="json")], "tiles": summary.tiles}
