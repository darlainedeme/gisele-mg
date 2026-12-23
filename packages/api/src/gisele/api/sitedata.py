"""Everything the blocks read about one site, fetched once, in parallel, ahead of use.

Work starts as soon as the site is fixed. `SiteData`
submits every fetch to a thread pool at once; a block asking for an artefact
waits only for that one. Blocks 1, 2 and 3 share the fetches, so nothing is
read twice.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any

from gisele.core.block0.site import SiteCard
from gisele.core.types import AOI, Artefact, FeatureSet, Mode, Provenance, Status, Tag
from gisele.data import adapters, archetypes, grid_planned, homesteads, resource
from gisele.data import precompute as pc
from gisele.data.adapters import DataContext
from gisele.data.catalogue import now_iso
from gisele.data.sources import source

M_PER_DEG = 100_000.0  # a slightly generous metre-to-degree conversion for padding


def pad_deg(metres: float) -> float:
    return metres / M_PER_DEG


# block 5's layers again around the plot-PV loop's wider search: read on the loop's pass alone, so
# no other run fetches them
WIDE_LAYERS = (
    "landcover_wide",
    "water_wide",
    "protected_wide",
    "roads_wide",
    "roads_access_wide",
    "dem_wide",
)
# the wind reading's inputs: read only with block5.wind_option on, so no other run fetches them
WIND_LAYERS = ("wind_cells", "wind_point")
# the biomass reading's input: read only with block5.biomass_option on
BIOMASS_LAYERS = ("biomass_cells",)
# the hydro reading's inputs: read only with block5.hydro_option on
HYDRO_LAYERS = ("water_hydro", "dem_hydro")


class SiteData:
    # how far the plot-PV loop's wider search reaches (block 5's wide_search_m, never less than its
    # search_buffer_m), and whether this run is the loop's pass, which prefetches the wider layers;
    # the runner sets both on that pass
    plot_reach_m: float = 1000.0
    wide: bool = False
    # whether this run reads wind at the hub (block5.wind_option), and how far around the site its
    # cells reach: the plot search plus the optimistic case's search, which the runner sets with the
    # switch on
    wind: bool = False
    wind_reach_m: float = 3000.0
    # whether this run reads crop residues and cattle dung (block5.biomass_option), and its disk
    # beyond the outline's equivalent radius, which the runner sets with the switch on
    biomass: bool = False
    biomass_reach_km: float = 5.0
    # whether the biomass reading reads the GGCMI calendar for its residue cohorts
    # (block5.residue_seasonal), which the runner sets with it on
    residue_seasonal: bool = False
    # whether this run reads the mapped streams and their fall (block5.hydro_option), and how far
    # beyond the outline, which the runner sets with the switch on
    hydro: bool = False
    hydro_reach_m: float = 5000.0
    # whether this run reads the homesteads with the districts short of the census filled
    # (block2.households_fill_census), which the runner sets with the switch on
    homesteads_fill: bool = False
    # whether it reads the homesteads grouped by rule 2, caps and width by the main building
    # (block2.homestead_caps_by_size), which the runner sets with the switch on
    homesteads_caps: bool = False

    def __init__(
        self,
        ctx: DataContext,
        aoi: AOI,
        card: SiteCard,
        pool: ThreadPoolExecutor,
        as_of_year: int | None = None,
        country_edits: dict[str, Any] | None = None,
        solar_fallback: bool = False,
    ) -> None:
        self.ctx = ctx
        self.aoi = aoi
        self.card = card
        self.pool = pool
        self.as_of_year = as_of_year
        # NASA POWER's year when PVGIS gives none, by the run's Study options switch
        # (block5.solar_fallback_nasa, off by default: the run fails)
        self.solar_fallback = solar_fallback
        # the user's edits of the country table's row, "country.<column>", for this run
        # only
        self.country_edits = dict(country_edits or {})
        self.timings: dict[str, float] = {}
        self._futures: dict[str, Future[Any]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ plumbing
    def _submit(self, name: str, fn: Callable[[], Any]) -> Future[Any]:
        with self._lock:
            if name not in self._futures:

                def timed() -> Any:
                    t = time.perf_counter()
                    try:
                        return fn()
                    finally:
                        self.timings[name] = round(time.perf_counter() - t, 3)

                self._futures[name] = self.pool.submit(timed)
            return self._futures[name]

    def get(self, name: str) -> Any:
        fetchers = self._fetchers()
        return self._submit(name, fetchers[name]).result()

    def prefetch(self) -> None:
        for name, fn in self._fetchers().items():
            if name in WIDE_LAYERS and not self.wide:
                continue
            if name in WIND_LAYERS and not self.wind:
                continue
            if name in BIOMASS_LAYERS and not self.biomass:
                continue
            if name in HYDRO_LAYERS and not self.hydro:
                continue
            self._submit(name, fn)

    def settle(self, timeout: float = 60.0) -> list[str]:
        """Wait for every fetch started so far, so the ledger holds all of them (a
        cached block does not wait for its inputs). Returns the fetches still running
        at the timeout, or that failed."""
        with self._lock:
            futures = dict(self._futures)
        pending: list[str] = []
        deadline = time.perf_counter() + timeout
        for name, fut in sorted(futures.items()):
            try:
                fut.result(timeout=max(deadline - time.perf_counter(), 0.0))
            except Exception:
                pending.append(name)
        return pending

    def access_pad_deg(self, wide: bool) -> float:
        """The margin block 5's access roads are read in around the site: block 2's 5 km
        road search of the 500 m plot search, or of the plot-PV loop's wider one."""
        return pad_deg(self.aoi.buffer_m + (self.plot_reach_m if wide else 500) + 5_000)

    # ------------------------------------------------------------------ fetchers
    def _fetchers(self) -> dict[str, Callable[[], Any]]:
        ctx, aoi = self.ctx, self.aoi
        iso3 = aoi.iso3 or ""
        buffer_m = aoi.buffer_m
        return {
            "country": lambda: edited_row(
                *adapters.COUNTRY_TABLE.row(ctx, iso3), self.country_edits
            ),
            "grid": lambda: adapters.GRID_LINES.fetch_national(ctx, iso3),
            # the dated plans, block 1's grid-arrival evidence
            "grid_planned": lambda: grid_planned.fetch(ctx, iso3),
            "attributes": self._attributes,
            "roads": lambda: adapters.SEGMENTS.fetch(ctx, aoi, pad_deg(buffer_m + 1_000)),
            # block 5's access to its plots: the mapped roads within block 2's 5 km road search of
            # the 500 m plot search, read apart so blocks 2 and 7 keep their roads
            "roads_access": lambda: adapters.SEGMENTS.fetch(
                ctx, aoi, self.access_pad_deg(wide=False)
            ),
            "places": lambda: adapters.PLACES.fetch(ctx, aoi, pad_deg(buffer_m + 1_000)),
            "infrastructure": lambda: adapters.INFRASTRUCTURE.fetch(
                ctx, aoi, pad_deg(buffer_m + 1_000)
            ),
            # 700 m: block 5 searches plots 500 m around the site (block 2 cuts sections
            # with water lines inside the site only)
            "water": lambda: adapters.WATER.fetch(ctx, aoi, pad_deg(700)),
            "protected": lambda: adapters.LAND_USE.fetch(ctx, aoi, pad_deg(1_500)),
            "worldpop": lambda: adapters.WORLDPOP.fetch_bounds(ctx, aoi.bounds(0.002), iso3),
            # the second gridded population, the index's cells and the footprint ranks, the
            # consumption distribution and the province's households
            "ghsl_pop": lambda: adapters.GHSL_POP.fetch_bounds(ctx, aoi.bounds(0.002), iso3),
            "wealth": self._wealth,
            "consumption": self._consumption,
            "household_size": self._household_size,
            # the census cells of the one household size blocks 2, 3 and 4 use
            "census_household_size": self._census_household_size,
            "worldcover": lambda: adapters.WORLDCOVER.fetch_bounds(
                ctx, aoi.bounds(0.0005), aoi.iso3
            ),
            # block 5: the solar year at the site's centre, cached per 0.01 degree point, the atlas
            # check, the DEM for slope
            "landcover_search": lambda: adapters.WORLDCOVER.fetch_bounds(
                ctx, aoi.bounds(pad_deg(650)), aoi.iso3
            ),
            # the plot-PV loop's wider search: block 5's six layers above with the same margins
            # around plot_reach_m as they keep around the 500 m search
            "landcover_wide": lambda: adapters.WORLDCOVER.fetch_bounds(
                ctx, aoi.bounds(pad_deg(self.plot_reach_m + 150)), aoi.iso3
            ),
            "water_wide": lambda: adapters.WATER.fetch(ctx, aoi, pad_deg(self.plot_reach_m + 200)),
            "protected_wide": lambda: adapters.LAND_USE.fetch(
                ctx, aoi, pad_deg(self.plot_reach_m + 1_000)
            ),
            "roads_wide": lambda: adapters.SEGMENTS.fetch(
                ctx, aoi, pad_deg(buffer_m + self.plot_reach_m + 500)
            ),
            "roads_access_wide": lambda: adapters.SEGMENTS.fetch(
                ctx, aoi, self.access_pad_deg(wide=True)
            ),
            "dem_wide": lambda: resource.DEM.fetch_bounds(
                ctx, aoi.bounds(pad_deg(buffer_m + self.plot_reach_m + 500)), iso3
            ),
            "divisions": lambda: adapters.DIVISIONS.fetch_national(ctx, iso3),
            "solar": lambda: resource.SOLAR.fetch_point(
                ctx, self.lat, self.lon, iso3, fallback_nasa=self.solar_fallback
            ),
            "solar_atlas": lambda: resource.SOLAR_ATLAS.sample(ctx, self.lat, self.lon, iso3),
            "wind_atlas": lambda: resource.WIND_ATLAS.sample(ctx, self.lat, self.lon, iso3),
            # the wind reading: the atlas's 10 m and 50 m cells within reach of any plot, and the
            # hourly wind of the solar year at its point
            "wind_cells": lambda: resource.WIND_CELLS.fetch(
                ctx, aoi.bounds(pad_deg(buffer_m + self.wind_reach_m + 300)), iso3
            ),
            "wind_point": self._wind_point,
            # the biomass reading: the MapSPAM 2020 and GLW4 cells in reach of the disk around the
            # outline
            "biomass_cells": self._biomass_cells,
            # DRE Atlas settlements around the site (block 1's third served tier and cross-check)
            "dre": lambda: adapters.DRE_SETTLEMENTS.fetch(ctx, aoi, pad_deg(1_000)),
            # the official facility lists, around the site by the twin's match distance and a margin
            "health_facilities": lambda: adapters.HEALTH_FACILITIES.fetch(
                ctx, aoi, pad_deg(buffer_m + 500)
            ),
            "schools": lambda: adapters.SCHOOLS.fetch(ctx, aoi, pad_deg(buffer_m + 500)),
            # the household rules' national check, the country's rows
            "household_check": lambda: homesteads.check_rows(
                ctx,
                iso3,
                homesteads.tables_for(ctx, iso3, self.homesteads_fill, self.homesteads_caps),
            ),
            # block 3's hourly shapes, the RAMP archetypes for the site's latitude zone and cooling
            # regime
            "archetypes": lambda: archetypes.RAMP.fetch(ctx, self.lat, self.lon, iso3),
            "dem": lambda: resource.DEM.fetch_bounds(
                ctx, aoi.bounds(pad_deg(buffer_m + 1_000)), iso3
            ),
            # the hydro reading: the water lines and the DEM over the outline plus the reading's
            # radius, and 1 km more, so the samples at the disk's edge always fall inside the DEM's
            # window
            "water_hydro": lambda: adapters.WATER.fetch(
                ctx, aoi, pad_deg(self.hydro_reach_m + 1_000)
            ),
            "dem_hydro": lambda: resource.DEM.fetch_bounds(
                ctx, aoi.bounds(pad_deg(self.hydro_reach_m + 1_000)), iso3
            ),
        }

    def _biomass_cells(self) -> Artefact[dict[str, Any]]:
        """The MapSPAM 2020 and GLW4 cells whose square can reach the biomass reading's disk
        (the outline's equivalent radius plus `biomass_reach_km` around its centre), read
        from productive use v2's national cuts. Each dataset read carries its provenance, its
        licence and attribution from its catalogue entry (MapSPAM's is CC BY-SA 4.0), and
        enters the run's dataset ledger."""
        import math

        import numpy as np

        from gisele.api import productive_v2 as pv
        from gisele.core.block5.biomass import CELL_DEG, CEREALS
        from gisele.core.geometry import WGS84, project

        outline = self.aoi.shape()
        middle = outline.centroid
        clon, clat = float(middle.x), float(middle.y)
        area_km2 = float(project(outline, WGS84, self.aoi.crs).area) / 1e6
        radius = self.biomass_reach_km + math.sqrt(area_km2 / math.pi)
        dlat = radius / 110.57 + CELL_DEG
        dlon = radius / (111.32 * math.cos(math.radians(clat))) + CELL_DEG
        columns = {
            "mapspam-2020": ("mapspam", tuple(c for cs in CEREALS.values() for c in cs)),
            "glw4": ("glw4", ("cattle_heads",)),
        }
        # the seasonal residue limit: the GGCMI calendar's cells over the same squares, half a
        # degree wider, only with the switch on
        if self.residue_seasonal:
            columns["ggcmi-crop-calendar"] = ("ggcmi", ("maturity_day",))
        payload: dict[str, Any] = {"cell_deg": CELL_DEG}
        prov: list[Provenance] = []
        missing: list[str] = []
        for dataset, (name, cols) in columns.items():
            table, _src = pv._extract_table(self.ctx, dataset, self.aoi.iso3)
            entry = pv._entry(self.ctx, dataset, self.aoi.iso3) if table is not None else None
            if table is None or entry is None:
                missing.append(dataset)
                continue
            lon = np.asarray(table.column("lon").to_pylist(), dtype=float)
            lat = np.asarray(table.column("lat").to_pylist(), dtype=float)
            pad = 0.5 if name == "ggcmi" else 0.0
            near = (np.abs(lon - clon) <= dlon + pad) & (np.abs(lat - clat) <= dlat + pad)
            payload[name] = {
                "lon": lon[near].tolist(),
                "lat": lat[near].tolist(),
                **{
                    c: np.asarray(table.column(c).to_pylist(), dtype=float)[near].tolist()
                    for c in cols
                },
            }
            if name == "ggcmi":
                crops = np.asarray(table.column("crop").to_pylist(), dtype=object)
                payload[name]["crop"] = crops[near].tolist()
            prov.append(
                Provenance(
                    dataset_id=entry.dataset_id,
                    version=entry.version,
                    mode=entry.mode,
                    tag=Tag.PROXY,
                    licence=entry.licence,
                    attribution=entry.attribution,
                    uri=entry.uri,
                    retrieved_at=now_iso(),
                    checksum=entry.checksum,
                )
            )
        if not prov:
            return Artefact(
                payload={},
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"no MapSPAM 2020 or GLW4 cut for {self.aoi.iso3}",
            )
        artefact = Artefact(
            payload=payload,
            provenance=tuple(prov),
            note=f"not in the catalogue for {self.aoi.iso3}: {', '.join(missing)}"
            if missing
            else None,
        )
        self.ctx.ledger.record_artefact(artefact)
        return artefact

    def _wind_point(self) -> Artefact[dict[str, Any]]:
        """The hourly wind of the solar typical year: PVGIS's `tmy` at the solar year's point, asked
        from the solar year's database, so its months are the solar year's; where the solar year is
        NASA POWER's (the solar fallback), NASA POWER's `WS50M` in that year. No solar year, or a
        PVGIS one without its database, gives no hours: never another source's hours beside the
        solar year's."""
        solar = self.get("solar")
        source = resource.source_of(solar) if solar.available else None
        request = (solar.payload.get("mounting") or {}).get("request") or {}
        database = request.get("raddatabase")
        fetch: Callable[[], Artefact[dict[str, Any]]]
        if source == "nasa-power":
            who = "NASA POWER"

            def fetch() -> Artefact[dict[str, Any]]:
                return resource.WIND_POINT.fetch_power(self.ctx, self.lat, self.lon, self.aoi.iso3)

        elif source == "pvgis" and database:
            who = "PVGIS"

            def fetch() -> Artefact[dict[str, Any]]:
                return resource.WIND_POINT.fetch_point(
                    self.ctx, self.lat, self.lon, self.aoi.iso3, str(database)
                )

        else:
            return Artefact(
                payload={},
                provenance=(),
                status=Status.UNAVAILABLE,
                note="no solar year to pair the hours with",
            )
        try:
            return fetch()
        except Exception as exc:  # the means stand without the hours
            return Artefact(
                payload={},
                provenance=(),
                status=Status.UNAVAILABLE,
                note=f"{who} gave no year of wind ({type(exc).__name__}: {str(exc)[:120]})",
            )

    @property
    def lat(self) -> float:
        return float(self.aoi.shape().centroid.y)

    @property
    def lon(self) -> float:
        return float(self.aoi.shape().centroid.x)

    def _attributes(self) -> tuple[Artefact[FeatureSet], Artefact[FeatureSet], str]:
        """Building and cell attributes: the precompute when it covers the site, else live."""
        ctx, aoi = self.ctx, self.aoi
        iso3 = aoi.iso3 or ""
        poly = aoi.shape()
        hrea_year = adapters.HREA.year_for(self.as_of_year)
        path = "live"
        result = None
        if self.as_of_year is None or hrea_year == adapters.HREA.year_for(None):
            result = pc.read_precomputed(ctx, iso3, poly)
            if result is not None:
                path = "precompute"
        if result is None:
            inputs = pc.Inputs(
                ctx=ctx,
                iso3=iso3,
                persons_per_household=_pph(self.get("country")[0]),
                lines=_line_index(self.get("grid")),
                as_of_year=self.as_of_year,
            )
            result = pc.live_attributes(inputs, poly)
        buildings, cells = result
        if path == "precompute":
            prov = Provenance(
                dataset_id="gisele-precompute",
                version=pc.PRECOMPUTE_VERSION,
                mode=Mode.PRECOMPUTE,
                tag=Tag.PROXY,
                licence="ODbL-1.0",
                attribution="GISEle-L precompute from Overture, HREA, WorldPop and the grid lines",
                retrieved_at=now_iso(),
            )
            ctx.ledger.record(prov)
            provs: tuple[Provenance, ...] = (prov,)
            # the homesteads, where the country has them: each building's compound, its role and the
            # household the calibration left it
            tables = homesteads.tables_for(ctx, iso3, self.homesteads_fill, self.homesteads_caps)
            joined = homesteads.site_columns(ctx, iso3, buildings, rule_version=tables)
            if joined is not buildings:
                buildings = joined
                h = Provenance(
                    dataset_id=homesteads.HOMESTEADS_ID,
                    version=(
                        f"{tables}-{pc.PRECOMPUTE_VERSION}"
                        if tables
                        else homesteads.current_version(ctx, iso3) or homesteads.version()
                    ),
                    mode=Mode.PRECOMPUTE,
                    tag=Tag.PROXY,
                    licence=source(homesteads.HOMESTEADS_ID).licence,
                    attribution=source(homesteads.HOMESTEADS_ID).attribution,
                    retrieved_at=now_iso(),
                )
                ctx.ledger.record(h)
                provs = (prov, h)
        else:
            provs = tuple(
                p
                for p in ctx.ledger.rows()
                if p.dataset_id
                in {
                    "overture-buildings",
                    "overture-segments",
                    "overture-places",
                    "hrea-lightscore",
                    "worldpop-pop-100m",
                    "grid-lines",
                }
            )
        return (
            Artefact(payload=buildings, provenance=provs),
            Artefact(payload=cells, provenance=provs),
            path,
        )

    def _wealth(self) -> Artefact[Any]:
        """The site's buildings against the relative wealth index: each one's cell and its
        footprint rank among every residential building of that cell."""
        from gisele.data import wealth

        ctx, iso3 = self.ctx, self.aoi.iso3 or ""
        rwi = wealth.read_rwi(ctx, iso3)
        tiles = wealth.read_tiles(ctx, iso3)
        if rwi.payload is None or tiles.payload is None:
            why = "; ".join(n for n in (rwi.note, tiles.note) if n) or "no index"
            return Artefact(
                payload=None,
                provenance=rwi.provenance + tiles.provenance,
                status=Status.UNAVAILABLE,
                note=why,
            )
        national = wealth.national(rwi.payload, tiles.payload, iso3)
        buildings = self.get("attributes")[0].payload
        # the tables the site's homesteads come from, so its cell can be read from them too
        tables = homesteads.tables_for(ctx, iso3, self.homesteads_fill, self.homesteads_caps)
        inputs = wealth.site_inputs(ctx, iso3, buildings, national, run_tables=tables)
        return Artefact(payload=inputs, provenance=rwi.provenance + tiles.provenance)

    def _consumption(self) -> Artefact[Any]:
        from gisele.data import wealth

        row = self.get("country")[0] or {}
        fx = float(row.get("fx_per_usd") or 1.0)
        return wealth.consumption_distribution(
            self.ctx, self.aoi.iso3 or "", fx, str(row.get("currency") or "USD")
        )

    def _household_size(self) -> Artefact[Any]:
        from gisele.data import wealth

        province = self.card.province.value if isinstance(self.card.province.value, str) else None
        stratum = self.card.stratum.value if isinstance(self.card.stratum.value, str) else None
        rural = None if stratum is None else stratum == "rural"
        return wealth.household_size(self.ctx, self.aoi.iso3 or "", province, rural)

    def _census_household_size(self) -> Artefact[Any]:
        """The census cells the household size lookup reads, with the national division areas for
        the province's code; none outside the census's countries."""
        from gisele.data import household_size

        def divisions() -> Any:
            try:
                art = self.get("divisions")
            except Exception:
                return None
            return art.payload if art.available else None

        return household_size.census(self.ctx, self.aoi.iso3 or "", divisions)

    # ------------------------------------------------------------------ helpers for blocks


def edited_row(
    row: dict[str, str] | None, prov: Provenance, edits: dict[str, Any]
) -> tuple[dict[str, str] | None, Provenance]:
    """The country table's row with the user's edits of its columns (a bare value or
    {"value": v, "measured": true}); a column the table does not have is ignored."""
    if row is None or not edits:
        return row, prov
    out = dict(row)
    for key, raw in edits.items():
        prefix, _, col = key.partition(".")
        if prefix != "country" or col not in out:
            continue
        value = raw["value"] if isinstance(raw, dict) and "value" in raw else raw
        out[col] = "" if value is None else str(value)
    return out, prov


def _pph(row: dict[str, str] | None) -> float:
    if row and row.get("persons_per_household"):
        return float(row["persons_per_household"])
    return 4.4


_LINE_INDEX: dict[tuple[str, ...], Any] = {}


def _line_index(grid: Artefact[FeatureSet]) -> Any:
    from gisele.core.cells import LineIndex

    key = grid.sources or ("none",)
    if key not in _LINE_INDEX:
        _LINE_INDEX[key] = LineIndex(grid.payload)
    return _LINE_INDEX[key]


def unavailable(note: str) -> Artefact[FeatureSet]:
    return Artefact(payload=FeatureSet.empty(), provenance=(), status=Status.UNAVAILABLE, note=note)


__all__ = ["SiteCard", "SiteData", "pad_deg"]
