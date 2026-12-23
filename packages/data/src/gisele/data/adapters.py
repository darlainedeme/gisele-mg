"""Each adapter has an id, a mode, a licence, `needs_key`, a code version (which
enters the cache key) and `fetch`, the only method blocks' callers use. When
the mirror a dataset normally reads is missing, the adapter takes its fallback
path (live source) and the provenance says so. Nothing here needs a key.
"""

from __future__ import annotations

import csv
import io
import os
import threading
import time
import zipfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import shapely

from gisele.core.types import AOI, Artefact, FeatureSet, Mode, Provenance, RasterWindow, Status, Tag
from gisele.data import geoparquet, layout, raster
from gisele.data import overture as ov
from gisele.data.cache import Cache, cache_key
from gisele.data.catalogue import Catalogue, CatalogueEntry, now_iso
from gisele.data.ledger import Ledger
from gisele.data.reads import read_or_fail
from gisele.data.sources import (
    GHSL_POP_TILE_URL,
    GHSL_POP_VERSION,
    GHSL_SMOD_URL,
    GHSL_SMOD_VERSION,
    HREA_URL,
    HREA_VERSION,
    HREA_YEARS,
    NOMINATIM_URL,
    OVERTURE_RELEASE,
    WORLDCOVER_URL,
    WORLDCOVER_VERSION,
    WORLDPOP_RELEASE,
    WORLDPOP_URL,
    WORLDPOP_YEAR,
    ghsl_pop_tiles,
    source,
)
from gisele.data.storage import ObjectStore, public_store

Bounds = tuple[float, float, float, float]


def gisele_home() -> Path:
    return Path(os.environ.get("GISELE_HOME", "~/.gisele")).expanduser()


def _key_of(store: ObjectStore, uri: str) -> str:
    """The store key of a catalogue URI (store://bucket/key, file:// or https://base/key)."""
    if uri.startswith("store://"):
        return uri.split("/", 3)[3]
    base = store.uri("")
    if uri.startswith(base):
        return uri[len(base) :].lstrip("/")
    return uri.rsplit("/", 1)[-1]


@dataclass
class DataContext:
    """What adapters need: the public bucket, the catalogue, a cache, the ledger, keys."""

    public: ObjectStore | None
    catalogue: Catalogue
    cache: Cache | None = None
    ledger: Ledger = field(default_factory=Ledger)
    keys: dict[str, str] = field(default_factory=dict)
    # results of point APIs (PVGIS, NASA POWER), kept per 0.01 degree point on both
    # profiles (locally under ~/.gisele, hosted in the private bucket)
    point_cache: Cache | None = None

    @classmethod
    def from_env(cls, cache: Cache | None = None) -> DataContext:
        store = public_store()
        return cls(public=store, catalogue=Catalogue.load(store), cache=cache)

    def for_run(self) -> DataContext:
        """A context sharing stores and catalogue, with a fresh ledger for one run."""
        return DataContext(
            self.public, self.catalogue, self.cache, Ledger(), dict(self.keys), self.point_cache
        )

    def entry(self, dataset_id: str, iso3: str | None) -> CatalogueEntry | None:
        if self.public is None:
            return None
        return self.catalogue.current(dataset_id, iso3)


def provenance(
    dataset_id: str,
    version: str,
    mode: Mode,
    uri: str | None,
    note: str | None = None,
    checksum: str | None = None,
    tag: Tag | None = None,
) -> Provenance:
    src = source(dataset_id)
    return Provenance(
        dataset_id=dataset_id,
        version=version,
        mode=mode,
        tag=tag or src.tag,
        licence=src.licence,
        attribution=src.attribution,
        uri=uri,
        retrieved_at=now_iso(),
        checksum=checksum,
        note=note,
    )


# --------------------------------------------------------------------------- Overture themes


class OvertureAdapter:
    """One Overture theme. Mirror: the country extract. Fallback: live S3 reads."""

    mode = Mode.MIRROR
    needs_key = False
    code_version = "overture/1"

    def __init__(self, theme: str) -> None:
        self.theme = theme
        self.id = ov.THEMES[theme].dataset_id
        self.licence = source(self.id).licence

    def read(self, ctx: DataContext, bounds: Bounds, iso3: str | None) -> Artefact[FeatureSet]:
        entry = ctx.entry(self.id, iso3)
        if entry is not None and ctx.public is not None:
            table = geoparquet.read_bbox(ctx.public, _key_of(ctx.public, entry.uri), bounds)
            prov = provenance(
                self.id, entry.version, Mode.MIRROR, entry.uri, checksum=entry.checksum
            )
        else:
            table = ov.read_live(self.theme, bounds)
            prov = provenance(
                self.id,
                OVERTURE_RELEASE,
                Mode.CLOUD,
                f"s3://overturemaps-us-west-2/release/{OVERTURE_RELEASE}/{ov.THEMES[self.theme].path}",
                note="live read, no country extract in the catalogue",
            )
        table = _sort_by_id(table)
        artefact = Artefact(payload=geoparquet.from_arrow(table), provenance=(prov,))
        ctx.ledger.record_artefact(artefact)
        return artefact

    def fetch(self, ctx: DataContext, aoi: AOI, pad_deg: float = 0.0) -> Artefact[FeatureSet]:
        return self.read(ctx, aoi.bounds(pad_deg), aoi.iso3)


def _sort_by_id(table: pa.Table) -> pa.Table:
    if table.num_rows == 0 or "id" not in table.column_names:
        return table
    return table.take(pc.sort_indices(table, sort_keys=[("id", "ascending")]))


BUILDINGS = OvertureAdapter("buildings")
SEGMENTS = OvertureAdapter("segments")
PLACES = OvertureAdapter("places")
INFRASTRUCTURE = OvertureAdapter("infrastructure")
LAND_USE = OvertureAdapter("land_use")
WATER = OvertureAdapter("water")
DIVISION_AREAS = OvertureAdapter("division_areas")


# --------------------------------------------------------------------------- national layers


class _Memo:
    """Process-wide memo for small national layers (divisions, grid, country polygon)."""

    def __init__(self) -> None:
        self._data: dict[tuple[str, ...], Any] = {}
        self._lock = threading.Lock()

    def get(self, key: tuple[str, ...], build: Any) -> Any:
        with self._lock:
            if key in self._data:
                return self._data[key]
        value = build()
        with self._lock:
            self._data.setdefault(key, value)
            return self._data[key]

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


MEMO = _Memo()


class NationalLayer:
    """A whole national GeoParquet (grid lines, division areas), held in memory."""

    mode = Mode.MIRROR
    needs_key = False

    def __init__(self, dataset_id: str, filename: str, code_version: str) -> None:
        self.id = dataset_id
        self.filename = filename
        self.code_version = code_version

    def fetch_national(self, ctx: DataContext, iso3: str) -> Artefact[FeatureSet]:
        entry = ctx.entry(self.id, iso3)
        if entry is None or ctx.public is None:
            return Artefact(
                payload=FeatureSet.empty(),
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"no {self.id} mirror for {iso3} in the catalogue",
            )
        store = ctx.public

        def build() -> Artefact[FeatureSet]:
            table = geoparquet.read_all(store, _key_of(store, entry.uri))
            prov = provenance(
                self.id, entry.version, Mode.MIRROR, entry.uri, checksum=entry.checksum
            )
            return Artefact(payload=geoparquet.from_arrow(_sort_by_id(table)), provenance=(prov,))

        artefact: Artefact[FeatureSet] = MEMO.get((self.id, iso3, entry.version), build)
        ctx.ledger.record_artefact(artefact)
        return artefact


class ExtractAdapter:
    """A per-country GeoParquet extract read by bbox (the DRE Atlas settlements, the
    official facility lists), its rows in the order of `sort_key`."""

    mode = Mode.MIRROR
    needs_key = False

    def __init__(self, dataset_id: str, code_version: str, sort_key: str = "geohash") -> None:
        self.id = dataset_id
        self.code_version = code_version
        self.sort_key = sort_key

    def fetch(self, ctx: DataContext, aoi: AOI, pad_deg: float = 0.0) -> Artefact[FeatureSet]:
        entry = ctx.entry(self.id, aoi.iso3)
        if entry is None or ctx.public is None:
            return Artefact(
                payload=FeatureSet.empty(),
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"no {self.id} extract for {aoi.iso3} in the catalogue",
            )
        table = geoparquet.read_bbox(
            ctx.public, _key_of(ctx.public, entry.uri), aoi.bounds(pad_deg)
        )
        prov = provenance(self.id, entry.version, Mode.MIRROR, entry.uri, checksum=entry.checksum)
        artefact = Artefact(
            payload=geoparquet.from_arrow(_sort_by_key(table, self.sort_key)), provenance=(prov,)
        )
        ctx.ledger.record_artefact(artefact)
        return artefact


def _sort_by_key(table: pa.Table, key: str) -> pa.Table:
    if table.num_rows == 0 or key not in table.column_names:
        return table
    return table.take(pc.sort_indices(table, sort_keys=[(key, "ascending")]))


DRE_SETTLEMENTS = ExtractAdapter("dre-atlas-settlements", "dre/1")
# Mozambique's official facility lists: the twin places schools and health units from them before
# any tag or footprint rule
HEALTH_FACILITIES = ExtractAdapter("misau-health-facilities", "misau/1", sort_key="id")
SCHOOLS = ExtractAdapter("ingd-schools", "ingd/1", sort_key="id")
GRID_LINES = NationalLayer("grid-lines", "grid_lines.parquet", "grid/1")
DIVISIONS = NationalLayer("overture-division-areas", "division_areas.parquet", "divisions/1")


def country_border(ctx: DataContext, iso3: str) -> BaseGeometryLike | None:
    """The country's land polygon from the extract, or live from Overture divisions."""
    entry = ctx.entry("overture-division-areas", iso3)

    def build() -> Any:
        if entry is not None and ctx.public is not None:
            key = layout.extract(iso3, "overture-division-areas", entry.version, "country.parquet")
            try:
                table = geoparquet.read_all(ctx.public, key)
                return shapely.from_wkb(table.column("geometry").to_numpy(zero_copy_only=False))[0]
            except Exception:  # fall through to the live path
                pass
        if iso3 in ov.COUNTRY_BOUNDS:
            poly, _ = ov.country_polygon(iso3)
            return poly
        return None

    version = entry.version if entry else OVERTURE_RELEASE
    return MEMO.get(("country-border", iso3, version), build)


BaseGeometryLike = Any


# --------------------------------------------------------------------------- rasters


class HreaAdapter:
    """HREA settlement electrification likelihood (lightscore), 1 arc-second COGs.

    Read directly from the official host (the globalnightlight bucket on AWS),
    which serves cloud-optimised files with range requests, so no mirror is
    needed. The as-of year picks the latest year at or before it (2013 to 2020
    in HREA v1.1).
    """

    id = "hrea-lightscore"
    mode = Mode.CLOUD
    needs_key = False
    code_version = "hrea/1"
    variable = "set_lightscore"

    @staticmethod
    def year_for(as_of_year: int | None) -> int:
        years = HREA_YEARS
        if as_of_year is None:
            return years[-1]
        eligible = [y for y in years if y <= as_of_year]
        return eligible[-1] if eligible else years[0]

    def url(self, iso3: str, year: int) -> str:
        return HREA_URL.format(iso3=iso3, var=self.variable, year=year)

    def fetch_bounds(
        self, ctx: DataContext, bounds: Bounds, iso3: str, as_of_year: int | None
    ) -> Artefact[RasterWindow]:
        year = self.year_for(as_of_year)
        version = f"{HREA_VERSION}-{year}"
        pinned = ctx.catalogue.pinned(self.id, version, iso3) if ctx.public is not None else None
        url = pinned.uri if pinned is not None else self.url(iso3, year)
        # a failed read fails the run, naming HREA; a point outside HREA's coverage reads as nodata,
        # not as an error
        win = read_or_fail(f"HREA {iso3} {year}", lambda: raster.read_window(url, bounds))
        prov = provenance(
            self.id, version, Mode.CLOUD, url, note=f"as-of year {as_of_year}, HREA year {year}"
        )
        artefact = Artefact(payload=win, provenance=(prov,))
        ctx.ledger.record_artefact(artefact)
        return artefact


HREA = HreaAdapter()


class MirroredRaster:
    """A raster mirrored as a country COG, with a local-download fallback."""

    mode = Mode.MIRROR
    needs_key = False

    def __init__(self, dataset_id: str, version: str, code_version: str) -> None:
        self.id = dataset_id
        self.version = version
        self.code_version = code_version

    def source_path(
        self, iso3: str, bounds: Bounds | None = None
    ) -> str | None:  # pragma: no cover - overridden
        return None

    def fetch_bounds(self, ctx: DataContext, bounds: Bounds, iso3: str) -> Artefact[RasterWindow]:
        entry = ctx.entry(self.id, iso3)
        if entry is not None:
            url, version, mode, note = entry.uri, entry.version, Mode.MIRROR, None
        else:
            local = self.source_path(iso3, bounds)
            if local is None:
                return Artefact(
                    payload=RasterWindow(np.zeros((0, 0)), (1, 0, 0, 0, -1, 0), "EPSG:4326"),
                    provenance=(),
                    status=Status.UNAVAILABLE,
                    note=f"no {self.id} mirror for {iso3} and no local copy",
                )
            url, version, mode, note = local, self.version, Mode.CLOUD, "downloaded from the source"
        win = raster.read_window(url, bounds)
        prov = provenance(
            self.id, version, mode, url, note=note, checksum=entry.checksum if entry else None
        )
        artefact = Artefact(payload=win, provenance=(prov,))
        ctx.ledger.record_artefact(artefact)
        return artefact


class WorldPopAdapter(MirroredRaster):
    def __init__(self) -> None:
        super().__init__("worldpop-pop-100m", f"{WORLDPOP_RELEASE}-{WORLDPOP_YEAR}", "worldpop/1")

    def source_path(self, iso3: str, bounds: Bounds | None = None) -> str | None:
        """Fallback: download the country file once (the server has no range support)."""
        path = gisele_home() / "sources" / "worldpop" / f"{iso3.lower()}_{self.version}.tif"
        if not path.exists():
            url = WORLDPOP_URL.format(
                release=WORLDPOP_RELEASE, year=WORLDPOP_YEAR, iso3=iso3, iso3l=iso3.lower()
            )
            try:
                _download_to(url, path)
            except Exception:
                return None
        return str(path)


class GhslAdapter(MirroredRaster):
    def __init__(self) -> None:
        super().__init__("ghsl-smod", GHSL_SMOD_VERSION, "ghsl/1")

    def source_path(self, iso3: str, bounds: Bounds | None = None) -> str | None:
        path = gisele_home() / "sources" / "ghsl" / "smod_e2020_30ss.zip"
        if not path.exists():
            try:
                _download_to(GHSL_SMOD_URL, path)
            except Exception:
                return None
        with zipfile.ZipFile(path) as z:
            tif = next(n for n in z.namelist() if n.endswith(".tif"))
        return f"/vsizip/{path}/{tif}"


class GhslPopAdapter(MirroredRaster):
    """GHS-POP, the second gridded population beside WorldPop. Without the mirror
    the one 10-degree tile under the site is downloaded once."""

    def __init__(self) -> None:
        super().__init__("ghsl-pop-100m", GHSL_POP_VERSION, "ghsl-pop/1")

    def source_path(self, iso3: str, bounds: Bounds | None = None) -> str | None:
        if bounds is None:
            return None
        lon, lat = (bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2
        [tile] = ghsl_pop_tiles((lon, lat, lon, lat))
        path = gisele_home() / "sources" / "ghsl-pop" / f"e2025_3ss_{tile}.zip"
        if not path.exists():
            try:
                _download_to(GHSL_POP_TILE_URL.format(tile=tile), path)
            except Exception:
                return None
        with zipfile.ZipFile(path) as z:
            tif = next(n for n in z.namelist() if n.endswith(".tif"))
        return f"/vsizip/{path}/{tif}"


WORLDPOP = WorldPopAdapter()
GHSL = GhslAdapter()
GHSL_POP = GhslPopAdapter()


def _download_to(url: str, path: Path) -> None:
    import httpx

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    with httpx.stream("GET", url, timeout=600, follow_redirects=True) as resp:
        resp.raise_for_status()
        with tmp.open("wb") as fh:
            for chunk in resp.iter_bytes(4 * 2**20):
                fh.write(chunk)
    tmp.replace(path)


class WorldCoverAdapter:
    """ESA WorldCover 10 m, 3 by 3 degree COG tiles.

    Mirror first: the country's tiles copied byte for byte into the public bucket, listed in the
    catalogue entry. The provenance names the path taken.
    """

    id = "esa-worldcover"
    mode = Mode.MIRROR
    needs_key = False
    code_version = "worldcover/2"  # 2: the prepared mirror first

    @staticmethod
    def tile_name(lon: float, lat: float) -> str:
        la = int(np.floor(lat / 3.0) * 3)
        lo = int(np.floor(lon / 3.0) * 3)
        ns = "N" if la >= 0 else "S"
        ew = "E" if lo >= 0 else "W"
        return f"{ns}{abs(la):02d}{ew}{abs(lo):03d}"

    def _urls(self, ctx: DataContext, tiles: list[str], iso3: str | None) -> dict[str, str]:
        entry = ctx.entry(self.id, iso3) if iso3 else None
        mirrored: dict[str, str] = dict(entry.extra.get("tiles", {})) if entry else {}
        out = {}
        for t in tiles:
            if t in mirrored and ctx.public is not None:
                out[t] = ctx.public.uri(mirrored[t])
            else:
                out[t] = WORLDCOVER_URL.format(tile=t)
        return out

    def fetch_bounds(
        self, ctx: DataContext, bounds: Bounds, iso3: str | None = None
    ) -> Artefact[RasterWindow]:
        xmin, ymin, xmax, ymax = bounds
        res = 1 / 12000.0  # 8.333e-5 degrees
        # the output grid, aligned with the global WorldCover grid
        c0 = int(np.floor((xmin + 180) / res))
        c1 = int(np.ceil((xmax + 180) / res))
        r0 = int(np.floor((90 - ymax) / res))
        r1 = int(np.ceil((90 - ymin) / res))
        out = np.zeros((max(r1 - r0, 1), max(c1 - c0, 1)), dtype=np.uint8)
        tiles = sorted({self.tile_name(lon, lat) for lon in (xmin, xmax) for lat in (ymin, ymax)})
        urls = []
        for url in self._urls(ctx, tiles, iso3).values():
            try:
                win = raster.read_window(url, bounds)
            except Exception:
                continue  # ocean tiles do not exist
            urls.append(url)
            _, _, c, _, _, f = win.transform
            wc0 = round((c + 180) / res)
            wr0 = round((90 - f) / res)
            h, w = win.data.shape
            # paste the non-zero part of this tile's window into the output grid
            rr0, cc0 = wr0 - r0, wc0 - c0
            ys = slice(max(rr0, 0), min(rr0 + h, out.shape[0]))
            xs = slice(max(cc0, 0), min(cc0 + w, out.shape[1]))
            src = win.data[ys.start - rr0 : ys.stop - rr0, xs.start - cc0 : xs.stop - cc0]
            np.copyto(out[ys, xs], src, where=src > 0)
        window = RasterWindow(
            data=out,
            transform=(res, 0.0, c0 * res - 180, 0.0, -res, 90 - r0 * res),
            crs="EPSG:4326",
            nodata=0.0,
        )
        if not urls:
            return Artefact(
                payload=window, provenance=(), status=Status.UNAVAILABLE, note="no WorldCover tile"
            )
        mirrored = all(not u.startswith("https://") for u in urls)
        entry = ctx.entry(self.id, iso3) if (mirrored and iso3) else None
        prov = provenance(
            self.id,
            WORLDCOVER_VERSION,
            Mode.MIRROR if mirrored else Mode.CLOUD,
            ";".join(urls),
            note=None if mirrored else "read from ESA's open-data bucket (no mirror for the tile)",
            checksum=entry.checksum if entry else None,
        )
        artefact = Artefact(payload=window, provenance=(prov,))
        ctx.ledger.record_artefact(artefact)
        return artefact


WORLDCOVER = WorldCoverAdapter()


# --------------------------------------------------------------------------- country table


@lru_cache(maxsize=1)
def _country_rows() -> dict[str, dict[str, str]]:
    text = (Path(__file__).parent / "tables" / "country_table_v0.csv").read_text("utf-8")
    return {r["iso3"]: r for r in csv.DictReader(io.StringIO(text))}


class CountryTable:
    """Tariffs are set in the country's currency: the `*_local_kwh` columns hold them as set, where
    a source gives them, and the USD columns are those at the register's rates."""

    id = "country-table"
    # c: VAT, import duty and the solar exemption (MOZ); d: FUNAE's tariff as ARENE sets it in MZN
    # (the EDM domestic tariff), USD 0.14 as a named sensitivity; e: for block 9, corporate tax, tax
    # depreciation and loss carry-forward (MOZ), a country rate and its source, the inflation
    # differential (MOZ placeholder), the grid-arrival compensation rule and the RBF per connection
    # where the register has one; f: the inflation differential from the IMF WEO (April 2026), MOZ
    # 2.53%; Public_metering, MOZ prepaid (FUNAE, Come Zebra et al. 2026 p. 6);
    # Lv_voltage_tolerance, MOZ 10% up to 150 kW, block 7's network check (placeholder); MOZ
    # grid_arrival_rule reads Decree 93/2021 art. 22 in full, 22(5) and 22(6), and says GISEle
    # applies book value alone; no number changes; A tariff_indexation column (local_cpi everywhere,
    # block 9's default, placeholder until each regulator's rule is sourced) and the five blank
    # inflation differentials as 0, placeholder (D); no number changes; MOZ's "Resolução Normativa"
    # and "Plano de Electrificação" take their accents, as the sources spell them; text only, no
    # number changes; The snapshot rows beside it (`country_snapshot_v0.csv`, G2): access,
    # population and the regulator of seven countries and Mozambique's 11 provinces, each row with
    # its own source, year and URL, for Context's Country and region; no number a step uses changes
    version = "v0-2026-11-16"
    mode = Mode.MIRROR
    needs_key = False
    code_version = "country/1"

    def row(self, ctx: DataContext | None, iso3: str) -> tuple[dict[str, str] | None, Provenance]:
        prov = provenance(
            self.id,
            self.version,
            Mode.MIRROR,
            "package:gisele/data/tables/country_table_v0.csv",
            note="transcribed from docs/methods/README.md, its MZN value pending source; "
            "utility tariffs in local currency as the register gives them",
        )
        if ctx is not None:
            ctx.ledger.record(prov)
        return _country_rows().get(iso3.upper()), prov

    def snapshot(self, iso3: str) -> list[dict[str, str]]:
        """The snapshot rows of a country and its provinces, in the table's order: each with
        its own source, year, period, URL, locator and notes. Part of the country table's
        version, which `row` records; a country with no snapshot rows has none."""
        return [dict(r) for r in _snapshot_rows() if r["iso3"] == iso3.upper()]


@lru_cache(maxsize=1)
def _snapshot_rows() -> tuple[dict[str, str], ...]:
    # built by scripts/country_snapshot.py
    text = (Path(__file__).parent / "tables" / "country_snapshot_v0.csv").read_text("utf-8")
    return tuple(csv.DictReader(io.StringIO(text)))


COUNTRY_TABLE = CountryTable()


class TableAdapter:
    """A small versioned table the project publishes (the productive-use types, the cost
    catalogue): the copy in the public bucket when the catalogue lists this version,
    otherwise the identical copy shipped in the package, and the provenance says which."""

    mode = Mode.MIRROR
    needs_key = False

    def __init__(
        self, dataset_id: str, version: str, filename: str, supersedes: str | None = None
    ) -> None:
        self.id = dataset_id
        self.version = version
        self.filename = filename
        self.supersedes = supersedes  # the earlier version this one replaces in the catalogue
        self.code_version = f"table/{version}"

    def package_text(self) -> str:
        return (Path(__file__).parent / "tables" / self.filename).read_text("utf-8")

    def text(self, ctx: DataContext | None) -> tuple[str, Provenance]:
        local = self.package_text()
        entry = ctx.catalogue.pinned(self.id, self.version) if ctx and ctx.public else None
        if entry is not None and ctx is not None and ctx.public is not None:
            try:
                body = MEMO.get(
                    (self.id, self.version, "bucket"),
                    lambda: ctx.public.get_bytes(_key_of(ctx.public, entry.uri)).decode("utf-8"),
                )
                prov = provenance(
                    self.id, self.version, Mode.MIRROR, entry.uri, checksum=entry.checksum
                )
                ctx.ledger.record(prov)
                return str(body), prov
            except Exception:
                pass
        prov = provenance(
            self.id,
            self.version,
            Mode.MIRROR,
            f"package:gisele/data/tables/{self.filename}",
            note="the package copy (the bucket copy is not in the catalogue)",
        )
        if ctx is not None:
            ctx.ledger.record(prov)
        return local, prov


PRODUCTIVE_TYPES = TableAdapter("productive-use-types", "v0", "productive_use_types_v0.csv")
COST_CATALOGUE = TableAdapter("cost-catalogue", "v9", "cost_catalogue_v9.csv", supersedes="v8")
# Packaged only, selected by catalogue.mode, outside PUBLISHED_TABLES. v2: 06's low and high beside
# each central v3: 06's corrected file, 37 lines: the 11 kV, single-phase and SWER rows on the
# Mozambique line v4: one sourced MV rate for block 9's grid line and block 7's own, terrain 1.00
COST_CATALOGUE_06 = TableAdapter("cost-catalogue-06-revised", "v4", "cost_catalogue_06_revised.csv")
# the homestead calibration: Mozambique's 2017 census households and private population by district,
# and by province and residence, and INE's projections 2017-2050 (scripts/ine_moz_2017.py builds all
# three from INE's workbooks)
INE_DISTRICTS = TableAdapter("ine-districts-2017", "v1", "ine_moz_districts_2017_v1.csv")
INE_PROVINCES = TableAdapter("ine-provinces-2017", "v1", "ine_moz_provinces_2017_v1.csv")
INE_PROJECTIONS = TableAdapter("ine-projections", "v1", "ine_moz_projections_v1.csv")
# the national check of the household rules: what each rule gives across the country against the
# census, shown beside the two building rules (`gisele homesteads check`)
HOUSEHOLD_CHECK = TableAdapter("gisele-household-check", "v1", "household_check_v1.csv")
# PIP's consumption distribution by percentile (per person, 2017 PPP), the price factors that
# carry it to local prices, and the DHS's households by size. v1 is Mozambique's; v2 adds Nigeria's,
# v3 Uganda's, v4 Rwanda's, v5 Kenya's, each version the one before byte for byte
PIP_QUANTILES = TableAdapter("pip-quantiles", "v5", "pip_quantiles_v5.csv", supersedes="v4")
INCOME_PRICES = TableAdapter("income-prices", "v5", "income_prices_v5.csv", supersedes="v4")
HOUSEHOLD_SIZE = TableAdapter("household-size", "v1", "household_size_v1.csv")
PUBLISHED_TABLES: list[TableAdapter] = [
    PRODUCTIVE_TYPES,
    COST_CATALOGUE,
    INE_DISTRICTS,
    INE_PROVINCES,
    INE_PROJECTIONS,
    HOUSEHOLD_CHECK,
    PIP_QUANTILES,
    INCOME_PRICES,
    HOUSEHOLD_SIZE,
]

# productive use v2: its artefacts, published beside the others but read only by the preview, which
# runs outside the run. So neither they nor the datasets the preview reads enter a run's catalogue
# digest: with the switch off a run is the run the tool would without it make, keys included
PRODUCTIVE_V2_ACTIVITIES = TableAdapter(
    "productive-activities", "v2", "productive_activities_v2.csv"
)
PRODUCTIVE_V2_CATALOGUE = TableAdapter(
    "productive-catalogue", "v2.2", "productive_catalogue_v2.csv"
)
PRODUCTIVE_V2_SHAPES = TableAdapter("productive-shapes", "v2", "productive_shapes_v2.csv")
PRODUCTIVE_V2_CRITERIA = TableAdapter("productive-criteria", "v2.2", "productive_criteria_v2.csv")
PRODUCTIVE_V2_WEIGHTS = TableAdapter("productive-weights", "v2", "productive_weights_v2.csv")
PRODUCTIVE_V2_PLACEMENT = TableAdapter("productive-placement", "v2", "productive_placement_v2.csv")
PRODUCTIVE_V2_ARCHETYPES = TableAdapter(
    "productive-archetypes", "v2", "productive_archetypes_v2.csv"
)
# the harvest calendar for mill seasonality: FEWS NET's Mozambique seasonal calendar, zones to
# provinces read off its map (GGCMI Phase 3 stays a cross-check)
PRODUCTIVE_V2_CALENDAR = TableAdapter("productive-calendar", "v2", "productive_calendar_v2.csv")
PRODUCTIVE_V2_TABLES: list[TableAdapter] = [
    PRODUCTIVE_V2_CALENDAR,
    PRODUCTIVE_V2_ACTIVITIES,
    PRODUCTIVE_V2_CATALOGUE,
    PRODUCTIVE_V2_SHAPES,
    PRODUCTIVE_V2_CRITERIA,
    PRODUCTIVE_V2_WEIGHTS,
    PRODUCTIVE_V2_PLACEMENT,
    PRODUCTIVE_V2_ARCHETYPES,
]
PRODUCTIVE_V2_DATASETS = frozenset(
    {
        "productive-activities",
        "productive-catalogue",
        "productive-shapes",
        "productive-criteria",
        "productive-weights",
        "productive-placement",
        "productive-archetypes",
        "productive-calendar",
        "productive-cells",
        "productive-fishing-rank",
        "ccg-economic-activity",
        "afts-ports",
        "mapspam-2020",
        "glw4",
        "ggcmi-crop-calendar",
    }
)


# --------------------------------------------------------------------------- geocoding


class NominatimAdapter:
    """Place search through Nominatim, within its usage policy.

    One request per search, at most one per second across the process, an
    identifying User-Agent, results cached, no search-as-you-type (the UI
    searches on submit only). https://operations.osmfoundation.org/policies/nominatim/
    """

    id = "nominatim"
    mode = Mode.API
    needs_key = False
    code_version = "nominatim/1"
    min_interval_s = 1.1

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last = 0.0
        self._cache: dict[tuple[str, str], list[dict[str, Any]]] = {}

    @staticmethod
    def user_agent() -> str:
        from gisele.core.version import __version__

        return f"GISEle-L/{__version__} (+https://github.com/darlainedeme/gisele-mg)"

    def search(self, query: str, countrycodes: str = "", limit: int = 8) -> list[dict[str, Any]]:
        import httpx

        q = " ".join(query.split())
        if not q:
            return []
        key = (q.lower(), countrycodes)
        if key in self._cache:
            return self._cache[key]
        params: dict[str, str | int | float] = {
            "q": q,
            "format": "jsonv2",
            "limit": limit,
            "addressdetails": 1,
            "polygon_geojson": 1,
            "polygon_threshold": 0.0001,
        }
        if countrycodes:
            params["countrycodes"] = countrycodes
        with self._lock:
            wait = self.min_interval_s - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            try:
                resp = httpx.get(
                    f"{NOMINATIM_URL}/search",
                    params=params,
                    headers={"User-Agent": self.user_agent()},
                    timeout=30,
                )
            finally:
                self._last = time.monotonic()
        resp.raise_for_status()
        results = []
        for r in resp.json():
            bb = [float(v) for v in r.get("boundingbox", [])]  # south, north, west, east
            results.append(
                {
                    "name": r.get("name") or r.get("display_name", "").split(",")[0],
                    "display_name": r.get("display_name"),
                    "lat": float(r["lat"]),
                    "lon": float(r["lon"]),
                    "bbox": [bb[2], bb[0], bb[3], bb[1]] if len(bb) == 4 else None,
                    "category": r.get("category"),
                    "type": r.get("type"),
                    "addresstype": r.get("addresstype"),
                    "place_rank": r.get("place_rank"),
                    "osm": f"{r.get('osm_type')}/{r.get('osm_id')}",
                    "country_code": (r.get("address") or {}).get("country_code"),
                    "geojson": r.get("geojson"),
                }
            )
        self._cache[key] = results
        return results

    def provenance(self) -> Provenance:
        return provenance(self.id, "live", Mode.API, NOMINATIM_URL)


NOMINATIM = NominatimAdapter()


def cached_fetch(
    ctx: DataContext, dataset_id: str, version: str, aoi: AOI, code_version: str, fn: Any
) -> Any:
    """Run `fn()` through the adapter cache (key: dataset, version, AOI hash, code)."""
    if ctx.cache is None:
        return fn()
    key = cache_key(dataset_id, version, aoi.hash, code_version)
    hit = ctx.cache.get(key)
    if hit is not None:
        ctx.ledger.record_artefact(hit)
        return hit
    artefact = fn()
    if artefact.available:
        ctx.cache.put(key, artefact)
    return artefact
