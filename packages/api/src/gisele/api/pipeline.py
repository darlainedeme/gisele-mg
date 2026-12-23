"""Glue between the data layer and the blocks: site creation and block runners.

Blocks are pure functions in `gisele.core`. This module fetches their artefacts
through the data layer (via `SiteData`) and calls them. The orchestrator runs
these functions as jobs, and `run_polygon_file` runs the whole chain for
the command line.
"""

from __future__ import annotations

import contextlib
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.block0.parsers import parse_upload
from gisele.core.block0.site import (
    EntryMode,
    SiteContext,
    SiteInput,
    SiteResult,
    define_site,
    normalise,
)
from gisele.core.block1.context import ContextInputs, ContextSheet, compute_context, grid_layer
from gisele.core.block2 import homesteads as hs
from gisele.core.block2.twin import Override, Twin, TwinInputs, build_twin
from gisele.core.features import Feature
from gisele.core.params import resolve, values
from gisele.core.types import AOI, Artefact, FeatureSet, Tag
from gisele.data import adapters, scope
from gisele.data import overture as ov
from gisele.data.adapters import DataContext
from gisele.data.precompute import PRECOMPUTE_VERSION, count_buildings
from gisele.data.sources import OVERTURE_RELEASE

ISO3_NAMES = {
    "MOZ": "Mozambique",
    "UGA": "Uganda",
    "KEN": "Kenya",
    "RWA": "Rwanda",
    "NGA": "Nigeria",
}


def extract_countries(ctx: DataContext) -> list[str]:
    return sorted(
        {
            e.iso3
            for e in ctx.catalogue.entries
            if e.dataset_id == "overture-division-areas" and e.iso3
        }
    )


def resolve_country(
    ctx: DataContext, lon: float, lat: float, polygon: BaseGeometry | None = None
) -> tuple[str | None, str | None, str | None]:
    """The country of a site: the extract countries first, then Overture live.

    The point (the centroid) decides when it lies on land. A coastal site whose
    centroid falls in a bay or an estuary goes to the extract country its
    polygon overlaps most, rather than to the live lookup (10 to 20 s).
    """

    def found(iso3: str) -> tuple[str, str, str]:
        entry = ctx.catalogue.current("overture-division-areas", iso3)
        version = entry.version if entry else OVERTURE_RELEASE
        return iso3, ISO3_NAMES.get(iso3, iso3), f"overture-division-areas@{version}"

    point = shapely.Point(lon, lat)
    overlaps: list[tuple[float, str]] = []
    for iso3 in extract_countries(ctx):
        border = adapters.country_border(ctx, iso3)
        if border is None:
            continue
        if border.contains(point):
            return found(iso3)
        if polygon is not None and border.intersects(polygon):
            overlaps.append((float(shapely.intersection(border, polygon).area), iso3))
    if overlaps:
        return found(max(overlaps)[1])
    try:
        table = ov.read_live("division_areas", (lon - 0.001, lat - 0.001, lon + 0.001, lat + 0.001))
    except Exception:
        return None, None, None
    geoms = shapely.from_wkb(table.column("geometry").to_numpy(zero_copy_only=False))
    for i, g in enumerate(geoms):
        if table.column("subtype")[i].as_py() == "country" and g.contains(shapely.Point(lon, lat)):
            iso2 = table.column("country")[i].as_py()
            iso3 = ov.ISO2_TO_ISO3.get(iso2, iso2)
            return (
                iso3,
                table.column("name")[i].as_py(),
                f"overture-division-areas@{OVERTURE_RELEASE} (live)",
            )
    return None, None, None


def covered_country_at(ctx: DataContext, lon: float, lat: float) -> str | None:
    """The name of the country with data (an extract country) that a point lies in, or None: the
    search box's test for a pair typed the wrong way round. A point outside a country's bounding box
    is outside it with no border read."""
    point = shapely.Point(lon, lat)
    for iso3 in extract_countries(ctx):
        box = ov.COUNTRY_BOUNDS.get(iso3)
        if box is not None and not (box[0] <= lon <= box[2] and box[1] <= lat <= box[3]):
            continue
        border = adapters.country_border(ctx, iso3)
        if border is not None and border.contains(point):
            return ISO3_NAMES.get(iso3, iso3)
    return None


def app_site(site: SiteResult) -> SiteResult:
    """The site as this app registers it: production's id for production, and for a preview
    an id salted with its app (`scope.site_id`). The registry's site row holds the
    site card a run reads, and an entry mode saves it again over the row; a preview with
    its own id never writes over a site card production reads, nor reads one of production's."""
    if site.card is None or scope.app() is None:
        return site
    card = site.card.model_copy(update={"site_id": scope.site_id(site.card.site_id)})
    return site.model_copy(update={"card": card})


def guard_context(ctx: DataContext, poly: BaseGeometry) -> SiteContext:
    """What block 0's guards read of a polygon (`define_site`: the area, the building count and the
    border): its country, the country's border and its buildings. Site creation (`make_site`) builds
    on it, and the DRE Atlas selection's preview runs the guards on it alone (`site_guards`), so the
    preview refuses and warns as creation then does."""
    c = poly.centroid
    iso3, name, source = resolve_country(ctx, float(c.x), float(c.y), poly)
    border = adapters.country_border(ctx, iso3) if iso3 else None
    # the polygon's buildings, counted before the run for block 0's guard: a count that fails to
    # read leaves the card without one, never refuses the site
    n_buildings = None
    if iso3:
        with contextlib.suppress(Exception):  # the count only guards; the run reads them
            n_buildings = count_buildings(ctx, iso3, poly)
    return SiteContext(
        iso3=iso3,
        country_name=name,
        country_source=source,
        border=border,
        buildings=n_buildings,
        buildings_sources=(f"gisele-precompute@{PRECOMPUTE_VERSION}",)
        if n_buildings is not None
        else (),
    )


def site_guards(ctx: DataContext, geom: BaseGeometry, inp: SiteInput) -> SiteResult:
    """Block 0's refusal and warnings for a polygon, without making the site: `define_site`
    on `guard_context`, nothing stored. The card it returns lacks what only creation reads
    (the divisions, the settlement class, the Atlas settlement) and is not kept."""
    poly = normalise(geom)
    return define_site(poly, inp, SiteContext() if poly.is_empty else guard_context(ctx, poly))


def make_site(ctx: DataContext, geom: BaseGeometry, inp: SiteInput) -> SiteResult:
    poly = normalise(geom)
    if poly.is_empty:
        return app_site(define_site(poly, inp, SiteContext()))
    c = poly.centroid
    lon, lat = float(c.x), float(c.y)
    guard = guard_context(ctx, poly)
    iso3 = guard.iso3
    sources: list[str] = []
    divisions = None
    ghsl = None
    if iso3:
        div = adapters.DIVISIONS.fetch_national(ctx, iso3)
        if div.available:
            divisions = div.payload
            sources.extend(div.sources)
        g = adapters.GHSL.fetch_bounds(ctx, (lon - 0.01, lat - 0.01, lon + 0.01, lat + 0.01), iso3)
        if g.available:
            ghsl = g.payload
            sources.extend(g.sources)
    dre = None
    dre_sources: tuple[str, ...] = ()
    if iso3:
        from gisele.core.types import AOI as _AOI

        probe = _AOI(
            geometry=shapely.geometry.mapping(poly), buffer_m=0.0, crs="", iso3=iso3, hash=""
        )
        d = adapters.DRE_SETTLEMENTS.fetch(ctx, probe)
        if d.available:
            dre, dre_sources = d.payload, d.sources
    sctx = guard.model_copy(
        update={
            "divisions": divisions,
            "ghsl": ghsl,
            "sources": tuple(sources),
            "dre": dre,
            "dre_sources": dre_sources,
        }
    )
    return app_site(define_site(poly, inp, sctx))


def _str_or_none(v: Any) -> str | None:
    return None if v is None or v == "" else str(v)


def site_pin(card: Any, shape: Any) -> tuple[float, float]:
    """Where a site sits on a map: block 0's centroid, or a point on the outline's surface where a
    concave outline's centroid falls outside it, so the pin sits inside its own shape. The card's
    centroid itself is left as block 0 computed it."""
    import shapely.geometry

    lon, lat = float(card.centroid["lon"]), float(card.centroid["lat"])
    if shape.is_empty or shape.covers(shapely.geometry.Point(lon, lat)):
        return lon, lat
    p = shape.representative_point()  # GEOS's point on surface, as PostGIS's
    return float(p.x), float(p.y)


def store_site(registry: Any, card: Any, aoi: AOI) -> None:
    """The site store's columns: the polygon's hash, the divisions and the site's pin (`site_pin`),
    for the saved-studies list and Home's map."""
    from gisele.core.geometry import site_hash

    shape = aoi.shape()
    registry.set_site_store(
        card.site_id,
        site_hash(shape),
        (_str_or_none(card.province.value), _str_or_none(card.district.value), None),
        site_pin(card, shape),
    )


def _earliest(elements: list[dict[str, Any]], kind: str, top_kv: float) -> str | None:
    """The earliest creation date among the OSM elements at a point that are of the
    candidate's kind: an MV line (up to `top_kv`, or an untagged minor line or cable), an
    HV line (above it) or a substation."""
    from gisele.data.mirror.grid import parse_voltage_kv

    def kind_of(e: dict[str, Any]) -> str:
        if e.get("power") == "substation":
            return "substation"
        kv = parse_voltage_kv(e.get("voltage"))
        if kv is None:
            return "line" if e.get("power") in ("minor_line", "cable") else "unknown"
        return "hv" if kv > top_kv else "line"

    dates = sorted(str(e["created"]) for e in elements if e.get("created") and kind_of(e) == kind)
    return dates[0] if dates else None


def _mapped_line_dates(
    data: Any, grid: Any, as_of: int, assumptions: dict[str, Any] | None = None
) -> tuple[dict[str, str | None] | None, str | None]:
    """For a back-cast (as-of year before the run year), when each of the nearest mapped connection
    points was mapped in OSM (each by the elements of its own kind), every one of them, so the
    back-cast's grid holds every point that existed by the end of the as-of year; and the HV
    corridor's date when one is nearer. Block 1's ceiling and candidate count are the run's, under
    its edits, as block 1 reads them. None for a run about today."""
    from gisele.core.block1.context import PARAMS as P1
    from gisele.core.block1.context import hv_mask, mapped_candidates, mapped_mask
    from gisele.core.params import resolve, values
    from gisele.data.osm_dates import OSM_WAY_DATES

    if as_of >= int(data.card.run_year) or not grid.available or not len(grid.payload):
        return None, None
    p1 = values(resolve(P1, assumptions, "block1"))
    top = float(p1["mv_max_kv"])
    out: dict[str, str | None] = {}
    notes = []
    fs = grid.payload
    cands = mapped_candidates(fs, data.aoi, int(p1["asof_candidates"]), mapped_mask(fs, top))
    for c in cands:
        art = OSM_WAY_DATES.at(data.ctx, c["lon"], c["lat"])
        if not art.available:
            notes.append(art.note or "the OSM API did not answer")
            out[c["id"]] = None
            continue
        out[c["id"]] = _earliest(art.payload.get("ways") or [], c["kind"], top)
    hv = mapped_candidates(fs, data.aoi, 1, hv_mask(fs, top))
    if hv and (not cands or hv[0]["edge_km"] < cands[0]["edge_km"]):
        art = OSM_WAY_DATES.at(data.ctx, hv[0]["lon"], hv[0]["lat"])
        if art.available:
            out[hv[0]["id"]] = _earliest(art.payload.get("ways") or [], "hv", top)
    return out, "; ".join(notes) or None


def run_context(
    data: Any, assumptions: dict[str, Any] | None = None
) -> tuple[ContextSheet, dict[str, Any]]:
    from gisele.api.sitedata import SiteData

    assert isinstance(data, SiteData)
    row, row_prov = data.get("country")
    buildings, _cells, path = data.get("attributes")
    grid = data.get("grid")
    hrea_year = adapters.HREA.year_for(data.as_of_year) if data.aoi.iso3 else None
    as_of = int(data.card.as_of_year.value) if data.card.as_of_year.value else data.card.run_year
    line_dates, dates_note = _mapped_line_dates(data, grid, as_of, assumptions)
    inp = ContextInputs(
        dre=data.get("dre"),
        aoi=data.aoi,
        card=data.card,
        grid=grid,
        infrastructure=data.get("infrastructure"),
        buildings=buildings,
        worldpop=data.get("worldpop"),
        worldcover=data.get("worldcover"),
        protected=data.get("protected"),
        country=row,
        country_source=f"{row_prov.dataset_id}@{row_prov.version}",
        hrea_year=hrea_year if buildings.available else None,
        as_of_year=as_of,
        line_dates=line_dates,
        line_dates_note=dates_note,
        assumptions=assumptions,
        ghsl_pop=data.get("ghsl_pop"),
        wealth=data.get("wealth"),
        consumption=data.get("consumption"),
        household_size=data.get("household_size"),
        grid_planned=data.get("grid_planned"),
        snapshot=adapters.COUNTRY_TABLE.snapshot(data.aoi.iso3 or ""),
    )
    sheet = compute_context(inp)
    sheet.vintages = vintages(data, path)
    layers = {
        "grid": grid_layer(grid.payload, data.aoi, float(inp_radius(assumptions)))
        if grid.available
        else _empty_fc(),
        "protected": _protected_layer(data.get("protected").payload, data.aoi),
    }
    return sheet, layers


def inp_radius(assumptions: dict[str, Any] | None) -> float:
    """Block 1's grid layer radius (m) under the user's edits."""
    from gisele.core.block1.context import PARAMS as B1

    return float(values(resolve(B1, assumptions, "block1"))["grid_layer_radius_m"])


def run_twin(
    data: Any,
    overrides: dict[str, Override] | None = None,
    assumptions: dict[str, Any] | None = None,
    features: tuple[Feature, ...] = (),
) -> Twin:
    row, _ = data.get("country")
    pph = float(row["persons_per_household"]) if row and row.get("persons_per_household") else 4.4
    census, survey = data.get("census_household_size"), data.get("household_size")
    buildings, _cells, _path = data.get("attributes")
    hrea = None
    if any(f.kind == "building_added" for f in features):
        geoms = [shapely.geometry.shape(f.geometry) for f in features if f.kind == "building_added"]
        bounds = shapely.union_all(geoms).bounds
        got = adapters.HREA.fetch_bounds(data.ctx, bounds, data.aoi.iso3 or "", data.as_of_year)
        hrea = got.payload if got.available else None
    inp = TwinInputs(
        aoi=data.aoi,
        card=data.card,
        buildings=buildings,
        roads=data.get("roads"),
        infrastructure=data.get("infrastructure"),
        places=data.get("places"),
        water=data.get("water"),
        grid=data.get("grid"),
        persons_per_household=pph,
        persons_per_household_tag=edit_tag(data.country_edits.get("country.persons_per_household")),
        census=census.payload if census.available else None,
        survey=survey.payload if survey.available else None,
        survey_sources=survey.sources if survey.available else (),
        overrides=overrides or {},
        dre_inside=dre_inside(data),
        assumptions=assumptions,
        official=official_lists(data),
        household_check=household_check(data),
        features=features,
        hrea=hrea,
        ring_buildings=(
            override_ring(data) if hs.override_distances(assumptions or {}) is not None else None
        ),
    )
    return build_twin(inp)


def override_ring(data: Any, width_m: float = hs.OVERRIDE_RING_M) -> FeatureSet | None:
    """The precompute's buildings within `width_m` of the site and outside it (centres, as
    block 2 takes a site's), with their homestead columns: read only where a run sets the
    homestead-distance override, so a rebuilt homestead across the outline is read whole.
    None where the precompute does not cover the site."""
    from gisele.data import homesteads as dhs
    from gisele.data.precompute import read_precomputed

    iso3 = data.aoi.iso3 or ""
    poly = data.aoi.shape()
    lat = float(poly.centroid.y)
    # degrees of longitude here: the larger, so the ring is at least `width_m` wide everywhere
    deg = width_m / (hs.M_PER_DEG_LON * max(float(np.cos(np.radians(lat))), 0.2))
    got = read_precomputed(data.ctx, iso3, poly.buffer(deg))
    if got is None:
        return None
    ring = got[0]
    if not len(ring):
        return ring
    inside = shapely.contains_xy(
        poly, ring.column("lon").astype(float), ring.column("lat").astype(float)
    )
    ring = ring.take(np.flatnonzero(~inside))
    tables = dhs.tables_for(
        data.ctx,
        iso3,
        bool(getattr(data, "homesteads_fill", False)),
        bool(getattr(data, "homesteads_caps", False)),
    )
    return dhs.site_columns(data.ctx, iso3, ring, rule_version=tables) if len(ring) else ring


def edit_tag(raw: Any) -> Tag:
    """The tag of the user's edit of the country table's persons per household: user for a
    what-if, measured for a quote or survey figure, default when there is no edit."""
    if raw is None:
        return Tag.DEFAULT
    if isinstance(raw, dict) and "value" in raw:
        return Tag.MEASURED if raw.get("measured") else Tag.USER
    return Tag.USER


def household_check(data: Any) -> tuple[dict[str, Any], ...]:
    """The country's national check of the household rules, where it has one; a fetch that fails
    leaves the pages without the check, never the run."""
    try:
        rows, _prov = data.get("household_check")
    except Exception:
        return ()
    return tuple(rows or ())


def official_lists(data: Any) -> tuple[Any, ...]:
    """The country's official facility lists: Mozambique's MISAU master health facility list and
    INGD school network, where the catalogue has them."""
    from gisele.core.block2.official import OfficialList

    return (
        OfficialList(
            "health",
            "official:misau",
            "MISAU master health facility list",
            "2017",
            data.get("health_facilities"),
        ),
        OfficialList(
            "school", "official:ingd", "INGD national school network", "2022", data.get("schools")
        ),
    )


def dre_inside(data: Any) -> bool | None:
    """Tier 3 of the served evidence, from the DRE Atlas settlements (blocks 1 and 2 agree)."""
    from gisele.core.block1 import served as srv

    dre = data.get("dre")
    return srv.dre_evidence(dre.payload if dre.available else None, data.aoi).inside


VINTAGE_INPUTS = ("grid", "infrastructure", "worldpop", "worldcover", "protected", "dre")


def vintages(data: Any, path: str) -> list[dict[str, Any]]:
    """Each layer block 1 read, with its version and vintage, for the as-of statement
    (block 1 test 2). Taken from block 1's own inputs, not from the run's ledger, which
    the other blocks' fetches fill in the background in no fixed order."""
    _row, country = data.get("country")
    buildings, cells, _path = data.get("attributes")
    provs = [country, *buildings.provenance, *cells.provenance]
    for name in VINTAGE_INPUTS:
        provs.extend(data.get(name).provenance)
    seen: dict[tuple[str, str, str], dict[str, Any]] = {}
    for p in provs:
        key = (p.dataset_id, p.version, p.mode.value)
        seen.setdefault(
            key,
            {"dataset": p.dataset_id, "version": p.version, "mode": p.mode.value, "note": p.note},
        )
    rows = list(seen.values())
    rows.append({"dataset": "building-attributes", "version": path, "mode": path, "note": None})
    return sorted(rows, key=lambda r: (r["dataset"], r["version"], r["mode"]))


def _empty_fc() -> dict[str, Any]:
    return {"type": "FeatureCollection", "features": []}


def _protected_layer(fs: FeatureSet, aoi: AOI) -> dict[str, Any]:
    if len(fs) == 0:
        return _empty_fc()
    from gisele.core.block1.context import PROTECTED_CLASSES

    keep = (fs.column("subtype") == "protected") | np.isin(
        fs.column("class"), list(PROTECTED_CLASSES)
    )
    feats = []
    for i in np.flatnonzero(keep):
        feats.append(
            {
                "type": "Feature",
                "geometry": shapely.geometry.mapping(fs.geometry[i]),
                "properties": {
                    "id": str(fs.column("id")[i]),
                    "name": fs.column("name")[i],
                    "class": fs.column("class")[i],
                },
            }
        )
    return {"type": "FeatureCollection", "features": feats}


def run_polygon_file(path: str, **params: Any) -> dict[str, Any]:
    """Blocks 0 to 3 on a polygon file, locally (the command line)."""
    from gisele.api.runner import run_site_blocks

    geom = parse_upload(Path(path).name, Path(path).read_bytes())
    ctx = DataContext.from_env()
    inp = SiteInput(
        mode=EntryMode.UPLOAD, name=Path(path).stem, as_of_year=params.get("as_of_year")
    )
    site = make_site(ctx, geom, inp)
    if not site.ok or site.aoi is None or site.card is None:
        raise ValueError(site.refused or "site refused")
    return run_site_blocks(ctx, site.aoi, site.card, params)


def new_pool(size: int = 16) -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=size, thread_name_prefix="gisele-site")


def timed(fn: Any, *args: Any, **kwargs: Any) -> tuple[Any, float]:
    t = time.perf_counter()
    out = fn(*args, **kwargs)
    return out, time.perf_counter() - t


__all__ = [
    "Artefact",
    "make_site",
    "new_pool",
    "resolve_country",
    "run_context",
    "run_polygon_file",
    "run_twin",
    "vintages",
]
