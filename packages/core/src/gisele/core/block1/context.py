"""The site's context: distances to the grid and to its plan, who is already served (HREA plus
line evidence in three tiers, see `served`), people and place (WorldPop with the building-count
cross-check, GHSL class, WorldCover shares), protected areas, and the as-of year for HREA. An
indicator that isn't computed yet is in the sheet with status `not_yet_computed` and the reason.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
import shapely
from pydantic import BaseModel, Field
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points

from gisele.core import household_size as hsz
from gisele.core.block0.site import SiteCard
from gisele.core.block1 import people
from gisele.core.block1 import served as srv
from gisele.core.block1 import snapshot as snap
from gisele.core.block2 import household_rule as hrule
from gisele.core.geometry import WGS84, project
from gisele.core.params import param, resolve, values
from gisele.core.types import AOI, Artefact, FeatureSet, RasterWindow, Status, Tag, Value

CODE_VERSION = "block1/31"
OUTPUT_CODE_VERSION = "block1/17"
# what a back-cast that reads line dates, or a run counted by block 2's rule before
# homesteads, prints: 22's bytes, which this code keeps (one version for one output)
PRINTED_VERSION = "block1/22"
SNAPSHOT_VERSION = "block1/24"
PROTECTED_VERSION = "block1/25"


def sliver(share: float) -> bool:
    """An area inside the site whose share would print as 0% at a whole percent (0.5% and
    under), which reads "under 1% of the site" since 25."""
    return f"{share:.0%}" == "0%"


PARAMS = {
    "hrea_threshold": srv.PARAMS["hrea_threshold"],
    "served_share_threshold": param(
        0.5,
        None,
        "share of buildings above the HREA threshold for the already-electrified flag; "
        "the country table has no country value yet",
    ),
    "drop_distance_m": srv.PARAMS["drop_distance_m"],
    "protected_buffer_m": param(1000.0, "m", "inside or within 1 km"),
    "grid_layer_radius_m": param(
        20_000.0, "m", "grid lines drawn on the map within this distance of the site"
    ),
    "uncertain_ratio": param(
        0.5,
        "share",
        "grid location uncertain when gridfinder's predicted line is nearer than this share "
        "of the mapped distance",
    ),
    "uncertain_gap_km": param(
        10.0,
        "km",
        "or when it is more than this much nearer than the mapped line",
    ),
    "asof_candidates": param(
        6, "lines", "mapped connection points checked, nearest first, for the as-of distance"
    ),
    # the MV ceiling of a grid connection point and of a served-evidence line
    "mv_max_kv": srv.PARAMS["mv_max_kv"],
    "arrival_substation_km": param(
        10.0,
        "km",
        "a planned transmission line counts toward the grid-arrival class only with a "
        "substation, planned or mapped, within this distance of the site; a placeholder",
    ),
    "wealth_between_share": param(
        0.5,
        "share of variance",
        "the share of household wealth variance that lies between the "
        "relative wealth index's 2.4 km cells, which weighs a building's cell against its "
        "footprint's rank within the cell (a Gaussian copula); a placeholder until the DHS "
        "2022-23 household wealth scores give the share between clusters. Block 3 reads it too",
    ),
    "fill_wealth_from_site": param(
        True,
        "on/off",
        "15 Dec 2026: where the census fill puts more than one household on a homestead, the "
        "added households take the site's own spread of wealth, not their homestead's. The fill "
        "follows roofed area, so they sit on the largest roofs, and the roof is the wealth "
        "proxy: each was counted as rich. On by default; off, every household of a "
        "homestead takes its roof's rank. Block 3 reads it too",
        sources=("docs/methods/02-context.md",),
    ),
    "wealth_rank_run_tables": param(
        True,
        "on/off",
        "15 Dec 2026: a homestead's roofed area is ranked among the homesteads of its index "
        "cell grouped by the same rule as the site's own (the tables the run reads). The cell "
        "was read from the tables before rule 2, so a site's homesteads were compared with "
        "homesteads of another grouping. On by default; off, the catalogue's tables, as "
        "before. Block 3 reads it too",
        sources=("docs/methods/02-context.md",),
    ),
}
MAPPED_SOURCE = (
    "the grid connection point: the nearest MV line (up to 33 kV) or substation mapped in "
    "OpenStreetMap (mapped lines by default, gridfinder's prediction a sensitivity, an HV line "
    "alone no connection point; 66 kV is sub-transmission)"
)
HV_CORRIDOR = "HV corridor, needs a new substation"

WORLDCOVER_CLASSES = {
    10: "tree cover",
    20: "shrubland",
    30: "grassland",
    40: "cropland",
    50: "built-up",
    60: "bare or sparse vegetation",
    70: "snow and ice",
    80: "permanent water",
    90: "herbaceous wetland",
    95: "mangroves",
    100: "moss and lichen",
}

PROTECTED_CLASSES = {
    "national_park",
    "nature_reserve",
    "protected_area",
    "wilderness_area",
    "state_park",
    "conservation",
    "wildlife_refuge",
    "marine_protected_area",
}

S31, S32, S33, S33A, S34, S35, S36, S37 = (
    "3.1 Grid and plan",
    "3.2 Already served",
    "3.3 People and place",
    "3.3a Remoteness and logistics",
    "3.4 Grid-arrival risk",
    "3.5 Protected areas",
    "3.6 DRE cross-check",
    "3.7 As-of year",
)

WB_GRID_NOTE = (
    "needs the World Bank Africa grid map (existing and planned lines by voltage, "
    "energydata.info), "
    "hosted on datacatalogfiles.worldbank.org, which is not mirrored yet"
)


class Indicator(BaseModel):
    key: str
    section: str
    label: str
    value: Value


class Flag(BaseModel):
    key: str
    label: str
    state: Literal["yes", "likely", "no", "undetermined", "not_yet_computed"]
    evidence: list[str]
    tag: Tag | None = None


class ContextSheet(BaseModel):
    site_id: str
    aoi_hash: str
    iso3: str | None
    as_of_year: int
    run_year: int
    hrea_year: int | None
    flags: list[Flag]
    indicators: list[Indicator]
    vintages: list[dict[str, Any]]
    served_building_ids: list[str]
    protected_overlap: dict[str, Any] | None
    parameters: dict[str, Value]
    # each protected area the site polygon overlaps: its id, name, class and share of the site's
    # area, largest first
    protected_inside: list[dict[str, Any]] = Field(default_factory=list)
    # the grid layer's feature ids behind each distance (current, as_of, hv_corridor,
    # gridfinder), nearest first: what block 9 routes the MV line to
    grid_targets: dict[str, list[str]] = Field(default_factory=dict)
    # the relative wealth index's cells under the site, their error against the spread
    # between cells, and the households' consumption (the context page's wealth panel)
    wealth: dict[str, Any] | None = None
    code_version: str = OUTPUT_CODE_VERSION


@dataclass
class ContextInputs:
    aoi: AOI
    card: SiteCard
    grid: Artefact[FeatureSet]
    infrastructure: Artefact[FeatureSet]
    buildings: Artefact[FeatureSet]
    worldpop: Artefact[RasterWindow]
    worldcover: Artefact[RasterWindow]
    protected: Artefact[FeatureSet]
    country: dict[str, str] | None
    country_source: str
    hrea_year: int | None
    as_of_year: int
    dre: Artefact[FeatureSet] | None = None  # DRE Atlas settlements around the site
    # the earliest OSM creation date of the power ways at each mapped candidate's
    # nearest point (feature id -> ISO date, None when not found), for the as-of distance
    line_dates: dict[str, str | None] | None = None
    line_dates_note: str | None = None
    # the user's edits, "block1.<name>", and block 2's household rule (hrule.CONTEXT_EDITS)
    assumptions: Mapping[str, Any] | None = None
    # GHS-POP, the index's cells and footprint ranks, the consumption distribution and the
    # province's households by size
    ghsl_pop: Artefact[RasterWindow] | None = None
    wealth: Artefact[Any] | None = None
    consumption: Artefact[Any] | None = None
    household_size: Artefact[Any] | None = None
    # the grid-planned layer, read for the arrival evidence; None, or a country without
    # the layer, keeps block 1's rows as they were
    grid_planned: Artefact[FeatureSet] | None = None
    # the country table's snapshot rows of the site's country (block1/24); None, or none for
    # the country, keeps block 1's rows as they were
    snapshot: list[dict[str, str]] | None = None


def _pixels_inside(win: RasterWindow, poly: BaseGeometry) -> tuple[np.ndarray, np.ndarray]:
    """Values of the pixels whose centres lie inside `poly`, and the mask."""
    h, w = win.data.shape
    a, _, c, _, e, f = win.transform
    xs = c + (np.arange(w) + 0.5) * a
    ys = f + (np.arange(h) + 0.5) * e
    gx, gy = np.meshgrid(xs, ys)
    shapely.prepare(poly)
    mask = shapely.contains_xy(poly, gx.ravel(), gy.ravel()).reshape(h, w)
    return win.data[mask], mask


def _v(
    value: Any, unit: str | None, tag: Tag, sources: tuple[str, ...], note: str | None = None
) -> Value:
    return Value(value=value, unit=unit, tag=tag, sources=sources, note=note)


# the country table's tariff columns in USD and as set in the country's currency
LOCAL_TARIFF = {
    "utility_standard_usd_kwh": "utility_standard_local_kwh",
    "utility_lifeline_usd_kwh": "utility_lifeline_local_kwh",
    "minigrid_tariff_usd_kwh": "minigrid_tariff_local_kwh",
}


def _country_size(inp: ContextInputs) -> tuple[float, str, tuple[str, ...]] | None:
    """The site's own country's persons per household in the country table, its note and source, for
    the consumption read where the survey has no row. None where the table has no row, no figure, or
    a figure that is not finite and above zero for the country: never another country's size, never
    a non-finite consumption."""
    row = inp.country or {}
    value = hsz.usable_size(row.get("persons_per_household"))
    if value is None:
        return None
    return value, str(row.get("persons_per_household_note") or ""), (inp.country_source,)


def _as_set(row: dict[str, str], col: str, sources: tuple[str, ...]) -> Value:
    """A tariff in the currency it is set in, where the table has it from a source. A figure
    converted from USD is never shown as the tariff."""
    cur = row["currency"]
    local = row.get(LOCAL_TARIFF[col])
    if local in (None, ""):
        cite = row.get("minigrid_tariff_source") if col == "minigrid_tariff_usd_kwh" else None
        return Value.unavailable(
            f"{cur} value pending source" + (f" (USD from {cite})" if cite else ""),
            unit=f"{cur}/kWh",
        )
    fx = row.get("fx_per_usd")
    usd = f"; the USD figure is this at {cur} {fx} per USD ({row.get('fx_basis')})" if fx else ""
    return _v(
        float(local),
        f"{cur}/kWh",
        Tag.DEFAULT,
        sources,
        f"as set in {cur}, country table v0, sources {row.get('sources', '')}{usd}",
    )


def _kv(grid: FeatureSet) -> np.ndarray:
    raw = grid.columns.get("voltage_kv")
    if raw is None:
        return np.full(len(grid), np.nan)
    return np.asarray([np.nan if v is None else float(v) for v in raw], dtype=np.float64)


def mapped_mask(grid: FeatureSet, mv_max_kv: float | None = None) -> np.ndarray:
    """The grid connection points mapped in OSM: MV lines up to `mv_max_kv` (a line's voltage tag,
    or MV by the layer's rule for an untagged minor line) and substations."""
    top = float(PARAMS["mv_max_kv"].value) if mv_max_kv is None else mv_max_kv
    feature = grid.columns.get("feature", np.full(len(grid), "line", dtype=object))
    osm = grid.column("source") == "osm"
    mv = srv.mv_or_lv(grid, top)
    out: np.ndarray = osm & (((feature == "line") & mv) | (feature == "substation"))
    return out


def hv_mask(grid: FeatureSet, mv_max_kv: float | None = None) -> np.ndarray:
    """OSM-mapped lines above `mv_max_kv`: HV and transmission corridors."""
    top = float(PARAMS["mv_max_kv"].value) if mv_max_kv is None else mv_max_kv
    feature = grid.columns.get("feature", np.full(len(grid), "line", dtype=object))
    kv = _kv(grid)
    out: np.ndarray = (
        (grid.column("source") == "osm") & (feature == "line") & ~np.isnan(kv) & (kv > top)
    )
    return out


def mapped_candidates(
    grid: FeatureSet, aoi: AOI, k: int, mask: np.ndarray | None = None
) -> list[dict[str, Any]]:
    """The k nearest mapped connection points (`mapped_mask`, or the features `mask`
    picks) to the site's edge: id, kind, distance and the nearest point on each (lon,
    lat), nearest first."""
    idx = np.flatnonzero(mapped_mask(grid) if mask is None else mask)
    if not len(idx):
        return []
    feature = grid.columns.get("feature", np.full(len(grid), "line", dtype=object))
    poly_m = project(aoi.shape(), WGS84, aoi.crs)
    proj = project(grid.geometry[idx], WGS84, aoi.crs)
    d = shapely.distance(proj, poly_m)
    ids = grid.column("id")
    vkv = grid.columns.get("voltage_kv")
    names = grid.columns.get("name")
    out = []
    for j in np.argsort(d, kind="stable")[:k]:
        near = nearest_points(proj[j], poly_m)[0]
        ll = project(near, aoi.crs, WGS84)
        i = int(idx[j])
        kv = None if vkv is None else float(vkv[i])
        out.append(
            {
                "id": str(ids[i]),
                "kind": "substation" if str(feature[i]) == "substation" else "line",
                "edge_km": round(float(d[j]) / 1000, 3),
                "voltage_class": str(grid.column("voltage_class")[i]),
                "voltage_kv": None if kv is None or not np.isfinite(kv) else kv,
                "name": None if names is None or str(names[i]) in ("", "None") else str(names[i]),
                "lon": round(float(ll.x), 5),
                "lat": round(float(ll.y), 5),
            }
        )
    return out


def _top(inp: ContextInputs) -> float:
    """The MV ceiling (kV) under the user's edits."""
    return float(values(resolve(PARAMS, inp.assumptions, "block1"))["mv_max_kv"])


def _describe(c: dict[str, Any], mv_max_kv: float | None = None) -> str:
    kv = f" {c['voltage_kv']:g} kV" if c.get("voltage_kv") else ""
    name = f" '{c['name']}'" if c.get("name") else ""
    if c.get("kind") == "substation":
        return f"OSM-mapped{kv} substation{name} ({c['id']}) at {c['lon']:.5f}, {c['lat']:.5f}"
    top = float(PARAMS["mv_max_kv"].value) if mv_max_kv is None else mv_max_kv
    cls = "HV" if c.get("voltage_kv") and float(c["voltage_kv"]) > top else c["voltage_class"]
    return (
        f"OSM-mapped {cls}{kv} line{name} ({c['id']}), nearest point {c['lon']:.5f}, {c['lat']:.5f}"
    )


def _nearest(
    geoms: np.ndarray, point_m: BaseGeometry, poly_m: BaseGeometry, crs: str
) -> tuple[float | None, float | None]:
    """Distance from the centroid and from the polygon (0 when touching), in metres."""
    if len(geoms) == 0:
        return None, None
    proj = project(geoms, WGS84, crs)
    tree = shapely.STRtree(proj)
    i = tree.nearest(point_m)
    j = tree.nearest(poly_m)
    return float(shapely.distance(proj[i], point_m)), float(shapely.distance(proj[j], poly_m))


def _as_of(inp: ContextInputs, cands: list[dict[str, Any]], gsrc: tuple[str, ...]) -> Value:
    """The nearest mapped line whose OSM way existed by the end of the as-of year. A way's creation
    date is when it was mapped, not when the line was built."""
    if not cands:
        return Value.unavailable(
            f"no MV line (up to {_top(inp):g} kV) or substation mapped in OSM in the national layer"
        )
    year = int(inp.as_of_year)
    if year >= int(inp.card.run_year):
        c = cands[0]
        said = _describe(c, _top(inp))
        return _v(c["edge_km"], "km", Tag.PROXY, gsrc, f"as of the run year: {said}")
    if inp.line_dates is None:
        return Value.unavailable(
            f"the OSM ways' dates were not read ({inp.line_dates_note or 'no OSM API'})"
        )
    cutoff = f"{year}-12-31T23:59:59Z"
    later: list[str] = []
    for c in cands:
        created = inp.line_dates.get(c["id"])
        if created and created <= cutoff:
            left = f"; nearer lines mapped later: {', '.join(later)}" if later else ""
            return _v(
                c["edge_km"],
                "km",
                Tag.PROXY,
                (*gsrc, "osm-way-history"),
                f"as of {year}: {_describe(c, _top(inp))}, its OSM way created {created[:10]}; "
                "lines mapped "
                f"after {year} left out (a way's creation date is when it was mapped){left}",
            )
        later.append(
            f"{c['edge_km']} km ({c['kind']}, "
            + (f"created {created[:10]})" if created else "date not found)")
        )
    return Value.unavailable(
        f"none of the {len(cands)} nearest mapped connection points was mapped by {year}: "
        f"{', '.join(later)}"
    )


def _as_of_ids(inp: ContextInputs, cands: list[dict[str, Any]]) -> list[str]:
    """The connection points the back-cast's grid holds: those mapped by the end of the
    as-of year (all of them for a run about today; none when the dates were not read)."""
    year = int(inp.as_of_year)
    if year >= int(inp.card.run_year):
        return [c["id"] for c in cands]
    if inp.line_dates is None:
        return []
    cutoff = f"{year}-12-31T23:59:59Z"
    return [
        c["id"]
        for c in cands
        if (created := inp.line_dates.get(c["id"])) is not None and created <= cutoff
    ]


def _hv_corridor(
    inp: ContextInputs, cands: list[dict[str, Any]], hv: list[dict[str, Any]], gsrc: tuple[str, ...]
) -> Value:
    """A mapped HV line nearer than the connection point: reported apart, a village cannot tap it
    without a new HV/MV substation (block 9 prices that option as a sensitivity)."""
    if not hv:
        return Value.unavailable(
            f"no HV line above {_top(inp):g} kV mapped in OSM in the national layer"
        )
    h = hv[0]
    if cands and float(h["edge_km"]) >= float(cands[0]["edge_km"]):
        return Value.unavailable(
            f"the nearest mapped HV line, {h['edge_km']:g} km, is no nearer than the "
            f"connection point"
        )
    created = (inp.line_dates or {}).get(h["id"])
    when = f", its OSM way created {created[:10]}" if created else ""
    year = int(inp.as_of_year)
    if created and year < int(inp.card.run_year) and created > f"{year}-12-31T23:59:59Z":
        when += f" (mapped after {year}: not in the back-cast's grid)"
    return _v(
        h["edge_km"],
        "km",
        Tag.PROXY,
        gsrc,
        f"{HV_CORRIDOR}: {_describe(h, _top(inp))}{when}; nearer than the connection point, "
        "but a village "
        "cannot tap it without a new HV/MV substation (catalogue row new_substation_hv_mv)",
    )


def _uncertain(dists: dict[str, float], cands: list[dict[str, Any]], p: dict[str, Any]) -> Flag:
    """Gridfinder's predicted line against the mapped line: uncertain when the prediction is nearer
    than half the mapped distance or more than 10 km nearer."""
    gf = dists.get("mv_model")
    if not cands or gf is None:
        return Flag(
            key="grid_location_uncertain",
            label="Grid location uncertain",
            state="undetermined",
            evidence=["no mapped line" if not cands else "no gridfinder line in the layer"],
        )
    mapped = float(cands[0]["edge_km"])
    gfk = round(gf / 1000, 3)
    ratio, gap = float(p["uncertain_ratio"]), float(p["uncertain_gap_km"])
    yes = gfk < ratio * mapped or mapped - gfk > gap
    return Flag(
        key="grid_location_uncertain",
        label="Grid location uncertain",
        state="yes" if yes else "no",
        evidence=[
            f"mapped connection point (the headline distance): {mapped:g} km to the "
            f"{_describe(cands[0], float(p['mv_max_kv']))}",
            f"gridfinder predicted (sensitivity): {gfk:g} km to a modelled MV line",
            f"uncertain when the prediction is under {ratio:g} of the mapped distance or more "
            f"than {gap:g} km nearer",
        ],
        tag=Tag.PROXY,
    )


def compute_context(inp: ContextInputs) -> ContextSheet:
    params_in = resolve(PARAMS, inp.assumptions, "block1")
    p = values(params_in)
    aoi_poly = inp.aoi.shape()
    crs = inp.aoi.crs
    poly_m = project(aoi_poly, WGS84, crs)
    cent_m = poly_m.centroid
    ind: list[Indicator] = []

    def add(key: str, section: str, label: str, value: Value) -> None:
        ind.append(Indicator(key=key, section=section, label=label, value=value))

    # ------------------------------------------------------------------ 3.1 grid and plan
    grid = inp.grid.payload
    gsrc = inp.grid.sources
    targets: dict[str, list[str]] = {}
    if inp.grid.available and len(grid):
        feature = grid.columns.get("feature", np.full(len(grid), "line", dtype=object))
        vclass = grid.column("voltage_class")
        source = grid.column("source")
        line = feature == "line"
        top = float(p["mv_max_kv"])
        sets = {
            "mapped": (
                mapped_mask(grid, top),
                f"grid connection point: MV line (up to {top:g} kV) or substation mapped in "
                "OpenStreetMap",
            ),
            "mv": (line & (vclass == "MV"), "MV line (OSM or gridfinder)"),
            "mv_osm": (line & (vclass == "MV") & (source == "osm"), "MV line mapped in OSM"),
            "mv_model": (
                line & (vclass == "MV") & (source == "gridfinder"),
                "MV line predicted by gridfinder (sensitivity: gridfinder predicted)",
            ),
            "hv": (line & (vclass == "HV"), "HV line"),
            "unknown": (
                line & (vclass == "unknown"),
                "line of unknown voltage (OSM, no voltage tag)",
            ),
            "substation": (feature == "substation", "substation"),
            "transformer": (feature == "transformer", "transformer"),
            "plant": (feature == "plant", "power plant"),
        }
        dists: dict[str, float] = {}
        cands = mapped_candidates(grid, inp.aoi, int(p["asof_candidates"]), mapped_mask(grid, top))
        hv = mapped_candidates(grid, inp.aoi, 1, hv_mask(grid, top))
        mapped_line = _describe(cands[0], top) if cands else ""
        targets["current"] = [c["id"] for c in cands]
        targets["as_of"] = _as_of_ids(inp, cands)
        if hv and (not cands or float(hv[0]["edge_km"]) < float(cands[0]["edge_km"])):
            targets["hv_corridor"] = [hv[0]["id"]]
        gf = mapped_candidates(grid, inp.aoi, 3, sets["mv_model"][0])
        targets["gridfinder"] = [c["id"] for c in gf]
        for key, (mask, label) in sets.items():
            d_c, d_e = _nearest(grid.geometry[mask], cent_m, poly_m, crs)
            modelled = key in ("mv", "mv_model")
            note = (
                "existing lines; gridfinder lines are modelled from night lights and roads"
                if modelled
                else None
            )
            if key == "mapped":
                note = MAPPED_SOURCE + (f"; {mapped_line}" if mapped_line else "")
            if d_c is None:
                add(
                    f"grid.{key}.centroid_km",
                    S31,
                    f"Distance to the nearest {label}, from the centroid",
                    Value.unavailable(f"no {label} in the national grid layer"),
                )
                continue
            d_e = d_c if d_e is None else d_e
            dists[key] = d_e
            add(
                f"grid.{key}.centroid_km",
                S31,
                f"Distance to the nearest {label}, from the centroid",
                _v(round(d_c / 1000, 3), "km", Tag.PROXY, gsrc, note),
            )
            add(
                f"grid.{key}.edge_km",
                S31,
                f"Distance to the nearest {label}, from the site edge",
                _v(round(d_e / 1000, 3), "km", Tag.PROXY, gsrc, note),
            )
        add(
            "grid.mapped_asof.edge_km",
            S31,
            f"Distance to the grid connection point as of {inp.as_of_year} (mapped MV line up "
            f"to {top:g} kV or substation), from the site edge",
            _as_of(inp, cands, gsrc),
        )
        add(
            "grid.hv_corridor.edge_km",
            S31,
            f"{HV_CORRIDOR}: a mapped line above {top:g} kV nearer than the connection point, "
            "from the site edge",
            _hv_corridor(inp, cands, hv, gsrc),
        )
        grid_flag = _uncertain(dists, cands, p)
    else:
        add(
            "grid.mv.centroid_km",
            S31,
            "Distance to the nearest MV line",
            Value.unavailable(inp.grid.note or "no grid layer"),
        )
        grid_flag = Flag(
            key="grid_location_uncertain",
            label="Grid location uncertain",
            state="undetermined",
            evidence=[inp.grid.note or "no grid layer"],
        )
    if (
        inp.grid_planned is not None
        and inp.grid_planned.available
        and len(inp.grid_planned.payload)
    ):
        # the dated plans' distances by status and voltage, as Context read them on
        # request before (gisele.core.grid_planned)
        from gisele.core import grid_planned as cg

        ind.extend(cg.distances(inp.aoi, inp.grid_planned))
    else:
        for status in ("under construction", "planned", "under study"):
            add(
                f"grid.{status.replace(' ', '_')}.centroid_km",
                S31,
                f"Distance to the nearest MV or HV line {status}",
                Value.not_yet(WB_GRID_NOTE),
            )
    add(
        "grid.minigrid.existing_km",
        S31,
        "Distance to the nearest existing mini-grid",
        Value.not_yet(
            "needs a mini-grid layer: the DRE Atlas settlements carry the distance only where the "
            "country's release has mini-grid data (not Mozambique's), see the DRE cross-check"
        ),
    )
    add(
        "grid.minigrid.planned_km",
        S31,
        "Distance to the nearest planned mini-grid site",
        Value.not_yet(
            "needs the national plan site files "
            "(Mozambique's 71 concession sites, not yet digitised)"
        ),
    )
    add(
        "plan.designation",
        S31,
        "National electrification plan designation",
        _v(
            "no plan data",
            None,
            Tag.DEFAULT,
            (inp.country_source,),
            "'no plan data' until the plan site files are mirrored",
        ),
    )
    row = inp.country or {}
    for key, label, col in (
        ("regulation.framework", "Mini-grid regulation in force", "framework"),
        ("regulation.tariff_basis", "Tariff basis", "tariff_basis"),
        ("regulation.licence_exempt_kw", "Licence-exempt up to", "licensing_exempt_kw"),
        ("regulation.grid_arrival", "Grid-arrival rule", "grid_arrival_rule"),
        (
            "regulation.utility_tariff",
            row.get("utility_standard_label") or "Utility tariff, standard domestic",
            "utility_standard_usd_kwh",
        ),
        (
            "regulation.utility_lifeline",
            "Utility tariff, lifeline or social",
            "utility_lifeline_usd_kwh",
        ),
        ("regulation.minigrid_tariff", "Mini-grid tariff charged", "minigrid_tariff_usd_kwh"),
        ("regulation.connection_fee", "Mini-grid connection fee", "connection_fee_usd"),
        ("regulation.diesel", "Diesel price", "diesel_usd_l"),
        ("regulation.rbf", "Results-based financing", "rbf"),
    ):
        raw = row.get(col)
        unit = {
            "licensing_exempt_kw": "kW",
            "utility_standard_usd_kwh": "USD/kWh",
            "utility_lifeline_usd_kwh": "USD/kWh",
            "minigrid_tariff_usd_kwh": "USD/kWh",
            "connection_fee_usd": "USD",
            "diesel_usd_l": "USD/l",
        }.get(col)
        if raw in (None, ""):
            add(key, S31, label, Value.unavailable("unverified in the country table v0"))
        else:
            val: Any = float(raw) if unit else raw
            add(
                key,
                S31,
                label,
                _v(
                    val,
                    unit,
                    Tag.DEFAULT,
                    (inp.country_source,),
                    "; ".join(
                        x
                        for x in (
                            {
                                "minigrid_tariff_usd_kwh": row.get("minigrid_tariff_note"),
                                "utility_standard_usd_kwh": row.get("utility_standard_note"),
                            }.get(col),
                            f"country table v0, sources {row.get('sources', '')}",
                        )
                        if x
                    ),
                ),
            )
        if col in LOCAL_TARIFF and row.get("currency") and raw not in (None, ""):
            as_set = _as_set(row, col, (inp.country_source,))
            add(f"{key}_local", S31, f"{label}, as set in {row['currency']}", as_set)
    # the snapshot's rows (block1/24): the country's and its province's figures, each with its
    # own series, year, denominator and source, for Context's Country and region
    province = inp.card.province.value if inp.card.province is not None else None
    snapshot_rows = snap.rows(
        inp.snapshot or [], str(province) if province else None, inp.country_source
    )
    for s in snapshot_rows:
        add(s.key, snap.SECTION, s.label, s.value)

    # ------------------------------------------------------------------ 3.2 already served
    b = inp.buildings.payload
    bsrc = inp.buildings.sources
    light = b.column("hrea_lightscore").astype(float) if len(b) else np.empty(0)
    dre_fs = inp.dre.payload if inp.dre is not None and inp.dre.available else None
    dre_src = inp.dre.sources if inp.dre is not None else ()
    dre = srv.dre_evidence(dre_fs, inp.aoi, float(p["drop_distance_m"]))
    ev = srv.served_evidence(
        b,
        grid if inp.grid.available else FeatureSet.empty(),
        inp.aoi,
        drop_m=float(p["drop_distance_m"]),
        threshold=float(p["hrea_threshold"]),
        dre_inside=dre.inside,
        infrastructure=inp.infrastructure.payload if inp.infrastructure.available else None,
        mv_max_kv=float(p["mv_max_kv"]),
    )
    drop = int(p["drop_distance_m"])
    top_kv = float(p["mv_max_kv"])
    share: float | None = None
    served_ids: list[str] = []
    if inp.hrea_year is not None and ev.known.any():
        share = float(ev.lit[ev.known].mean())
        served_ids = sorted(str(i) for i in b.column("id")[ev.evident])
        add(
            "served.share_buildings",
            S32,
            f"Share of buildings lit (HREA {inp.hrea_year} lightscore >= {p['hrea_threshold']})",
            _v(
                round(share, 4),
                "share",
                Tag.PROXY,
                bsrc,
                f"{int(ev.lit.sum())} of {int(ev.known.sum())} buildings",
            ),
        )
        add(
            "served.hrea_mean",
            S32,
            "Mean HREA lightscore at the buildings",
            _v(round(float(light[ev.known].mean()), 4), None, Tag.PROXY, bsrc),
        )
        by_tier = ", ".join(
            f"{ev.counts[t]} by {srv.TIER_TEXT[t]}" for t in srv.TIERS if ev.counts.get(t)
        )
        add(
            "served.buildings",
            S32,
            f"Buildings with served evidence: lit, with a line or mini-grid within {drop} m",
            _v(
                int(ev.evident.sum()),
                "buildings",
                ev.tag,
                (*bsrc, *gsrc),
                (by_tier or "no lit building has line evidence within the drop distance")
                + ". A warning: the community is treated as unelectrified by default, and "
                "with that switch off only a mapped line and light exclude a building",
            ),
        )
        add(
            "served.excludable",
            S32,
            f"Buildings a mapped line within {drop} m and light mark served",
            _v(
                int(ev.served.sum()),
                "buildings",
                Tag.PROXY,
                (*bsrc, *gsrc),
                "excluded from the customers only when 'Treat the whole community as "
                "unelectrified' is off; a gridfinder line alone or a DRE Atlas "
                "record never excludes a building",
            ),
        )
    else:
        add(
            "served.share_buildings",
            S32,
            "Share of buildings lit (HREA)",
            Value.unavailable(
                "no HREA value at the buildings" if len(b) else "no buildings in the area"
            ),
        )
    add(
        "served.osm_line_near",
        S32,
        f"OSM-mapped distribution line (up to {top_kv:g} kV, or an untagged minor line or "
        f"cable) inside or within {drop} m of the site",
        _v(bool(ev.site[srv.TIER_OSM]), None, Tag.PROXY, gsrc, "evidence tier 1: mapped"),
    )
    add(
        "served.osm_other_line_near",
        S32,
        f"OSM-mapped line above {top_kv:g} kV or of unknown voltage inside or within {drop} m "
        "of the site",
        _v(
            ev.other_line_near,
            None,
            Tag.PROXY,
            gsrc,
            f"context, not evidence: a transmission line carries no service drop, and a power "
            f"line with no voltage tag is of unknown class; {ev.other_line_lit} lit buildings "
            f"within {drop} m of one",
        ),
    )
    add(
        "served.gridfinder_line_near",
        S32,
        f"Gridfinder predicted MV line inside or within {drop} m of the site",
        _v(
            bool(ev.site[srv.TIER_GRIDFINDER]),
            None,
            Tag.PROXY,
            gsrc,
            "evidence tier 2: modelled from night lights and roads",
        ),
    )
    add(
        "served.dre_minigrid",
        S32,
        f"DRE Atlas mini-grid within {drop} m of a settlement overlapping the site",
        _v(dre.inside, None, Tag.PROXY, dre_src, f"evidence tier 3: {dre.note}")
        if dre.inside is not None
        else Value.unavailable(f"evidence tier 3: {dre.note}"),
    )
    add(
        "served.viirs",
        S32,
        "Night-light radiance, last three composites",
        Value.not_yet("VIIRS annual composites are not mirrored (EOG registration)"),
    )

    evidence = []
    if share is not None:
        evidence.append(f"{share:.0%} of buildings lit in HREA {inp.hrea_year}")
    for tier in (srv.TIER_OSM, srv.TIER_GRIDFINDER):
        bare = srv.TIER_TEXT[tier].split(" ", 1)[1]  # without the article
        evidence.append(
            f"{srv.TIER_TEXT[tier]} runs inside or within {drop} m ({srv.TIER_KIND[tier]})"
            if ev.site[tier]
            else f"no {bare} within {drop} m"
        )
    if ev.other_line_near:
        evidence.append(
            f"{srv.OTHER_TEXT} ({top_kv:g} kV) runs inside or within {drop} m: context, not "
            "evidence of service"
        )
    evidence.append(
        f"DRE Atlas: {dre.note}"
        if dre.inside is not None
        else "DRE Atlas settlements not available: tier 3 not checked"
    )
    if share is not None:
        evidence.append(
            f"{int(ev.evident.sum())} buildings lit with a line within {drop} m, "
            f"{int(ev.served.sum())} of them by a mapped line"
        )
    electrified_tag: Tag | None = Tag.PROXY
    if share is None:
        electrified_state: Literal["yes", "likely", "no", "undetermined", "not_yet_computed"] = (
            "undetermined"
        )
        electrified_tag = None
    elif share <= p["served_share_threshold"]:
        electrified_state = "no"
    elif ev.site[srv.TIER_OSM]:
        electrified_state = "yes"
    elif ev.site[srv.TIER_GRIDFINDER] or ev.site[srv.TIER_DRE]:
        electrified_state = "likely"
    else:
        electrified_state = "no"

    # ------------------------------------------------------------------ 3.3 people and place
    pop_win = inp.worldpop.payload
    # the households block 2's rule counts on the precomputed buildings (homesteads by default),
    # which the population and the consumption rows below count too
    counted = hrule.precomputed(b, inp.assumptions)
    households = int(counted.households.sum())
    add(
        "people.buildings",
        S33,
        "Buildings (Overture footprints, centroid inside)",
        _v(len(b), "buildings", Tag.PROXY, bsrc),
    )
    add(
        "people.households_twin",
        S33,
        "Households (block 2's household rule)",
        _v(
            households,
            "households",
            Tag.PROXY if counted.rule == hrule.HOMESTEADS else Tag.DEFAULT,
            bsrc,
            f"{counted.label}, before the run's edits of buildings and the official lists "
            "(the Community page counts those in)",
        ),
    )
    worldpop_total: float | None = None
    if inp.worldpop.available and pop_win.data.size:
        vals, _ = _pixels_inside(pop_win, aoi_poly)
        valid = np.isfinite(vals) & (vals > 0)
        if pop_win.nodata is not None:
            valid &= vals != pop_win.nodata
        worldpop_total = float(vals[valid].astype(np.float64).sum())
        add(
            "people.population_worldpop",
            S33,
            "Population (WorldPop 2025, constrained 100 m)",
            _v(round(worldpop_total, 1), "people", Tag.PROXY, inp.worldpop.sources),
        )
    else:
        add(
            "people.population_worldpop",
            S33,
            "Population (WorldPop)",
            Value.unavailable(inp.worldpop.note or "no WorldPop"),
        )
    ghsl = inp.ghsl_pop
    ghsl_total: float | None = None
    if ghsl is not None and ghsl.available and ghsl.payload.data.size:
        gvals, _ = _pixels_inside(ghsl.payload, aoi_poly)
        gvalid = np.isfinite(gvals) & (gvals > 0)
        ghsl_total = float(gvals[gvalid].astype(np.float64).sum())
    unavailable = Artefact(payload=None, provenance=(), status=Status.UNAVAILABLE, note="not read")
    people.people_rows(
        add,
        S33,
        b,
        bsrc,
        worldpop_total,
        inp.worldpop.sources,
        ghsl if ghsl is not None else unavailable,
        ghsl_total,
        inp.household_size if inp.household_size is not None else unavailable,
        counted,
    )
    add(
        "people.age_structure",
        S33,
        "Age structure",
        Value.not_yet("WorldPop age-sex rasters are not mirrored"),
    )
    add("place.settlement_class", S33, "Settlement class (GHSL)", inp.card.settlement_class)
    wc = inp.worldcover.payload
    if inp.worldcover.available and wc.data.size:
        vals, _ = _pixels_inside(wc, aoi_poly)
        vals = vals[vals > 0]
        total = len(vals)
        for code, label in WORLDCOVER_CLASSES.items():
            n = int((vals == code).sum())
            if n == 0 and code in (70, 100):
                continue
            add(
                f"landcover.{label.replace(' ', '_')}",
                S33,
                f"Land cover share: {label}",
                _v(
                    round(n / total, 4) if total else 0.0,
                    "share",
                    Tag.PROXY,
                    inp.worldcover.sources,
                ),
            )
    else:
        add(
            "landcover",
            S33,
            "Land cover shares",
            Value.unavailable(inp.worldcover.note or "no WorldCover"),
        )
    wealth_panel = people.wealth_rows(
        add,
        S33,
        b,
        inp.wealth if inp.wealth is not None else unavailable,
        inp.consumption if inp.consumption is not None else unavailable,
        inp.household_size if inp.household_size is not None else unavailable,
        float(p["wealth_between_share"]),
        counted,
        country_size=_country_size(inp),
        fill_from_site=bool(p["fill_wealth_from_site"]),
        run_tables=bool(p["wealth_rank_run_tables"]),
    )
    for key, label, note in (
        ("place.slope", "Mean and maximum slope", "the Copernicus DEM is not read yet"),
        ("place.climate_zone", "Climate zone", "Koppen-Geiger is not mirrored"),
        (
            "place.mobile_coverage",
            "Mobile coverage by generation",
            "OpenCelliD is not mirrored",
        ),
        (
            "place.mobile_adoption",
            "Phone, mobile money and internet use",
            "needs the archetype library",
        ),
        ("place.shs_presence", "Existing solar home systems", "no country data source"),
        (
            "place.economic_mass",
            "Economic mass within 10, 25 and 50 km",
            "CCG economic activity is not mirrored",
        ),
    ):
        add(key, S33, label, Value.not_yet(note))
    add(
        "logistics.route",
        S33A,
        "Route from the port of entry, by mode and surface",
        Value.not_yet("AfTS-Db is not mirrored"),
    )

    # ------------------------------------------------------------------ 3.4 grid arrival
    add(
        "grid_arrival.class_5y",
        S34,
        "Grid-arrival class within 5 years",
        Value.not_yet("the rule table per country is not filled"),
    )
    add(
        "grid_arrival.class_10y",
        S34,
        "Grid-arrival class within 10 years",
        Value.not_yet("the rule table per country is not filled"),
    )
    if inp.grid_planned is not None:
        from gisele.core.block1 import arrival

        for key, section, label, value in arrival.rows(
            inp.aoi, inp.grid_planned, inp.grid, float(p["arrival_substation_km"])
        ):
            add(key, section, label, value)

    # ------------------------------------------------------------------ 3.5 protected areas
    prot = inp.protected.payload
    overlap_geojson = None
    prot_state: Literal["yes", "no", "undetermined", "not_yet_computed"] = "no"
    prot_evidence: list[str] = []
    inside: list[dict[str, Any]] = []
    # 25's words moved this run's screen (a touching edge or a sliver inside), so it prints 25
    protected_moved = False
    if inp.protected.available:
        if len(prot):
            sub = prot.column("subtype")
            cls = prot.column("class")
            is_prot = (sub == "protected") | np.isin(cls, list(PROTECTED_CLASSES))
            pg = prot.geometry[is_prot]
            names = prot.column("name")[is_prot]
            pids = prot.column("id")[is_prot]
            if len(pg):
                pm = project(pg, WGS84, crs)
                d = shapely.distance(poly_m, pm)
                near = d <= p["protected_buffer_m"]
                if near.any():
                    prot_state = "yes"
                    # each area the site polygon overlaps by some area, first, so the screen's
                    # lines and the inside flag read the same areas (25)
                    inside = protected_inside(
                        poly_m, pm[d == 0], pids[d == 0], names[d == 0], cls[is_prot][d == 0]
                    )
                    covering = {a["id"] for a in inside}
                    # a large area is stored in pieces with the same id: one line per area
                    closest: dict[str, tuple[float, Any]] = {}
                    for pid, name, dist in zip(pids[near], names[near], d[near], strict=True):
                        key = str(pid)
                        if key not in closest or dist < closest[key][0]:
                            closest[key] = (float(dist), name)
                    for pid, (dist, name) in sorted(closest.items(), key=lambda kv: kv[1][0]):
                        if dist > 0:
                            where = f"{dist:.0f} m from the site"
                        elif pid in covering:
                            where = "overlaps the site"
                        else:
                            # its edge meets the site's with no area in common (25)
                            where, protected_moved = "touches the site's edge", True
                        prot_evidence.append(f"{name or 'unnamed protected area'} {where}")
                    protected_moved = protected_moved or any(
                        sliver(float(a["share"])) for a in inside
                    )
                    inter = shapely.intersection(aoi_poly, shapely.union_all(pg[near]))
                    if not inter.is_empty:
                        overlap_geojson = shapely.geometry.mapping(inter)
                add(
                    "protected.nearest_km",
                    S35,
                    "Distance to the nearest protected area (Overture and OSM)",
                    _v(round(float(d.min()) / 1000, 3), "km", Tag.PROXY, inp.protected.sources),
                )
        if prot_state == "no":
            prot_evidence.append("no protected area of Overture or OSM within 1 km")
        add(
            "protected.within_1km",
            S35,
            "Inside or within 1 km of a protected area",
            _v(
                prot_state == "yes",
                None,
                Tag.PROXY,
                inp.protected.sources,
                "Overture and OSM boundaries; a WDPA upload replaces them",
            ),
        )
    else:
        prot_state = "undetermined"
        prot_evidence.append(inp.protected.note or "protected areas not available")
    add(
        "protected.kba",
        S35,
        "Key biodiversity areas",
        Value.not_yet("KBA needs a user upload (no redistribution)"),
    )

    # ------------------------------------------------------------------ 3.6 DRE cross-check
    for key, label, value in dre_crosscheck(dre_fs, dre, dre_src, len(b), households):
        add(key, S36, label, value)

    # ------------------------------------------------------------------ 3.7 as-of year
    add("as_of.year", S37, "As-of year", inp.card.as_of_year)
    add("as_of.run_year", S37, "Run year", _v(inp.card.run_year, None, Tag.DEFAULT, ()))
    add(
        "as_of.hrea_year",
        S37,
        "HREA year used (latest at or before the as-of year, 2013 to 2020 in v1.1)",
        _v(inp.hrea_year, None, Tag.PROXY, bsrc)
        if inp.hrea_year
        else Value.unavailable("HREA not read"),
    )

    flags = [
        Flag(
            key="already_electrified",
            label="Already electrified",
            state=electrified_state,
            evidence=evidence,
            tag=electrified_tag,
        ),
        Flag(
            key="grid_arriving",
            label="Grid arriving",
            state="not_yet_computed",
            evidence=["the grid-arrival rule table is not set yet"],
        ),
        grid_flag,
        Flag(
            key="protected_area",
            label="Protected area",
            state=prot_state,
            evidence=prot_evidence,
            tag=Tag.PROXY,
        ),
        inside_flag(inside, inp.protected.available, inp.protected.note),
    ]
    return ContextSheet(
        # a back-cast whose dates were read went through the dating, and a run counted
        # by block 2's rule before homesteads has the people rows: either prints 21;
        # every other run is 17's, byte for byte
        code_version=PROTECTED_VERSION
        if protected_moved
        else SNAPSHOT_VERSION
        if snapshot_rows
        else PRINTED_VERSION
        if (int(inp.as_of_year) < int(inp.card.run_year) and inp.line_dates is not None)
        or counted.rule == hrule.BUILDINGS
        else OUTPUT_CODE_VERSION,
        site_id=inp.card.site_id,
        aoi_hash=inp.aoi.hash,
        iso3=inp.aoi.iso3,
        as_of_year=inp.as_of_year,
        run_year=inp.card.run_year,
        hrea_year=inp.hrea_year,
        flags=flags,
        indicators=ind,
        vintages=[],
        served_building_ids=served_ids,
        protected_overlap=overlap_geojson,
        protected_inside=inside,
        # these two are reported only when on, so a run with them off keeps its bytes
        parameters={
            k: v.as_value()
            for k, v in params_in.items()
            if k not in ("fill_wealth_from_site", "wealth_rank_run_tables") or bool(v.value)
        },
        grid_targets=targets,
        wealth=wealth_panel,
    )


def dre_crosscheck(
    dre_fs: FeatureSet | None,
    dre: srv.DreEvidence,
    sources: tuple[str, ...],
    n_buildings: int,
    households: int,
) -> list[tuple[str, str, Value]]:
    """The DRE Atlas record beside the tool's own numbers."""
    if dre_fs is None:
        return [
            (
                "dre.crosscheck",
                "DRE Atlas cross-check",
                Value.unavailable("DRE Atlas settlements not available for the site"),
            )
        ]
    hit = dre.overlapping
    if len(hit) == 0:
        return [
            (
                "dre.crosscheck",
                "DRE Atlas cross-check",
                _v(
                    0,
                    "settlements",
                    Tag.PROXY,
                    sources,
                    "no DRE Atlas settlement overlaps the site",
                ),
            )
        ]

    def col(name: str) -> np.ndarray:
        return dre_fs.column(name)[hit] if name in dre_fs.columns else np.full(len(hit), None)

    ids = [str(v) for v in col("geohash")]
    names = sorted({str(v) for v in col("village_name") if v})

    def total(name: str) -> float | None:
        vals = np.array([v for v in col(name) if v is not None], dtype=float)
        return float(vals.sum()) if len(vals) else None

    def least(name: str) -> float | None:
        vals = np.array([v for v in col(name) if v is not None], dtype=float)
        vals = vals[np.isfinite(vals)]
        return float(vals.min()) if len(vals) else None

    out: list[tuple[str, str, Value]] = [
        (
            "dre.crosscheck",
            "DRE Atlas settlements overlapping the site",
            _v(
                len(hit), "settlements", Tag.PROXY, sources, "ids (geohash): " + ", ".join(ids[:12])
            ),
        ),
        (
            "dre.names",
            "DRE Atlas settlement names (reverse geocoded)",
            _v("; ".join(names[:8]) or None, None, Tag.PROXY, sources),
        ),
    ]
    b_dre = total("num_buildings")
    out.append(
        (
            "dre.buildings",
            "Buildings, DRE Atlas (15 m2 and more) against the twin",
            _v(
                int(b_dre) if b_dre is not None else None,
                "buildings",
                Tag.PROXY,
                sources,
                f"the twin counts {n_buildings} buildings (Overture) inside the site; the DRE "
                "count covers each whole settlement, inside the site or not",
            ),
        )
    )
    for key, name, label, unit in (
        ("dre.population", "population", "Population, DRE Atlas estimate", "people"),
        ("dre.connections", "num_connections", "Potential connections, DRE Atlas", "connections"),
        ("dre.demand_kwh_day", "demand", "Demand, DRE Atlas flat rate by building size", "kWh/day"),
    ):
        v = total(name)
        note = f"the twin holds {households} households" if key == "dre.connections" else None
        out.append(
            (key, label, _v(round(v, 2) if v is not None else None, unit, Tag.PROXY, sources, note))
        )
    lit = [bool(v) for v in col("has_nightlight") if v is not None]
    overlap = least("overlap_percentage")
    out.append(
        (
            "dre.nightlight",
            "VIIRS night light over the settlement, DRE Atlas",
            _v(
                any(lit) if lit else None,
                None,
                Tag.PROXY,
                sources,
                "Sep 2022 to 2023 composite in the Atlas"
                + (f"; overlap {overlap:.1f}%" if overlap is not None else ""),
            ),
        )
    )
    for key, name, label in (
        (
            "dre.existing_lines_km",
            "distance_to_existing_transmission_lines",
            "Distance to existing lines, DRE Atlas",
        ),
        (
            "dre.planned_lines_km",
            "distance_to_planned_transmission_lines",
            "Distance to planned lines, DRE Atlas",
        ),
    ):
        v = least(name)
        out.append(
            (key, label, _v(round(v, 3) if v is not None else None, "km", Tag.PROXY, sources))
        )
    return out


def grid_layer(grid: FeatureSet, aoi: AOI, radius_m: float) -> dict[str, Any]:
    """Grid features within `radius_m` of the site, as GeoJSON for the map."""
    if len(grid) == 0:
        return {"type": "FeatureCollection", "features": []}
    poly_m = project(aoi.shape(), WGS84, aoi.crs)
    proj = project(grid.geometry, WGS84, aoi.crs)
    near = shapely.distance(poly_m, proj) <= radius_m
    features = []
    zone = project(poly_m.buffer(radius_m), aoi.crs, WGS84)
    for i in np.flatnonzero(near):
        g = grid.geometry[i]
        if g.geom_type != "Point":
            g = shapely.intersection(g, zone)
        props = {
            k: _plain(grid.columns[k][i])
            for k in ("id", "feature", "source", "voltage_kv", "voltage_class", "status", "name")
            if k in grid.columns
        }
        features.append(
            {"type": "Feature", "geometry": shapely.geometry.mapping(g), "properties": props}
        )
    return {"type": "FeatureCollection", "features": features}


def _plain(v: Any) -> Any:
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and np.isnan(v):
        return None
    return v


def status_counts(sheet: ContextSheet) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in sheet.indicators:
        out[i.value.status] = out.get(i.value.status, 0) + 1
    return out


__all__ = [
    "ContextInputs",
    "ContextSheet",
    "Flag",
    "Indicator",
    "Status",
    "compute_context",
    "grid_layer",
]


def protected_inside(
    poly_m: BaseGeometry, areas_m: Any, ids: Any, names: Any, classes: Any
) -> list[dict[str, Any]]:
    """Each protected area the site polygon overlaps, by its id (a large area is stored in
    pieces with the same id), with its name, class and share of the site's area, largest
    first."""
    total = float(poly_m.area)
    if total <= 0 or not len(areas_m):
        return []
    out: dict[str, dict[str, Any]] = {}
    for pid in dict.fromkeys(str(x) for x in ids):
        pick = np.asarray([str(x) == pid for x in ids])
        share = float(shapely.intersection(poly_m, shapely.union_all(areas_m[pick])).area) / total
        if share <= 0:
            continue
        i = int(np.flatnonzero(pick)[0])
        out[pid] = {
            "id": pid,
            "name": str(names[i]) if names[i] else None,
            "class": str(classes[i]) if classes[i] else None,
            # an area with some of the site never stores a share of 0 (25)
            "share": max(round(min(share, 1.0), 4), 0.0001),
        }
    return sorted(out.values(), key=lambda a: (-a["share"], a["name"] or ""))


def inside_label(area: Mapping[str, Any]) -> str:
    """One protected area the site lies in: its name and class, and how much of the site."""
    name = area.get("name") or "an unnamed protected area"
    kind = str(area.get("class") or "").replace("_", " ")
    share = float(area.get("share") or 0.0)
    part = (
        "the whole site"
        if share >= 0.995
        else "under 1% of the site"
        if sliver(share)
        else f"{share:.0%} of the site"
    )
    return f"{name}{f' ({kind})' if kind else ''}: {part}"


def inside_flag(inside: list[dict[str, Any]], available: bool, note: str | None) -> Flag:
    """The site polygon inside a protected area: yes when any part of it is, with each area's name
    and its share of the site; within 1 km is the protected-area flag beside it."""
    if not available:
        state: Literal["yes", "no", "undetermined"] = "undetermined"
        evidence = [note or "protected areas not available"]
    elif inside:
        state, evidence = "yes", [inside_label(a) for a in inside]
    else:
        state, evidence = "no", ["no part of the site lies in a protected area of Overture or OSM"]
    return Flag(
        key="inside_protected_area",
        label="Inside a protected area",
        state=state,
        evidence=evidence,
        tag=Tag.PROXY,
    )
