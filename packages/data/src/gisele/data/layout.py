"""Bucket layout, one place for every key the tool reads or writes.

Public bucket (`GISELE_S3_PUBLIC_BUCKET`), the prepared layers:

    catalogue/index.parquet the catalogue index catalogue/<dataset_id>/<version>.json one STAC-style
    entry per dataset version extracts/<ISO3>/<dataset_id>/<version>/... per-country mirrors
    (Overture, rasters, grid) precompute/<ISO3>/<version>/buildings/... per-building table,
    partitioned by H3 res 5 precompute/<ISO3>/<version>/cells/... per-cell table (H3 res 8), same
    partitions tiles/<name>.pmtiles map tiles country/<version>/table.parquet the country table
    tables/<dataset_id>/<version>/<file> published tables (productive-use types, costs)

Private bucket (`GISELE_S3_PRIVATE_BUCKET`):

    runs/<run_id>/manifest.json site, parameters, versions, code, seed runs/<run_id>/<block>/...
    typed outputs per block cache/<key>/... adapter and block cache smoke/... objects written by
    a smoke check sites/<site_hash>/... what is computed once per polygon
    report-cache/<run_id>/... a done run's reports as built, per deploy
    answer-cache/<run_id>/... a done run's page answers and register
"""

from __future__ import annotations

CATALOGUE = "catalogue"
# productive use v2's own catalogue: its datasets never enter the shared index a default run reads
PRODUCTIVE_V2_CATALOGUE = "catalogue-productive-v2"
EXTRACTS = "extracts"
PRECOMPUTE = "precompute"
TILES = "tiles"
COUNTRY = "country"
TABLES = "tables"
RUNS = "runs"
CACHE = "cache"
SITES = "sites"
# block 13's batches: plan, log and portfolio table per batch
BATCHES = "batches"

PUBLIC_PREFIXES = (CATALOGUE, EXTRACTS, PRECOMPUTE, TILES, COUNTRY, TABLES, PRODUCTIVE_V2_CATALOGUE)
PRIVATE_PREFIXES = (RUNS, CACHE, SITES, BATCHES)


def catalogue_index() -> str:
    return f"{CATALOGUE}/index.parquet"


def catalogue_entry(dataset_id: str, version: str) -> str:
    return f"{CATALOGUE}/{dataset_id}/{version}.json"


def extract(iso3: str, dataset_id: str, version: str, filename: str) -> str:
    return f"{EXTRACTS}/{iso3.upper()}/{dataset_id}/{version}/{filename}"


def precompute(iso3: str, version: str, table: str, partition: str) -> str:
    return f"{PRECOMPUTE}/{iso3.upper()}/{version}/{table}/{partition}.parquet"


def precompute_marker(iso3: str, version: str, partition: str) -> str:
    return f"{PRECOMPUTE}/{iso3.upper()}/{version}/_done/{partition}.json"


def precompute_manifest(iso3: str, version: str) -> str:
    return f"{PRECOMPUTE}/{iso3.upper()}/{version}/manifest.json"


def tile(name: str) -> str:
    return f"{TILES}/{name}.pmtiles"


def country_table(version: str) -> str:
    return f"{COUNTRY}/{version}/table.parquet"


def table(dataset_id: str, version: str, filename: str) -> str:
    """A table the project publishes (productive-use types, cost catalogue)."""
    return f"{TABLES}/{dataset_id}/{version}/{filename}"


def run_folder(run_id: str) -> str:
    return f"{RUNS}/{run_id}"


def run_file(run_id: str, *parts: str) -> str:
    return "/".join((RUNS, run_id, *parts))


def batch_file(batch_id: str, *parts: str) -> str:
    """A block 13 batch's plan, log and portfolio table, in the private bucket."""
    return "/".join((BATCHES, batch_id, *parts))


def site_file(site_hash: str, *parts: str) -> str:
    """The site store: layers computed once per polygon, whatever the run."""
    return "/".join((SITES, site_hash, *parts))


def cache_entry(key: str, filename: str) -> str:
    return f"{CACHE}/{key}/{filename}"


LAYOUT_README = {
    CATALOGUE: "STAC-style dataset entries and the Parquet index.",
    EXTRACTS: "Per-country mirrors: extracts/<ISO3>/<dataset_id>/<version>/.",
    PRECOMPUTE: "Per-building and per-H3-cell tables: precompute/<ISO3>/<version>/.",
    TILES: "PMTiles for the web map.",
    COUNTRY: "The country table: country/<version>/table.parquet.",
    TABLES: "Tables the project publishes: tables/<dataset_id>/<version>/<file> (CC BY 4.0).",
    PRODUCTIVE_V2_CATALOGUE: "Productive use v2's own catalogue entries, read only by its "
    "preview, never by a default run.",
    RUNS: "One folder per run: runs/<run_id>/ with manifest.json and block outputs.",
    CACHE: "Adapter and block cache: cache/<sha256 key>/.",
    SITES: "The site store: sites/<site_hash>/, what is computed once per polygon.",
    BATCHES: "One folder per batch (block 13): batches/<batch_id>/ with its plan, its log "
    "and its portfolio table.",
}
