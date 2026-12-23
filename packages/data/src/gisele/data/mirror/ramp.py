"""RAMP load-demand archetypes: the household, health-facility and school hourly series block 3
builds its load from.

Stevanato (2026), "Load-demand archetypes for rural users in Sub-Saharan
Africa", v1.0.0, Zenodo, doi 10.5281/zenodo.22832973, data CC BY 4.0, code
EUPL-1.2. The record holds 106 synthetic RAMP series: 100 household archetypes
(4 cooling regimes x 5 latitude zones x 5 wealth tiers, W per 100 households),
5 health-facility tiers and a rural primary school (W per facility), each 8760
hours of a synthetic 365-day year in local solar time.

The mirror copies the hourly CSVs and the classification tables byte for byte
(checked against the record's md5) under `tables/ramp-archetypes/<version>/`,
and adds small float32 Parquet files a site reads: one per cooling regime and
latitude zone with the five household tiers (about 230 KB each), and one with
the facility and school columns. The minute-resolution archive (167 MB) and the
RAMP input workbooks are not mirrored, block 3 does not use them.
"""

from __future__ import annotations

import hashlib
import io
from typing import Any

import httpx
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from gisele.core.types import Mode
from gisele.data import layout
from gisele.data.catalogue import CatalogueEntry, now_iso
from gisele.data.mirror.common import Log
from gisele.data.sources import source
from gisele.data.storage import ObjectStore

DATASET = "ramp-archetypes"
RECORD = 22832973
DOI = "10.5281/zenodo.22832973"
VERSION = f"1.0.0-zenodo-{RECORD}"
RELEASED = "2026-09-18"
API = f"https://zenodo.org/api/records/{RECORD}"
HOURLY = ("households_hourly.csv", "health_facilities_hourly.csv", "school_hourly.csv")
METADATA = (
    "archetype_index.csv",
    "household_tiers.csv",
    "health_facility_tiers.csv",
    "facility_type_crosswalk.csv",
    "latitude_zones.csv",
    "cooling_regimes.csv",
    "data_dictionary.csv",
    "regeneration_check.csv",
    "reproducibility_check.csv",
    "README.md",
    "LICENSE.md",
    "CHANGELOG.md",
    "CITATION.cff",
)
COOLING = ("NC", "AY", "OM", "AS")
ZONES = ("F1", "F2", "F3", "F4", "F5")
TIERS = ("T1", "T2", "T3", "T4", "T5")
FACILITIES = ("HF_T1", "HF_T2", "HF_T3", "HF_T4", "HF_T5", "SCH_T1")
HOURS = 8760


def household_file(cooling: str, zone: str) -> str:
    return f"households_{cooling}_{zone}.parquet"


FACILITY_FILE = "facilities.parquet"


def household_columns(cooling: str, zone: str) -> list[str]:
    return [f"HH_{cooling}_{zone}_{t}" for t in TIERS]


def _parquet(table: pa.Table, columns: list[str]) -> bytes:
    out = pa.table({c: table[c].cast(pa.float32()) for c in columns})
    if out.num_rows != HOURS:
        raise ValueError(f"expected {HOURS} hours, found {out.num_rows}")
    sink = io.BytesIO()
    pq.write_table(out, sink, compression="zstd", row_group_size=HOURS)
    return sink.getvalue()


def derived_files(tables: dict[str, pa.Table]) -> dict[str, bytes]:
    """The per-group Parquet files a site reads, from the three hourly tables."""
    hh = tables["households_hourly.csv"]
    files = {
        household_file(c, z): _parquet(hh, household_columns(c, z)) for c in COOLING for z in ZONES
    }
    hf, sch = tables["health_facilities_hourly.csv"], tables["school_hourly.csv"]
    both = pa.table({**{c: hf[c] for c in FACILITIES[:5]}, "SCH_T1": sch["SCH_T1"]})
    files[FACILITY_FILE] = _parquet(both, list(FACILITIES))
    return files


def read_csv(body: bytes) -> pa.Table:
    return pacsv.read_csv(pa.BufferReader(body))


def run(store: ObjectStore, iso3: str | None = None, log: Log = print) -> dict[str, Any]:
    with httpx.Client(timeout=300, follow_redirects=True) as client:
        record = client.get(API).raise_for_status().json()
        files = {f["key"]: f for f in record["files"]}
        bodies: dict[str, bytes] = {}
        for name in HOURLY + METADATA:
            meta = files[name]
            body = client.get(meta["links"]["self"]).raise_for_status().content
            algo, _, want = str(meta["checksum"]).partition(":")
            got = hashlib.new(algo, body).hexdigest()
            if got != want:
                raise ValueError(f"{name}: {algo} {got} does not match the record's {want}")
            bodies[name] = body
    licence = str(record["metadata"].get("license", {}).get("id", "cc-by-4.0"))
    published = str(record["metadata"].get("publication_date", RELEASED))
    log(f"zenodo {RECORD}: {len(bodies)} files, published {published}, licence {licence}")
    sums: dict[str, str] = {}
    for name, body in bodies.items():
        key = layout.table(DATASET, VERSION, name)
        kind = "text/csv" if name.endswith(".csv") else "text/plain"
        store.put_bytes(key, body, kind)
        sums[name] = "sha256:" + hashlib.sha256(body).hexdigest()
    tables = {name: read_csv(bodies[name]) for name in HOURLY}
    derived = derived_files(tables)
    for name, body in derived.items():
        key = layout.table(DATASET, VERSION, name)
        store.put_bytes(key, body, "application/vnd.apache.parquet")
        sums[name] = "sha256:" + hashlib.sha256(body).hexdigest()
    size = sum(len(b) for b in bodies.values()) + sum(len(b) for b in derived.values())
    log(f"  -> {layout.table(DATASET, VERSION, '')} ({size / 1e6:.1f} MB, {len(sums)} files)")
    src = source(DATASET)
    index = layout.table(DATASET, VERSION, "archetype_index.csv")
    entry = CatalogueEntry(
        dataset_id=DATASET,
        version=VERSION,
        iso3=None,
        released=published,
        retrieved=now_iso(),
        mode=Mode.MIRROR,
        uri=store.uri(index),
        format="csv+parquet",
        licence=licence.upper(),
        attribution=src.attribution,
        checksum=sums["archetype_index.csv"],
        size_bytes=size,
        notes=(
            "hourly CSVs and classification tables byte for byte from the Zenodo record, "
            "plus float32 Parquet per cooling regime and latitude zone and one for facilities"
        ),
        extra={
            "doi": DOI,
            "record": RECORD,
            "files": sums,
            "source_md5": {n: files[n]["checksum"] for n in HOURLY + METADATA},
            "household_files": {f"{c}_{z}": household_file(c, z) for c in COOLING for z in ZONES},
            "facility_file": FACILITY_FILE,
        },
    )
    return {
        "entries": [entry.model_dump(mode="json")],
        "info": {"files": len(sums), "bytes": size, "version": VERSION},
    }
