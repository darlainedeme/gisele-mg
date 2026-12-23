"""Dated grid plans in their own catalogue, outside every stored run's digest."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core.geometry import WGS84, project
from gisele.core.types import Artefact, FeatureSet, Mode, Status, Tag
from gisele.data import geoparquet, layout, tiles
from gisele.data.adapters import MEMO, DataContext, _key_of, provenance
from gisele.data.catalogue import Catalogue, CatalogueEntry
from gisele.data.mirror.common import Log, entry_for, upload, workdir
from gisele.data.storage import NotFound, ObjectStore, StoreError

NAMESPACE = "catalogue-grid-planned-v1"
DATASETS = ("grid-planned", "grid-planned-tiles")
VERSION = "v1-2026-10-20"
STATUSES = ("planned", "under_construction", "under_study")
MV_MAX_KV = 33.0


@dataclass(frozen=True)
class Layer:
    source: str
    source_date: str
    licence: str
    link: str
    status: str | None = None
    status_field: str | None = None
    status_map: dict[str, str] = field(default_factory=dict)
    voltage_field: str | None = None
    name_field: str | None = None
    country_field: str | None = None
    country_value: str | None = None
    source_field: str | None = None
    drop_sources: tuple[str, ...] = ()
    feature: str = "line"
    default_crs: str = "EPSG:4326"
    year_start_field: str | None = None
    year_end_field: str | None = None


WB_LINK = (
    "https://energydata.info/dataset/africa-electricity-transmission-and-distribution-grid-map-2017"
)
LAYERS: dict[str, tuple[tuple[Layer, str], ...]] = {
    iso3: (
        (
            Layer(
                source="worldbank-africa-grid-20170906",
                source_date="2017-09-06",
                licence="CC-BY-4.0",
                link=WB_LINK,
                status_field="status",
                status_map={"Planned": "planned", "Construction": "under_construction"},
                voltage_field="voltage_kV",
                country_field="country",
                country_value=country,
                source_field="source",
                drop_sources=("REA",) if iso3 == "UGA" else (),
            ),
            "sources/grid-planned/worldbank-africa-grid-20170906/africagrid20170906planned.geojson",
        ),
    )
    for iso3, country in {
        "MOZ": "Mozambique",
        "UGA": "Uganda",
        "KEN": "Kenya",
        "RWA": "Rwanda",
        "NGA": "Nigeria",
    }.items()
}
for _file, _mapping, _voltage, _name, _feature in (
    ("distribution_lines_2016_proposed", {"Proposed": "planned"}, "Voltage", "Line_Name", "line"),
    (
        "distribution_lines_2016_under_construction",
        {"Under construction": "under_construction"},
        "Voltage",
        "Line_Name",
        "line",
    ),
    ("transmission_lines_planned", {"Planned": "planned"}, "Voltage_kV", "Name", "line"),
    (
        "transmission_substations_under_construction",
        {"Under Construction": "under_construction"},
        "Voltage",
        "Name",
        "substation",
    ),
):
    LAYERS["UGA"] += (
        (
            Layer(
                source="uga-energy-gis-working-group-2016",
                source_date="2016-10-03",
                licence="CC-BY-4.0",
                link="https://energydata.info/dataset/"
                + {
                    "distribution_lines_2016_proposed": "distribution-lines-2016-proposed",
                    "distribution_lines_2016_under_construction": (
                        "distribution-lines-2016-under-construction"
                    ),
                    "transmission_lines_planned": "transmission-lines-2016-planned",
                    "transmission_substations_under_construction": (
                        "transmission-substations-2016-under-construction"
                    ),
                }[_file],
                status_field="Status",
                status_map=_mapping,
                voltage_field=_voltage,
                name_field=_name,
                feature=_feature,
                year_start_field="Year_start" if _file == "transmission_lines_planned" else None,
                year_end_field="Year_end" if _file == "transmission_lines_planned" else None,
            ),
            f"sources/UGA/energydata-grid-20oct/{_file}.geojson",
        ),
    )

# Kenya's least-cost grid expansion projects: NRECA's planning work of 2017-18 for KOSAP and the
# 2018 KNES, 7,341 lines of 33 and 11 kV primary distribution, published only as a file geodatabase.
KENYA_GRID_EXPANSION = (
    Layer(
        source="ken-grid-expansion-nreca-2018",
        source_date="2020-08-10",
        licence="CC0-1.0",
        link="https://energydata.info/dataset/kenya-grid-expansion",
        status="under_study",
        voltage_field="voltage_kv",
        name_field="project_na",
    ),
    "sources/KEN/energydata-grid-20oct/grid/potential-grid-expansion-projects_ke.lines.geojson",
)
LAYERS["KEN"] += (KENYA_GRID_EXPANSION,)

# who each source credits, for the map's attribution: an entry's own attribution is the
# dataset's registry line (`sources.py`), the same for every country, so the map names the
# sources that gave the country's lines instead (Kenya's are NRECA's, not the World Bank's)
CREDIT: dict[str, str] = {
    "worldbank-africa-grid-20170906": "World Bank Group",
    "uga-energy-gis-working-group-2016": "Uganda Energy Sector GIS Working Group (GIZ)",
    "ken-grid-expansion-nreca-2018": "NRECA for Kenya's KOSAP and KNES 2018 (CC0)",
}


def attribution_of(entry: CatalogueEntry) -> str:
    """The credit for a country's planned grid: each source that gave it a line, in the
    entry's order, else the entry's own attribution (a source with no credit listed keeps
    its id, so nothing goes uncredited)."""
    credits = [
        CREDIT.get(str(s.get("source")), str(s.get("source")))
        for s in entry.extra.get("sources") or []
        if isinstance(s, dict) and int(s.get("features") or 0) > 0
    ]
    return "; ".join(dict.fromkeys(credits)) or entry.attribution


# a country whose layers changed after v1 gets its own version, so a published version's
# content never changes; the others stay at VERSION
VERSIONS: dict[str, str] = {"KEN": "v2-2026-10-31"}


def version_for(iso3: str) -> str:
    return VERSIONS.get(iso3.upper(), VERSION)


def tile_name(iso3: str, version: str) -> str:
    return f"grid-planned-{iso3.upper()}-{version}"


def load_catalogue(store: ObjectStore | None) -> Catalogue:
    if store is None:
        return Catalogue()
    try:
        data = store.get_bytes(f"{NAMESPACE}/index.parquet")
    except (NotFound, StoreError):
        return Catalogue()
    entries = []
    for row in pq.read_table(pa.BufferReader(data)).to_pylist():
        row["bbox"] = tuple(row["bbox"]) if row.get("bbox") else None
        row["extra"] = json.loads(row.pop("extra_json", None) or "{}")
        entries.append(CatalogueEntry(**{k: v for k, v in row.items() if v is not None}))
    return Catalogue(entries)


def planned_catalogue(store: ObjectStore | None) -> Catalogue:
    """The namespace's index, read once a process as the risks namespace's is: /api/config
    lists its tiles on every page load, so it must not cost a bucket read each time."""
    where = store.uri("") if store is not None else "none"
    cat: Catalogue = MEMO.get(
        ("grid-planned-catalogue", NAMESPACE, where), lambda: load_catalogue(store)
    )
    return cat


def publish(store: ObjectStore, entries: list[CatalogueEntry]) -> Catalogue:
    """Write only the plans namespace and verify that its index keeps every entry."""
    before = load_catalogue(store)
    old = {(e.dataset_id, e.version, e.iso3) for e in before.entries}
    for e in entries:
        if e.dataset_id not in DATASETS:
            raise ValueError(f"{e.dataset_id} is not a grid-planned dataset")
        before.add(e)
        key = f"{NAMESPACE}/{e.dataset_id}/{e.version}" + (f"-{e.iso3}" if e.iso3 else "") + ".json"
        store.put_bytes(
            key, json.dumps(e.stac(), indent=2, sort_keys=True).encode(), "application/json"
        )
    sink = pa.BufferOutputStream()
    pq.write_table(before.index_table(), sink, compression="zstd")
    store.put_bytes(
        f"{NAMESPACE}/index.parquet", sink.getvalue().to_pybytes(), "application/octet-stream"
    )
    after = load_catalogue(store)
    have = {(e.dataset_id, e.version, e.iso3) for e in after.entries}
    want = old | {(e.dataset_id, e.version, e.iso3) for e in entries}
    if have != want:
        raise RuntimeError(
            f"grid-planned index check failed: missing {sorted(map(str, want - have))}"
        )
    with MEMO._lock:
        MEMO._data.pop(("grid-planned-catalogue", NAMESPACE, store.uri("")), None)
    return after


def read_geojson(data: bytes) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(data[: data.rfind(b"}") + 1])
    return out


def parse_kv(raw: object) -> float | None:
    if isinstance(raw, (int, float)):
        value = float(raw)
    else:
        numbers = re.findall(r"\d+(?:\.\d+)?", str(raw or ""))
        value = max(map(float, numbers), default=0.0)
    return value if value != 0 and math.isfinite(value) else None


def _year(raw: object) -> int | None:
    try:
        return int(str(raw)) if raw is not None and str(raw).strip() else None
    except ValueError:
        return None


def build(iso3: str, inputs: Sequence[tuple[Layer, bytes]]) -> pa.Table:
    rows: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for layer, data in inputs:
        fc = read_geojson(data)
        crs = (fc.get("crs") or {}).get("properties", {}).get("name") or layer.default_crs
        for feature in fc.get("features", []):
            p = feature.get("properties") or {}
            if layer.country_field and p.get(layer.country_field) != layer.country_value:
                continue
            if layer.source_field and p.get(layer.source_field) in layer.drop_sources:
                continue
            status = layer.status or layer.status_map.get(str(p.get(layer.status_field or "")))
            if status not in STATUSES or feature.get("geometry") is None:
                continue
            geom = project(shapely.geometry.shape(feature["geometry"]), crs, WGS84)
            if geom.is_empty:
                continue
            kv = parse_kv(p.get(layer.voltage_field))
            # Content ids keep separate files' OBJECTIDs apart and survive row reordering.
            identity = json.dumps([iso3.upper(), layer.link, feature], sort_keys=True).encode()
            base = f"{layer.source}:{hashlib.sha256(identity).hexdigest()[:24]}"
            n = counts.get(base, 0)
            counts[base] = n + 1
            rows.append(
                {
                    "id": f"{base}:{n}",
                    "geometry": shapely.to_wkb(geom),
                    "feature": layer.feature,
                    "status": status,
                    "voltage_kv": kv,
                    "voltage_class": "unknown" if kv is None else "MV" if kv <= MV_MAX_KV else "HV",
                    "name": p.get(layer.name_field),
                    "source": layer.source,
                    "source_date": layer.source_date,
                    "licence": layer.licence,
                    "link": layer.link,
                    "year_start": _year(p.get(layer.year_start_field)),
                    "year_end": _year(p.get(layer.year_end_field)),
                }
            )
    rows.sort(key=lambda r: r["id"])
    fields = {
        "id": pa.string(),
        "geometry": pa.binary(),
        "feature": pa.string(),
        "status": pa.string(),
        "voltage_kv": pa.float64(),
        "voltage_class": pa.string(),
        "name": pa.string(),
        "source": pa.string(),
        "source_date": pa.string(),
        "licence": pa.string(),
        "link": pa.string(),
        "year_start": pa.int64(),
        "year_end": pa.int64(),
    }
    table = pa.table({k: pa.array([r[k] for r in rows], type=t) for k, t in fields.items()})
    geoms = shapely.from_wkb(table.column("geometry").to_numpy())
    return table.append_column("bbox", geoparquet.bbox_array(geoms))


def _empty_tiles(path: Path, attribution: str) -> None:
    """Keep a country with no source features publishable, without inventing a line."""
    import mapbox_vector_tile
    from pmtiles.tile import Compression, TileType
    from pmtiles.writer import Writer

    with path.open("wb") as stream:
        writer: Any = Writer(stream)  # type: ignore[no-untyped-call]
        writer.write_tile(
            0,
            gzip.compress(mapbox_vector_tile.encode({"name": "planned", "features": []}), mtime=0),
        )
        writer.finalize(
            {
                "tile_type": TileType.MVT,
                "tile_compression": Compression.GZIP,
                "min_zoom": 0,
                "max_zoom": 0,
                "min_lon_e7": 0,
                "min_lat_e7": 0,
                "max_lon_e7": 0,
                "max_lat_e7": 0,
                "center_zoom": 0,
                "center_lon_e7": 0,
                "center_lat_e7": 0,
            },
            {"attribution": attribution, "vector_layers": [{"id": "planned", "fields": {}}]},
        )


def run(
    public: ObjectStore,
    private: ObjectStore,
    iso3: str,
    layers: Sequence[tuple[Layer, str]] | None = None,
    log: Log = print,
) -> list[CatalogueEntry]:
    iso3 = iso3.upper()
    inputs = [
        (layer, private.get_bytes(key))
        for layer, key in (LAYERS[iso3] if layers is None else layers)
    ]
    table = build(iso3, inputs)
    root = workdir()
    path = root / "grid_planned.parquet"
    geoparquet.write(table, path)
    key = layout.extract(iso3, "grid-planned", version_for(iso3), path.name)
    upload(public, key, path, "application/vnd.apache.parquet")
    rows = table.to_pylist()
    sources: dict[str, dict[str, Any]] = {}
    for layer, _ in inputs:
        sources.setdefault(
            layer.source,
            {
                "source": layer.source,
                "source_date": layer.source_date,
                "licence": layer.licence,
                "link": layer.link,
                "features": sum(row["source"] == layer.source for row in rows),
            },
        )
    released = max((layer.source_date for layer, _ in inputs), default=None)
    geoms = shapely.from_wkb(table.column("geometry").to_numpy())
    bounds = tuple(float(x) for x in shapely.total_bounds(geoms)) if rows else ()
    bbox = (bounds[0], bounds[1], bounds[2], bounds[3]) if rows else None
    version = version_for(iso3)
    entry = entry_for(
        "grid-planned",
        version,
        iso3,
        public,
        key,
        path,
        "geoparquet",
        "EPSG:4326",
        bbox,
        released=released,
        extra={"sources": list(sources.values())},
    )
    tile_path = root / "planned.pmtiles"
    props = [
        {
            k: row[k]
            for k in (
                "id",
                "feature",
                "status",
                "voltage_class",
                "voltage_kv",
                "source",
                "source_date",
            )
        }
        for row in rows
    ]
    if rows:
        summary = tiles.build_pmtiles(
            geoms, props, tile_path, layer="planned", metadata={"attribution": entry.attribution}
        )
        count = summary.tiles
    else:
        _empty_tiles(tile_path, entry.attribution)
        count = 1
    tile_key = layout.tile(tile_name(iso3, version))
    upload(public, tile_key, tile_path, "application/vnd.pmtiles")
    tile_entry = entry_for(
        "grid-planned-tiles",
        version,
        iso3,
        public,
        tile_key,
        tile_path,
        "pmtiles",
        "EPSG:3857",
        bbox,
        released=released,
        extra={"layer": "planned"},
    )
    publish(public, [entry, tile_entry])
    log(f"{iso3}: {table.num_rows} grid-planned features, {count} tiles")
    return [entry, tile_entry]


def fetch(ctx: DataContext, iso3: str) -> Artefact[FeatureSet]:
    iso3 = iso3.upper()
    entry = planned_catalogue(ctx.public).current("grid-planned", iso3)
    if entry is None or ctx.public is None:
        return Artefact(
            payload=FeatureSet(geometry=np.array([], dtype=object)),
            provenance=(),
            status=Status.UNAVAILABLE,
            note=f"no grid-planned layer for {iso3}",
        )
    store = ctx.public
    table: pa.Table = MEMO.get(
        ("grid-planned", store.uri(""), iso3, entry.version),
        lambda: geoparquet.read_all(store, _key_of(store, entry.uri)),
    )
    return Artefact(
        payload=geoparquet.from_arrow(table),
        provenance=(
            provenance(
                "grid-planned",
                entry.version,
                Mode.MIRROR,
                entry.uri,
                checksum=entry.checksum,
                tag=Tag.PROXY,
            ),
        ),
    )
