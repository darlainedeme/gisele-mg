"""Country mini-grid lists in their own catalogue, outside stored runs."""

from __future__ import annotations

import hashlib
import io
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, cast

import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from pyproj import Geod, Transformer
from shapely.geometry.base import BaseGeometry
from shapely.ops import transform

from gisele.core.types import Artefact, FeatureSet, Mode, Status, Tag
from gisele.data import geoparquet, layout
from gisele.data.adapters import MEMO, DataContext, _key_of, provenance
from gisele.data.catalogue import Catalogue, CatalogueEntry, now_iso
from gisele.data.storage import NotFound, ObjectStore, StoreError

NAMESPACE = "catalogue-minigrids-v1"
DATASETS = ("minigrids",)
VERSION = "v1-2026-10-20"
STATUSES = ("existing", "under_development", "planned", "potential")
MERGE_M = 500.0


@dataclass(frozen=True)
class Layer:
    source: str
    source_date: str
    licence: str
    link: str
    tag: Literal["measured", "proxy"]
    status: str | None = None
    status_field: str | None = None
    status_map: Mapping[str, str] = field(default_factory=dict)
    name_field: str | None = None
    operator_field: str | None = None
    capacity_field: str | None = None
    connections_field: str | None = None
    year_field: str | None = None
    potential_customers_field: str | None = None
    default_crs: str = "EPSG:4326"


_LINK = "https://energydata.info/dataset/kenya-overview-of-off-grid-electricity-service-areas"
_PREFIX = "sources/KEN/energydata-grid-20oct/minigrids/"
LAYERS = {
    "KEN": tuple(
        (
            Layer(
                source=source,
                source_date="2017",
                licence="CC0-1.0",
                link=_LINK,
                tag=cast(Literal["measured", "proxy"], tag),
                status_field=status_field,
                status_map=status_map,
                name_field="Name",
                potential_customers_field="Pot_Cust",
                default_crs="EPSG:32737",
            ),
            _PREFIX + filename,
        )
        for source, filename, tag, status_field, status_map in (
            (
                "kplc-existing-minigrids-2017",
                "existing_minigrids.json",
                "measured",
                "Status",
                {"Existing": "existing"},
            ),
            (
                "nreca-minigrids-under-development-2017",
                "minigrid_under_development.json",
                "proxy",
                "Remarks",
                {"Under Development": "under_development"},
            ),
            (
                "nreca-kosap-proposed-minigrids-2017",
                "proposed_kosap_minigrid.json",
                "proxy",
                "Status",
                {"Potential": "planned", "Existing": "existing"},
            ),
        )
    )
}


def load_catalogue(store: ObjectStore | None) -> Catalogue:
    if store is None:
        return Catalogue()
    try:
        body = store.get_bytes(f"{NAMESPACE}/index.parquet")
    except (NotFound, StoreError):
        return Catalogue()
    entries = []
    for row in pq.read_table(pa.BufferReader(body)).to_pylist():
        row["bbox"] = tuple(row["bbox"]) if row.get("bbox") else None
        row["extra"] = json.loads(row.pop("extra_json", None) or "{}")
        entries.append(CatalogueEntry(**{k: v for k, v in row.items() if v is not None}))
    return Catalogue(entries)


def minigrids_catalogue(store: ObjectStore | None) -> Catalogue:
    """The namespace's index, read once a process as the risks namespace's is: the
    verdict, the Context page and the risk register ask for it on every page load."""
    where = store.uri("") if store is not None else "none"
    cat: Catalogue = MEMO.get(
        ("minigrids-catalogue", NAMESPACE, where), lambda: load_catalogue(store)
    )
    return cat


def publish(store: ObjectStore, entries: list[CatalogueEntry]) -> Catalogue:
    """Publish only in this namespace and check that the index keeps every entry."""
    cat = load_catalogue(store)
    want = {(e.dataset_id, e.version, e.iso3) for e in cat.entries + entries}
    for e in entries:
        if e.dataset_id not in DATASETS:
            raise ValueError(f"{e.dataset_id} is not a minigrids dataset")
        cat.add(e)
        key = f"{NAMESPACE}/{e.dataset_id}/{e.version}" + (f"-{e.iso3}" if e.iso3 else "")
        store.put_bytes(
            key + ".json",
            json.dumps(e.stac(), indent=2, sort_keys=True).encode(),
            "application/json",
        )
    sink = pa.BufferOutputStream()
    pq.write_table(cat.index_table(), sink, compression="zstd")
    store.put_bytes(
        f"{NAMESPACE}/index.parquet", sink.getvalue().to_pybytes(), "application/octet-stream"
    )
    after = load_catalogue(store)
    have = {(e.dataset_id, e.version, e.iso3) for e in after.entries}
    if have != want:
        raise RuntimeError(f"minigrids index check failed: missing {sorted(map(str, want - have))}")
    with MEMO._lock:
        MEMO._data.pop(("minigrids-catalogue", NAMESPACE, store.uri("")), None)
    return after


def read_points(data: bytes, layer: Layer) -> list[tuple[BaseGeometry, dict[str, Any]]]:
    body = json.loads(data)
    sr = body.get("spatialReference") or {}
    crs = (body.get("crs") or {}).get("properties", {}).get("name")
    if not crs:
        wkid = sr.get("latestWkid") or sr.get("wkid")
        crs = f"EPSG:{wkid}" if wkid else layer.default_crs
    if "crs84" in str(crs).lower():
        crs = "OGC:CRS84"
    project = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform
    out = []
    for f in body.get("features", []):
        geom = f.get("geometry")
        if not geom:
            continue
        g = shapely.Point(geom["x"], geom["y"]) if "x" in geom else shapely.geometry.shape(geom)
        g = transform(project, g)
        if not g.is_empty and g.geom_type in ("Point", "Polygon", "MultiPolygon"):
            out.append((g, f.get("attributes") or f.get("properties") or {}))
    return out


def _status(layer: Layer, props: Mapping[str, Any]) -> str | None:
    status = layer.status or layer.status_map.get(str(props.get(layer.status_field or "")))
    return status if status in STATUSES else None


_SCHEMA = pa.schema(
    [
        ("id", pa.string()),
        ("geometry", pa.binary()),
        ("bbox", geoparquet.BBOX_TYPE),
        ("service_area", pa.binary()),
        ("name", pa.string()),
        ("operator", pa.string()),
        ("status", pa.string()),
        ("capacity_kw", pa.float64()),
        ("technology", pa.string()),
        ("connections", pa.int64()),
        ("potential_customers", pa.int64()),
        ("year", pa.int64()),
        ("source", pa.string()),
        ("source_date", pa.string()),
        ("licence", pa.string()),
        ("link", pa.string()),
        ("tag", pa.string()),
    ]
)


def build(iso3: str, inputs: Sequence[tuple[Layer, bytes]]) -> pa.Table:
    rows: list[dict[str, Any]] = []
    points: list[shapely.Point] = []
    for layer, body in inputs:
        for i, (g, props) in enumerate(read_points(body, layer)):
            status = _status(layer, props)
            if status is None:
                continue
            area = g if g.geom_type in ("Polygon", "MultiPolygon") else None
            point = g.representative_point() if area is not None else g

            assert isinstance(point, shapely.Point)

            def val(name: str | None, props: Mapping[str, Any] = props) -> Any:
                return props.get(name) if name else None

            rows.append(
                {
                    "id": f"{layer.source}:{i}",
                    "geometry": shapely.to_wkb(point),
                    "bbox": dict(zip(geoparquet.BBOX_FIELDS, point.bounds, strict=True)),
                    "service_area": shapely.to_wkb(area) if area is not None else None,
                    "name": val(layer.name_field),
                    "operator": val(layer.operator_field),
                    "status": status,
                    "capacity_kw": val(layer.capacity_field),
                    "technology": props.get("technology"),
                    "connections": val(layer.connections_field),
                    "potential_customers": val(layer.potential_customers_field),
                    "year": val(layer.year_field),
                    "source": layer.source,
                    "source_date": layer.source_date,
                    "licence": layer.licence,
                    "link": layer.link,
                    "tag": layer.tag,
                }
            )
            points.append(point)
    # Connected groups retain the first input's attributes, including its location.
    roots = list(range(len(rows)))

    def root(i: int) -> int:
        while roots[i] != i:
            i = roots[i]
        return i

    geod = Geod(ellps="WGS84")
    for i, a in enumerate(points):
        for j in range(i):
            b = points[j]
            if (
                rows[i]["status"] == rows[j]["status"]
                and geod.inv(a.x, a.y, b.x, b.y)[2] <= MERGE_M
            ):
                ri, rj = root(i), root(j)
                roots[max(ri, rj)] = min(ri, rj)
    merged: dict[int, dict[str, Any]] = {}
    for i, row in enumerate(rows):
        k = root(i)
        if k not in merged:
            merged[k] = dict(row)
        else:
            keep = merged[k]
            keep["source"] = "; ".join(dict.fromkeys([*keep["source"].split("; "), row["source"]]))
            keep["source_date"] = max(keep["source_date"], row["source_date"])
            if row["tag"] == "measured":
                keep["tag"] = "measured"
    return pa.Table.from_pylist(sorted(merged.values(), key=lambda r: r["id"]), schema=_SCHEMA)


def run(
    public: ObjectStore,
    private: ObjectStore,
    iso3: str,
    layers: Sequence[tuple[Layer, str]] | None = None,
    log: Callable[[str], None] = print,
) -> list[CatalogueEntry]:
    iso3 = iso3.upper()
    selected = LAYERS.get(iso3, ()) if layers is None else layers
    if not selected:
        raise ValueError(f"no mini-grid layers configured for {iso3}")
    inputs = [(layer, private.get_bytes(key)) for layer, key in selected]
    table = build(iso3, inputs)
    sources: dict[str, dict[str, Any]] = {}
    for layer, body in inputs:
        summary = sources.setdefault(
            layer.source,
            {
                "source": layer.source,
                "source_date": layer.source_date,
                "licence": layer.licence,
                "link": layer.link,
                "tag": layer.tag,
                "features": 0,
            },
        )
        summary["features"] += sum(
            _status(layer, props) is not None for _, props in read_points(body, layer)
        )
    key = layout.extract(iso3, "minigrids", VERSION, "minigrids.parquet")
    body = geoparquet.to_bytes(table, hilbert=False)
    public.put_bytes(key, body, "application/octet-stream")
    entry = CatalogueEntry(
        dataset_id="minigrids",
        version=VERSION,
        iso3=iso3,
        released=max(layer.source_date for layer, _ in inputs),
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=public.uri(key),
        format="geoparquet",
        crs="EPSG:4326",
        licence="; ".join(dict.fromkeys(layer.licence for layer, _ in inputs)),
        attribution="; ".join(sources),
        checksum=hashlib.sha256(body).hexdigest(),
        size_bytes=len(body),
        extra={"sources": list(sources.values())},
    )
    publish(public, [entry])
    log(f"{iso3}: {table.num_rows} mini-grids from {len(sources)} sources")
    return [entry]


def fetch(ctx: DataContext, iso3: str) -> Artefact[FeatureSet]:
    entry = minigrids_catalogue(ctx.public).current("minigrids", iso3)
    if entry is None or ctx.public is None:
        return Artefact(
            payload=FeatureSet.empty(),
            provenance=(),
            status=Status.UNAVAILABLE,
            note=f"no mini-grid list for {iso3}",
        )

    def load() -> FeatureSet:
        assert ctx.public is not None
        table = pq.read_table(io.BytesIO(ctx.public.get_bytes(_key_of(ctx.public, entry.uri))))
        return geoparquet.from_arrow(table)

    fs: FeatureSet = MEMO.get(("minigrids", entry.uri, entry.version, entry.checksum or ""), load)
    prov = provenance(
        "minigrids", entry.version, Mode.MIRROR, entry.uri, checksum=entry.checksum, tag=Tag.PROXY
    ).model_copy(update={"licence": entry.licence, "attribution": entry.attribution})
    art = Artefact(payload=fs, provenance=(prov,))
    ctx.ledger.record_artefact(art)
    return art
