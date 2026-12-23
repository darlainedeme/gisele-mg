"""National grid-lines GeoParquet.

Two sources reachable today:
- OSM power lines through the Overture infrastructure extract: existing lines,
  voltage from the `voltage` tag.
- Gridfinder (Arderne et al. 2020, Zenodo 3628142): the predicted medium-voltage
  network, modelled from night lights and roads.

The World Bank's Africa grid map (2017, existing and planned by voltage) and the
Mozambique transmission network on energydata.info sit on
datacatalogfiles.worldbank.org, which isn't mirrored. They slot in as
more rows with status planned or under construction once it is.

Voltage classes: HV from 50 kV, MV from 1 kV, LV below. A `minor_line` without
a voltage tag is taken as MV (OSM's tagging convention for distribution
lines), marked in `voltage_source`. A `power_line` without a voltage tag stays
unknown rather than being guessed.
"""

from __future__ import annotations

import re
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.formats import gpkg
from gisele.core.types import FeatureSet
from gisele.data import geoparquet, layout
from gisele.data import overture as ov
from gisele.data.mirror.common import Log, entry_for, upload, workdir
from gisele.data.mirror.rasters import _download
from gisele.data.sources import GRIDFINDER_URL, GRIDFINDER_VERSION, OVERTURE_RELEASE
from gisele.data.storage import ObjectStore

HV_KV = 50.0
MV_KV = 1.0
GRID_VERSION = f"v1-{OVERTURE_RELEASE}"
LINE_CLASSES = ("power_line", "minor_line", "cable")
_NUM = re.compile(r"\d+(?:\.\d+)?")


def parse_voltage_kv(text: str | None) -> float | None:
    """Highest voltage in an OSM voltage tag, in kV ("33000;11000" gives 33).

    OSM records volts, so a bare number is volts. A "kV" suffix is honoured.
    """
    if not text:
        return None
    s = str(text).lower()
    values = [float(v) for v in _NUM.findall(s)]
    if not values:
        return None
    v = max(values)
    return v if "kv" in s else v / 1000.0


def voltage_class(kv: float | None, line_class: str | None) -> tuple[str, str]:
    """(voltage class, how it was decided)."""
    if kv is not None:
        if kv >= HV_KV:
            return "HV", "tag"
        if kv >= MV_KV:
            return "MV", "tag"
        return "LV", "tag"
    if line_class == "minor_line":
        return "MV", "assumed:minor_line"
    if line_class == "cable":
        return "MV", "assumed:cable"
    return "unknown", "none"


def osm_lines(infrastructure: pa.Table, iso3: str) -> pa.Table:
    t = infrastructure.filter(
        pc.and_(
            pc.equal(infrastructure.column("subtype"), "power"),
            pc.is_in(infrastructure.column("class"), pa.array(LINE_CLASSES)),
        )
    )
    kv = [parse_voltage_kv(v) for v in t.column("tag_voltage").to_pylist()]
    classes = [voltage_class(k, c) for k, c in zip(kv, t.column("class").to_pylist(), strict=True)]
    n = t.num_rows
    return pa.table(
        {
            "id": pc.binary_join_element_wise("osm:", t.column("id"), ""),
            "geometry": t.column("geometry"),
            "bbox": t.column("bbox"),
            "feature": pa.array(["line"] * n),
            "source": pa.array(["osm"] * n),
            "line_class": t.column("class"),
            "voltage_kv": pa.array(kv, type=pa.float64()),
            "voltage_class": pa.array([c[0] for c in classes]),
            "voltage_source": pa.array([c[1] for c in classes]),
            "status": pa.array(["existing"] * n),
            "modelled": pa.array([False] * n),
            "name": t.column("name"),
            "operator": t.column("tag_operator"),
            "country": pa.array([iso3] * n),
        }
    )


POINT_CLASSES = ("substation", "transformer", "plant")


def osm_points(infrastructure: pa.Table, iso3: str) -> pa.Table:
    """Substations, transformers and power plants, as points (their centroids)."""
    t = infrastructure.filter(
        pc.and_(
            pc.equal(infrastructure.column("subtype"), "power"),
            pc.is_in(infrastructure.column("class"), pa.array(POINT_CLASSES)),
        )
    )
    geoms = shapely.centroid(shapely.from_wkb(t.column("geometry").to_numpy(zero_copy_only=False)))
    fs = FeatureSet(geometry=np.asarray(geoms, dtype=object))
    base = geoparquet.to_arrow(fs)
    kv = [parse_voltage_kv(v) for v in t.column("tag_voltage").to_pylist()]
    n = t.num_rows
    return pa.table(
        {
            "id": pc.binary_join_element_wise("osm:", t.column("id"), ""),
            "geometry": base.column("geometry"),
            "bbox": base.column("bbox"),
            "feature": t.column("class"),
            "source": pa.array(["osm"] * n),
            "line_class": pa.nulls(n, pa.string()),
            "voltage_kv": pa.array(kv, type=pa.float64()),
            "voltage_class": pa.array([voltage_class(k, None)[0] if k else "unknown" for k in kv]),
            "voltage_source": pa.array(["tag" if k else "none" for k in kv]),
            "status": pa.array(["existing"] * n),
            "modelled": pa.array([False] * n),
            "name": t.column("name"),
            "operator": t.column("tag_operator"),
            "country": pa.array([iso3] * n),
        }
    )


def gridfinder_lines(path: str, polygon: BaseGeometry, iso3: str, log: Log) -> pa.Table:
    tables = gpkg.feature_tables(path)
    if not tables:
        raise RuntimeError("gridfinder GeoPackage has no feature table")
    table = tables[0]
    clip = polygon.buffer(ov.BORDER_PAD_DEG, quad_segs=4)
    shapely.prepare(clip)
    geoms: list[Any] = []
    for batch, _cols in gpkg.read_table(path, table, bounds=clip.bounds):
        keep = shapely.intersects(clip, batch)
        geoms.extend(batch[keep])
    log(f"gridfinder: {len(geoms)} lines around {iso3} (table {table.name}, {table.crs})")
    fs = FeatureSet(geometry=np.array(geoms, dtype=object))
    base = geoparquet.to_arrow(fs)
    n = base.num_rows
    return pa.table(
        {
            "id": pa.array([f"gridfinder:{i}" for i in range(n)]),
            "geometry": base.column("geometry"),
            "bbox": base.column("bbox"),
            "feature": pa.array(["line"] * n),
            "source": pa.array(["gridfinder"] * n),
            "line_class": pa.array(["predicted_mv"] * n),
            "voltage_kv": pa.nulls(n, pa.float64()),
            "voltage_class": pa.array(["MV"] * n),
            "voltage_source": pa.array(["model:gridfinder"] * n),
            "status": pa.array(["existing"] * n),
            "modelled": pa.array([True] * n),
            "name": pa.nulls(n, pa.string()),
            "operator": pa.nulls(n, pa.string()),
            "country": pa.array([iso3] * n),
        }
    )


def run(
    store: ObjectStore, iso3: str = "MOZ", release: str = OVERTURE_RELEASE, log: Log = print
) -> dict[str, Any]:
    out = workdir()
    polygon, _ = ov.country_polygon(iso3, release)
    infra_key = layout.extract(iso3, "overture-infrastructure", release, "infrastructure.parquet")
    infra = geoparquet.read_all(store, infra_key)
    osm = osm_lines(infra, iso3)
    log(f"OSM power lines: {osm.num_rows}")
    gf_path = out / "grid.gpkg"
    _download(GRIDFINDER_URL, gf_path, log)
    gf = gridfinder_lines(str(gf_path), polygon, iso3, log)
    points = osm_points(infra, iso3)
    log(f"OSM power points (substations, transformers, plants): {points.num_rows}")
    table = pa.concat_tables([osm, gf, points])
    path = out / "grid_lines.parquet"
    geoparquet.write(
        table,
        path,
        row_group_size=5_000,
        extent=ov.COUNTRY_BOUNDS[iso3],
        metadata={"gisele:iso3": iso3, "gisele:grid_version": GRID_VERSION},
    )
    key = layout.extract(iso3, "grid-lines", GRID_VERSION, "grid_lines.parquet")
    upload(store, key, path, "application/vnd.apache.parquet")
    counts: dict[str, int] = {}
    for src, feat, vc in zip(
        table.column("source").to_pylist(),
        table.column("feature").to_pylist(),
        table.column("voltage_class").to_pylist(),
        strict=True,
    ):
        counts[f"{src}:{feat}:{vc}"] = counts.get(f"{src}:{feat}:{vc}", 0) + 1
    entry = entry_for(
        "grid-lines",
        GRID_VERSION,
        iso3,
        store,
        key,
        path,
        "geoparquet",
        "EPSG:4326",
        _bounds4(polygon),
        notes="OSM power lines (Overture infrastructure) and gridfinder predicted MV",
        extra={
            "counts": counts,
            "gridfinder_version": GRIDFINDER_VERSION,
            "overture_release": release,
        },
    )
    return {"entries": [entry.model_dump(mode="json")], "counts": counts}


def _bounds4(geom: BaseGeometry) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = geom.bounds
    return (float(x0), float(y0), float(x1), float(y1))
