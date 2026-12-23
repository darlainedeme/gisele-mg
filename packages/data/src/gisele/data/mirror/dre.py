"""DRE Atlas settlements: VIDA's official release on Source Cooperative.

VIDA publishes the DRE Atlas settlement data (commissioned by ESMAP, the World
Bank and IFC, CC BY 4.0) as one GeoParquet per country at
`https://data.source.coop/vida/dre-atlas/by_country/country_iso=<ISO3>/`, with a
STAC item beside it. The Mozambique file is 20 MB in a single row group, so a
site read would download all of it (2.2 to 2.5 s measured). The copy in the
public bucket holds the same rows and columns, Hilbert-sorted in row groups of
about 256 KiB, so a site reads a few hundred kilobytes. The release date in the
STAC item (the DRE Atlas 2025 release) is the version; the object's ETag and
last-modified time are recorded too, so a re-published file is noticed.

Settlements serve block 1's third served tier (a mini-grid within the drop
distance, where the country's release carries `distance_to_minigrid`) and the
DRE cross-check, block 0's DRE id, and later block 13's batch lists.
"""

from __future__ import annotations

import hashlib
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from gisele.core.types import Mode
from gisele.data import layout
from gisele.data.catalogue import CatalogueEntry, now_iso
from gisele.data.mirror.common import Log
from gisele.data.mirror.relayout import write_grouped
from gisele.data.overture import COUNTRY_BOUNDS
from gisele.data.sources import source
from gisele.data.storage import ObjectStore

DATASET = "dre-atlas-settlements"
BASE = "https://data.source.coop/vida/dre-atlas/by_country/country_iso={iso3}/{iso3}.{ext}"
FILENAME = "settlements.parquet"


def run(store: ObjectStore, iso3: str = "MOZ", log: Log = print) -> dict[str, Any]:
    item_url = BASE.format(iso3=iso3, ext="json")
    data_url = BASE.format(iso3=iso3, ext="parquet")
    with httpx.Client(timeout=300, follow_redirects=True) as client:
        item = client.get(item_url).raise_for_status().json()
        resp = client.get(data_url).raise_for_status()
    body_in = resp.content
    etag = resp.headers.get("etag", "").strip('"')
    modified = resp.headers.get("last-modified")
    released = str(item["properties"]["datetime"])[:10]
    table = pq.read_table(pa.BufferReader(body_in))
    log(f"{iso3}: {table.num_rows} settlements, {len(body_in) / 1e6:.1f} MB, release {released}")
    columns = table.column_names
    body = write_grouped(
        table,
        COUNTRY_BOUNDS.get(iso3),
        {
            "gisele:source": data_url,
            "gisele:release": released,
            "gisele:etag": etag,
            "gisele:iso3": iso3,
        },
    )
    key = layout.extract(iso3, DATASET, released, FILENAME)
    store.put_bytes(key, body, "application/vnd.apache.parquet")
    groups = pq.ParquetFile(pa.BufferReader(body)).metadata.num_row_groups
    log(f"  -> {key} ({len(body) / 1e6:.1f} MB, {groups} row groups)")
    src = source(DATASET)
    props = item.get("properties", {})
    entry = CatalogueEntry(
        dataset_id=DATASET,
        version=released,
        iso3=iso3,
        released=released,
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=store.uri(key),
        format="geoparquet",
        crs="EPSG:4326",
        bbox=tuple(float(v) for v in item["bbox"]),
        licence=str(props.get("license", src.licence)),
        attribution=src.attribution,
        checksum="sha256:" + hashlib.sha256(body).hexdigest(),
        size_bytes=len(body),
        notes=(
            "VIDA's DRE Atlas release on Source Cooperative, same rows and columns, "
            "Hilbert-sorted in 256 KiB row groups"
        ),
        extra={
            "source_url": data_url,
            "stac_item": item_url,
            "source_etag": etag,
            "source_last_modified": modified,
            "source_sha256": hashlib.sha256(body_in).hexdigest(),
            "rows": table.num_rows,
            "columns": columns,
            "has_minigrid_distance": "distance_to_minigrid" in columns,
            "dre:total_connections": props.get("dre:total_connections"),
            "dre:demand_per_connection": props.get("dre:demand_per_connection"),
        },
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "info": {"rows": table.num_rows, "row_groups": groups, "release": released},
    }
