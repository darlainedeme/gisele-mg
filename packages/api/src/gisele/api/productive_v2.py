"""Productive use v2, the preview behind the switch on the productive page. It runs outside the run:
it reads the run's stored block 2 twin and block 4 output, the site and the data layer, and writes
nothing into the run. With the switch off nothing here is called and a run is the run the tool would
without it make.

The site features the geography engine reads are computed here from the datasets, each
with its source and tag; the core engine (`gisele.core.block4.v2`) does the rest. The
result is cached by a key of the code version, the tables, the datasets' versions, the
site, the run's block 2 and block 4 hashes, the pins and the edits.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
import math
from collections import OrderedDict
from threading import Lock
from typing import Any

import h3
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from gisele.core.block4.v2 import CODE_VERSION, fishing
from gisele.core.block4.v2.engine import V2Inputs, run_v2
from gisele.core.block4.v2.placement import SiteGeometry
from gisele.core.block4.v2.scoring import Feature
from gisele.core.block4.v2.tables import Catalogue, Criteria, load_catalogue, load_criteria
from gisele.core.geometry import project
from gisele.core.pins import Pin
from gisele.core.types import AOI, Tag
from gisele.data import adapters, geoparquet, layout
from gisele.data.adapters import MEMO, DataContext, _key_of
from gisele.data.catalogue import Catalogue as CatalogueIndex

PAD_KM = 12.0  # the reads around the polygon: the 10 km buffer and a margin
TIMBER_KM = 100.0  # the read for places that buy sawn timber
# Overture categories that buy sawn timber; Overture has no sawmill or lumber category in Mozambique
# (90 furniture, 29 building-supply stores and 12 carpenters). "computer_hardware" is left out
TIMBER_BUYERS = ("hardware_store", "hardware_home", "building_supply", "furniture", "carpenter")
FOREST_LICENCE_KINDS = ("forest_licence", "forest_concession")
AMDA_TARIFF = 0.38  # AMDA 2024 p.51, commercial average, Eastern and Southern Africa
DAY_SHARE = 0.25  # ESMAP 2000, Mini-Grid Design Manual (Inversin), pp.189-197
DIESEL_PARITY = 0.32  # ESMAP 2022, Mini Grids for Half a Billion People, p.124 (Jumeme)


def tariff_lines(
    verdict: dict[str, float | None], offer: float, ratio: float
) -> tuple[float, str, dict[str, float]]:
    """The mill's central tariff and its sensitivity lines: the tariff the run charges productive
    users, the planner lens's verdict times block 9's productive_tariff_ratio; the investor lens's;
    AMDA's USD 0.38; a day tariff at a quarter of the central; diesel parity."""
    planner = verdict.get("planner")
    if planner is not None:
        central = planner * ratio
        why = (
            f"the planner lens's verdict tariff (USD {planner:.4f}) x block 9's "
            f"productive_tariff_ratio {ratio:g}"
        )
    else:
        central = offer * ratio
        why = "the run's offer tariff: the affordability loop has not given a verdict yet"
    lines: dict[str, float] = {}
    inv = verdict.get("investor")
    if inv is not None:
        lines["verdict tariff, investor lens"] = round(inv * ratio, 4)
    lines["AMDA 2024 commercial average, Eastern and Southern Africa (p.51)"] = AMDA_TARIFF
    lines["day tariff, 25% of the central (ESMAP 2000, Inversin, pp.189-197), default"] = round(
        DAY_SHARE * central, 4
    )
    lines["diesel parity for a mill (ESMAP 2022, p.124, Jumeme)"] = DIESEL_PARITY
    return round(central, 4), why, lines


V2_REQUIRED = ("block2", "block4")

_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()
_LOCK = Lock()

# The site's features by the site alone. `site_features` reads the polygon, its buildings, the pins
# and the datasets and tables below, never block 4's output, which carries the pass's tariff. Kept
# under `_CACHE`'s key, which holds block 4's output, they were computed again at every tariff the
# loop and the whole range's search tried, about 1.8 s of a 2.2 s pass. Kept by the site, a run
# computes them once.
_SITE_READS = (
    adapters.DRE_SETTLEMENTS,
    adapters.INFRASTRUCTURE,
    adapters.LAND_USE,
    adapters.PLACES,
    adapters.SEGMENTS,
    adapters.WATER,
    adapters.WORLDCOVER,
)
SiteFeatures = tuple[dict[str, Feature], SiteGeometry, list[str], list[str]]
_SITE: OrderedDict[str, SiteFeatures] = OrderedDict()
_SITE_LOCKS: dict[str, Lock] = {}


def _deg(km: float, lat: float = 0.0) -> float:
    return km / (111.32 * max(math.cos(math.radians(lat)), 0.2))


def v2_catalogue(ctx: DataContext | None) -> CatalogueIndex:
    """Productive use v2's own catalogue (`catalogue-productive-v2/`), never the shared one: a
    default run's key never sees these datasets."""
    if ctx is None or ctx.public is None:
        return CatalogueIndex()
    store = ctx.public
    cat: CatalogueIndex = MEMO.get(
        ("productive-v2-catalogue",),
        lambda: CatalogueIndex.load(store, prefix=layout.PRODUCTIVE_V2_CATALOGUE),
    )
    return cat


def _entry(ctx: DataContext, dataset: str, iso3: str | None) -> Any:
    return v2_catalogue(ctx).current(dataset, iso3)


def _table_text(ctx: DataContext | None, a: Any) -> tuple[str, str]:
    """A v2 table: the bucket copy of the code's own version, else the package copy (a
    newer table in the code never reads an older one from the bucket)."""
    entry = v2_catalogue(ctx).pinned(a.id, a.version) if ctx is not None else None
    if entry is not None and ctx is not None and ctx.public is not None:
        store = ctx.public
        try:
            body = MEMO.get(
                (a.id, a.version, "v2-bucket"),
                lambda: store.get_bytes(_key_of(store, entry.uri)).decode("utf-8"),
            )
            return str(body), f"{a.id}@{a.version}"
        except Exception:
            pass
    return a.package_text(), f"{a.id}@{a.version} (package copy)"


def _plain(text: str) -> str:
    import unicodedata

    return "".join(
        c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)
    ).lower()


def calendar_for(ctx: DataContext | None, aoi: AOI, province: str | None = None) -> dict[str, Any]:
    """The harvest window of the site's zone (FEWS NET's Mozambique seasonal calendar), by its
    province; GGCMI Phase 3's rainfed maize planting and maturity beside it as the cross-check, with
    why they are not used."""
    import csv

    text, prov = _table_text(ctx, adapters.PRODUCTIVE_V2_CALENDAR)
    name = province or aoi.admin.get("province") or ""
    province = _plain(str(name))
    out: dict[str, Any] = {"province": name or None, "table": prov}
    for r in csv.DictReader(io.StringIO(text)):
        if province and province in [_plain(p) for p in r["provinces"].split(";")]:
            a, b = int(r["start_month"]), int(r["end_month"])
            months = list(range(a, b + 1)) if a <= b else [*range(a, 13), *range(1, b + 1)]
            out["zone"] = r["zone"]
            out[f"{r['stage']}_months"] = months
            if r["stage"] == "main_harvest":
                out["harvest_months"] = months
                out["source"] = r["source"]
    return out


def tables(ctx: DataContext | None) -> tuple[Catalogue, Criteria, list[str]]:
    t = {
        a.filename: _table_text(ctx, a)
        for a in adapters.PRODUCTIVE_V2_TABLES
        if a is not adapters.PRODUCTIVE_V2_CALENDAR
    }
    cat = load_catalogue(
        t["productive_activities_v2.csv"][0],
        t["productive_catalogue_v2.csv"][0],
        t["productive_shapes_v2.csv"][0],
        version=adapters.PRODUCTIVE_V2_CATALOGUE.version,
    )
    crit = load_criteria(
        t["productive_criteria_v2.csv"][0],
        t["productive_weights_v2.csv"][0],
        t["productive_placement_v2.csv"][0],
        t["productive_archetypes_v2.csv"][0],
        version=adapters.PRODUCTIVE_V2_CRITERIA.version,
    )
    src = sorted({p for _, p in t.values()})
    return cat, crit, src


def _extract_table(
    ctx: DataContext, dataset: str, iso3: str | None, fname: str | None = None
) -> tuple[pa.Table | None, str | None]:
    """A small national table of a v2 dataset (read whole, memoised)."""
    if iso3 is None or ctx.public is None:
        return None, None
    entry = _entry(ctx, dataset, iso3)
    if entry is None:
        return None, None
    key = _key_of(ctx.public, entry.uri)
    if fname is not None:
        key = key.rsplit("/", 1)[0] + "/" + fname
    store = ctx.public

    def load() -> pa.Table:
        return pq.read_table(io.BytesIO(store.get_bytes(key)))

    return MEMO.get((dataset, entry.version, key), load), f"{dataset}@{entry.version}"


def _norms(ctx: DataContext, iso3: str | None) -> tuple[dict[str, Any], str | None]:
    if iso3 is None or ctx.public is None:
        return {}, None
    entry = _entry(ctx, "productive-cells", iso3)
    if entry is None:
        return {}, None
    key = _key_of(ctx.public, entry.uri).rsplit("/", 1)[0] + "/norms.json"
    store = ctx.public
    return MEMO.get(
        ("norms", entry.version), lambda: json.loads(store.get_bytes(key))
    ), f"productive-cells@{entry.version}"


def strength_norms(
    ctx: DataContext, iso3: str | None, criteria_version: str
) -> dict[str, dict[str, Any]]:
    """The national strengths of each archetype's triggering settlements
    (`productive-fishing-rank`), when they were computed on this criteria table's
    version; a ranking on other terms is left out rather than compared."""
    if iso3 is None or ctx.public is None:
        return {}
    entry = _entry(ctx, "productive-fishing-rank", iso3)
    if entry is None:
        return {}
    key = _key_of(ctx.public, entry.uri).rsplit("/", 1)[0] + "/norms.json"
    store = ctx.public
    try:
        norms: dict[str, dict[str, Any]] = MEMO.get(
            ("fishing-rank", entry.version), lambda: json.loads(store.get_bytes(key))
        )
    except Exception:
        return {}
    return {k: v for k, v in norms.items() if v.get("criteria_version") == criteria_version}


def _f(
    value: float | bool | None,
    unit: str | None,
    tag: Tag | None,
    sources: list[str] | tuple[str, ...],
    note: str | None = None,
    fallback: bool = False,
) -> Feature:
    if isinstance(value, float | np.floating):
        value = round(float(value), 6)
    return Feature(
        value=value,
        unit=unit,
        tag=tag,
        sources=tuple(s for s in sources if s),
        note=note,
        fallback=fallback,
    )


def _dist_km(geom_m: Any, targets_m: Any) -> float | None:
    if targets_m is None or shapely.is_empty(targets_m):
        return None
    return float(shapely.distance(geom_m, targets_m)) / 1000.0


def _circle_weight(
    clon: float, clat: float, radius_km: float, lon: np.ndarray, lat: np.ndarray, cell_deg: float
) -> np.ndarray:
    """The share of each gridded cell (a square of `cell_deg`) inside a disk: sampled on a
    5 x 5 grid inside the cell, so a 3 km catchment takes the right fraction of a 9 km cell."""
    offs = (np.arange(5) + 0.5) / 5 - 0.5
    ox, oy = np.meshgrid(offs * cell_deg, offs * cell_deg)
    kx = 111.32 * math.cos(math.radians(clat))
    px = (lon[:, None] + ox.ravel()[None, :] - clon) * kx
    py = (lat[:, None] + oy.ravel()[None, :] - clat) * 110.57
    out: np.ndarray = (np.hypot(px, py) <= radius_km).mean(axis=1)
    return out


def site_features(
    ctx: DataContext, aoi: AOI, twin: Any, b4: dict[str, Any], pins: tuple[Pin, ...], cat: Catalogue
) -> tuple[dict[str, Feature], SiteGeometry, list[str], list[str]]:
    crs = aoi.crs
    poly = aoi.shape()
    c = poly.centroid
    lat0 = float(c.y)
    poly_m = project(poly, "EPSG:4326", crs)
    iso3 = aoi.iso3
    feats: dict[str, Feature] = {}
    sources: list[str] = []
    fallbacks: list[str] = []
    pad = _deg(PAD_KM, lat0)

    # --- the twin: households, commercial buildings, density, wealth by footprint
    n = len(twin)
    klass = twin.column("class").astype(str) if n else np.array([], dtype=str)
    hh = twin.column("households").astype(float) if n else np.zeros(0)
    area = twin.column("area_m2").astype(float) if n else np.zeros(0)
    blon = twin.column("lon").astype(float) if n else np.zeros(0)
    blat = twin.column("lat").astype(float) if n else np.zeros(0)
    dmr = (
        twin.column("dist_main_road_m").astype(float)
        if n and "dist_main_road_m" in twin.columns
        else np.full(n, np.inf)
    )
    ids = twin.column("id").astype(str) if n else np.array([], dtype=str)
    bx = project(shapely.points(blon, blat), "EPSG:4326", crs)
    bxy = shapely.get_coordinates(bx) if n else np.zeros((0, 2))
    twin_src = ["block2 twin (run output)"]
    households = float(hh.sum())
    feats["households"] = _f(
        households, "households", Tag.PROXY, twin_src, "block 2's households in the polygon"
    )
    feats["commercial_buildings"] = _f(
        float((klass == "commercial").sum()), "buildings", Tag.PROXY, twin_src
    )
    area_km2 = float(poly_m.area) / 1e6
    norms, nsrc = _norms(ctx, iso3)
    q = norms.get("building_density.quantiles")
    dens = n / area_km2 if area_km2 > 0 else 0.0
    feats["building_density_pctile"] = _f(
        None if not q else float(np.searchsorted(np.asarray(q), dens) / 100.0),
        "percentile",
        Tag.PROXY,
        [*twin_src, nsrc or ""],
        f"{dens:.0f} buildings per km2 against the country's rural DRE settlements",
    )
    for k, v in norms.items():
        if k.endswith((".p50", ".p95")):
            base, pct = k.rsplit(".", 1)
            feats[f"norm.{base}.{pct}"] = _f(float(v), None, Tag.DEFAULT, [nsrc or ""])

    # --- DRE Atlas: wealth (RWI) and the crop list
    dre = adapters.DRE_SETTLEMENTS.fetch(ctx, aoi, _deg(1.0, lat0))
    rwi = None
    crops: list[str] = []
    if len(dre.payload):
        g = dre.payload.geometry
        inter = np.asarray(shapely.area(shapely.intersection(g, poly)))
        i = int(np.argmax(inter)) if inter.max() > 0 else int(np.argmin(shapely.distance(g, poly)))
        v = dre.payload.column("mean_rwi")[i]
        rwi = None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)
        crops = [
            x.strip()
            for x in str(dre.payload.column("crop_types")[i] or "").split(",")
            if x.strip()
        ]
        sources.append("dre-atlas-settlements")
    feats["rwi"] = _f(
        rwi,
        "index",
        Tag.PROXY,
        ["dre-atlas-settlements (Meta RWI)"],
        "the DRE settlement that overlaps the polygon most",
    )

    # --- WorldCover within 1, 3, 5, 10 km of the polygon
    bounds = (
        poly.bounds[0] - pad,
        poly.bounds[1] - pad,
        poly.bounds[2] + pad,
        poly.bounds[3] + pad,
    )
    wc = adapters.WORLDCOVER.fetch_bounds(ctx, bounds, iso3)
    win = wc.payload
    a, _, cx, _, e_, cy = win.transform
    h_, w_ = win.data.shape
    pix_ha = abs(a) * 111320 * math.cos(math.radians(lat0)) * abs(e_) * 110574 / 1e4
    # distance of every pixel to the polygon (km), by a distance transform of its mask
    from rasterio import features as rfeat
    from rasterio.transform import Affine
    from scipy.ndimage import distance_transform_edt

    inside = rfeat.geometry_mask(
        [shapely.geometry.mapping(poly)],
        out_shape=(h_, w_),
        transform=Affine(a, 0, cx, 0, e_, cy),
        invert=True,
    )
    dkm = (
        distance_transform_edt(
            ~inside, sampling=(abs(e_) * 110.574, abs(a) * 111.32 * math.cos(math.radians(lat0)))
        )
        if inside.any()
        else np.full((h_, w_), 1e9)
    )
    data = win.data
    valid = data > 0
    wcsrc = [f"esa-worldcover@{p.version}" for p in wc.provenance] or ["esa-worldcover"]
    for r_km in (1, 3, 5, 10):
        m = valid & (dkm <= r_km)
        tot = m.sum()
        feats[f"cropland_share_{r_km}km"] = _f(
            float((data[m] == 40).sum() / tot) if tot else None,
            "share",
            Tag.PROXY,
            wcsrc,
            f"WorldCover cropland within {r_km} km of the polygon",
        )
        if r_km in (3, 5, 10):
            feats[f"cropland_ha_{r_km}km"] = _f(
                float((data[m] == 40).sum() * pix_ha), "ha", Tag.PROXY, wcsrc
            )
        if r_km == 10:
            feats["tree_share_10km"] = _f(
                float((data[m] == 10).sum() / tot) if tot else None, "share", Tag.PROXY, wcsrc
            )
    wc_water_ha = {r: float(((data == 80) & (dkm <= r)).sum() * pix_ha) for r in (1, 2, 5)}

    # --- water: fishable (sea, big lakes and rivers) and perennial (any permanent water)
    water = adapters.WATER.fetch(ctx, aoi, pad)
    fish_geoms: list[Any] = []
    peren_geoms: list[Any] = []
    if len(water.payload):
        wg = water.payload.geometry
        sub = water.payload.column("subtype").astype(str)
        wcl = water.payload.column("class").astype(str)
        raw_int = (
            list(water.payload.column("is_intermittent"))
            if "is_intermittent" in water.payload.columns
            else [False] * len(wg)
        )
        inter_: np.ndarray = np.array(
            [bool(x) if x is not None else False for x in raw_int], dtype=bool
        )
        wg_m = project(wg, "EPSG:4326", crs)
        polyg = np.isin(shapely.get_type_id(wg_m), [3, 6])
        area_km2_w = np.where(polyg, shapely.area(wg_m) / 1e6, 0.0)
        sea = (sub == "ocean") | np.isin(wcl, fishing.SEA_CLASSES)
        fish_geoms = list(wg_m[fishing.fishable_mask(sub, wcl, area_km2_w, inter_, polyg)])
        peren = ~inter_ & (
            np.isin(sub, ["river", "canal", "lake", "reservoir", "pond", "water", "ocean"]) | sea
        )
        peren_geoms = list(wg_m[peren])
        sources += [f"{p.dataset_id}@{p.version}" for p in water.provenance]
    fishable = shapely.union_all(fish_geoms) if fish_geoms else None
    perennial = shapely.union_all(peren_geoms) if peren_geoms else None
    d_fish = _dist_km(poly_m, fishable)
    for r_km in (1, 2, 5):
        if wc_water_ha[r_km] >= fishing.WC_WATER_MIN_HA:
            d_fish = min(d_fish if d_fish is not None else 1e9, float(r_km))
    feats["fishable_water_km"] = _f(
        d_fish if d_fish is not None else 99.0,
        "km",
        Tag.PROXY,
        ["overture-water", *wcsrc],
        "from the polygon's edge to the sea, a lake or river of 1 km2 or more, or 100 ha of "
        "WorldCover permanent water"
        + (
            ""
            if d_fish is not None
            else f"; none within {PAD_KM:.0f} km (99 stands for 'not in reach')"
        ),
    )
    d_per = _dist_km(poly_m, perennial)
    feats["perennial_water_m"] = _f(
        None if d_per is None else d_per * 1000.0,
        "m",
        Tag.PROXY,
        ["overture-water"],
        "from the polygon's edge to a permanent river, canal, lake, reservoir or pond",
    )

    # --- cropland within 1 km of perennial water (irrigation), and within 300 m of the shore
    if perennial is not None and not shapely.is_empty(perennial):
        near = shapely.buffer(perennial, 1000.0).intersection(shapely.buffer(poly_m, 3000.0))
        near_ll = project(near, crs, "EPSG:4326")
        from rasterio import features as rfeat
        from rasterio.transform import Affine

        mask = rfeat.geometry_mask(
            [shapely.geometry.mapping(near_ll)],
            out_shape=data.shape,
            transform=Affine(a, 0, cx, 0, e_, cy),
            invert=True,
        )
        mv = mask & valid
        tot = mv.sum()
        feats["cropland_share_near_water"] = _f(
            float((data[mv] == 40).sum() / tot) if tot else 0.0,
            "share",
            Tag.PROXY,
            [*wcsrc, "overture-water"],
            "WorldCover cropland within 1 km of perennial water, inside 3 km of the polygon",
        )
        feats["cropland_ha_near_water"] = _f(
            float((data[mv] == 40).sum() * pix_ha), "ha", Tag.PROXY, [*wcsrc, "overture-water"]
        )
    else:
        feats["cropland_share_near_water"] = _f(
            0.0, "share", Tag.PROXY, ["overture-water"], "no perennial water within reach"
        )
        feats["cropland_ha_near_water"] = _f(0.0, "ha", Tag.PROXY, ["overture-water"])
    shore_share = 0.0
    if fishable is not None and n:
        shore_share = float((np.asarray(shapely.distance(bx, fishable)) <= fishing.SHORE_M).mean())
    feats["shore_building_share"] = _f(
        shore_share,
        "share",
        Tag.PROXY,
        [*twin_src, "overture-water"],
        "buildings within 300 m of fishable water",
    )

    # --- places, infrastructure, land use: landing tags, markets, towers, water points, mines
    places = adapters.PLACES.fetch(ctx, aoi, pad)
    infra = adapters.INFRASTRUCTURE.fetch(ctx, aoi, pad)
    land = adapters.LAND_USE.fetch(ctx, aoi, _deg(25.0, lat0))
    sources += [
        f"{p.dataset_id}@{p.version}" for art in (places, infra, land) for p in art.provenance
    ]

    def pts(fs: Any, mask: np.ndarray) -> Any:
        if not mask.any():
            return None
        return shapely.union_all(project(fs.geometry[mask], "EPSG:4326", crs))

    landing = []
    if len(infra.payload):
        icl = infra.payload.column("class").astype(str)
        landing_m = pts(
            infra.payload,
            np.isin(icl, fishing.LANDING_INFRA_CLASSES),
        )
        if landing_m is not None:
            landing.append(landing_m)
        tower = pts(
            infra.payload, np.isin(icl, ["communication_tower", "communication_line", "mast"])
        )
        wpts = pts(
            infra.payload,
            np.isin(
                icl,
                [
                    "drinking_water",
                    "water_well",
                    "water_tap",
                    "water_point",
                    "fountain",
                    "water_tower",
                ],
            ),
        )
    else:
        tower = wpts = None
    market_m = None
    if len(places.payload):
        text = np.char.lower(
            np.char.add(
                places.payload.column("basic_category").astype(str),
                places.payload.column("category").astype(str),
            )
        )
        fishy = fishing.fishy_place(text)
        lm = pts(places.payload, fishy)
        if lm is not None:
            landing.append(lm)
        marketish = np.array([("market" in t) and ("supermarket" not in t) for t in text])
        market_m = pts(places.payload, marketish)
    ports, psrc = _extract_table(ctx, "afts-ports", iso3)
    if ports is not None and ports.num_rows:
        pp = project(
            shapely.points(
                np.asarray(ports.column("lon").to_pylist()),
                np.asarray(ports.column("lat").to_pylist()),
            ),
            "EPSG:4326",
            crs,
        )
        port_u = shapely.union_all(pp)
        landing.append(port_u)
        sources.append(psrc or "")
        feats["port_km"] = _f(_dist_km(poly_m, port_u), "km", Tag.PROXY, [psrc or ""])
    landing_u = shapely.union_all(landing) if landing else None
    tag_near = landing_u is not None and float(shapely.distance(poly_m, landing_u)) <= (
        fishing.LANDING_TAG_M
    )
    feats["landing_tag"] = _f(
        bool(tag_near),
        None,
        Tag.PROXY,
        ["overture-infrastructure", "overture-places", psrc or ""],
        "a pier, quay, slipway, fish market or port within 1 km",
    )
    feats["landing_evidence"] = _f(
        bool(tag_near or shore_share >= 0.2),
        None,
        Tag.PROXY,
        ["overture-infrastructure", "overture-places", psrc or "", *twin_src],
        "a pier, quay, slipway, fish market or port within 1 km, or 20% of buildings within "
        "300 m of the shore",
    )
    feats["marketplace"] = _f(
        bool(market_m is not None and float(shapely.distance(poly_m, market_m)) <= 2000.0),
        None,
        Tag.PROXY,
        ["overture-places"],
        "a market place within 2 km (Overture places)",
    )
    d_tower = _dist_km(poly_m, tower)
    feats["coverage_score"] = _f(
        0.8 if d_tower is not None and d_tower <= 10.0 else None,
        "score",
        Tag.DEFAULT,
        ["overture-infrastructure"],
        "no coverage map is read: a mast within 10 km scores 3G (0.8), ASSUMPTION; "
        "otherwise unknown",
    )
    if wpts is not None and n:
        dw = np.asarray(shapely.distance(bx, wpts))
        order = np.argsort(dw)
        cw = np.cumsum(hh[order])
        med = (
            float(dw[order][np.searchsorted(cw, cw[-1] / 2)])
            if cw[-1] > 0
            else float(np.median(dw))
        )
        feats["water_point_distance_m"] = _f(
            med,
            "m",
            Tag.PROXY,
            ["overture-infrastructure", *twin_src],
            "household-weighted median distance to a mapped water point",
        )
        feats["share_without_improved_water"] = _f(
            float(hh[dw > 500.0].sum() / max(hh.sum(), 1.0)),
            "share",
            Tag.PROXY,
            ["overture-infrastructure"],
        )
    else:
        feats["water_point_distance_m"] = _f(
            None,
            "m",
            None,
            ["overture-infrastructure"],
            "no mapped water point within reach: unknown, never absent",
        )
        feats["share_without_improved_water"] = _f(None, "share", None, ["overture-infrastructure"])
    prot = None
    quarry = None
    if len(land.payload):
        lsub = land.payload.column("subtype").astype(str)
        lcl = land.payload.column("class").astype(str)
        prot = pts(land.payload, lsub == "protected")
        quarry = pts(land.payload, (lcl == "quarry") | (lsub == "resource_extraction"))
    pshare = 0.0
    if prot is not None:
        pshare = float(shapely.area(shapely.intersection(poly_m, prot)) / max(poly_m.area, 1.0))
    feats["protected_share"] = _f(pshare, "share", Tag.PROXY, ["overture-land-use"])
    feats["quarry_km"] = _f(
        _dist_km(poly_m, quarry),
        "km",
        Tag.PROXY,
        ["overture-land-use"],
        "a quarry or extraction site: a prompt, never a trigger",
    )
    # --- the sawmill's timber market and licence
    far = adapters.PLACES.fetch(ctx, aoi, _deg(TIMBER_KM, lat0))
    buyers = None
    if len(far.payload):
        ftext = np.char.lower(
            np.char.add(
                far.payload.column("basic_category").astype(str),
                far.payload.column("category").astype(str),
            )
        )
        buyers = pts(
            far.payload,
            np.array([any(w in t for w in TIMBER_BUYERS) for t in ftext], dtype=bool),
        )
    d_buy = _dist_km(poly_m, buyers)
    feats["timber_buyers_km"] = _f(
        d_buy if d_buy is not None else 99.0,
        "km",
        Tag.PROXY,
        [p_.dataset_id + "@" + p_.version for p_ in far.provenance],
        "the nearest hardware, building-supply or furniture store or carpenter"
        if d_buy is not None
        else f"none within {TIMBER_KM:.0f} km (99 stands for 'not in reach')",
    )
    lic = [p for p in pins if p.kind in FOREST_LICENCE_KINDS]
    feats["forest_licence"] = _f(
        True if lic else None,
        None,
        Tag.USER if lic else None,
        ["user pin"] if lic else [],
        f"confirmed by the user ({lic[0].source})"
        if lic
        else "no open map of licences or concessions is read: unknown until the user pins one",
    )
    mines = [p for p in pins if p.kind == "mine_anchor" and p.placed]
    if mines:
        mm = project(
            shapely.union_all(
                shapely.points(
                    [float(p.lon or 0.0) for p in mines], [float(p.lat or 0.0) for p in mines]
                )
            ),
            "EPSG:4326",
            crs,
        )
        feats["industrial_mine_km"] = _f(_dist_km(poly_m, mm), "km", Tag.USER, ["user pin"])
    else:
        feats["industrial_mine_km"] = _f(
            999.0,
            "km",
            Tag.DEFAULT,
            [],
            "no industrial mine confirmed by the user (999 stands for none)",
        )
    near10 = (prot is not None and float(shapely.distance(poly_m, prot)) <= 10000.0) or (
        d_fish is not None and d_fish <= 10.0
    )
    feats["attraction_score"] = _f(
        1.0 if near10 else (0.5 if feats["marketplace"].value else 0.0),
        "score",
        Tag.PROXY,
        ["overture-land-use", "overture-water", "overture-places"],
    )
    feats["groundwater_ok"] = _f(
        None, None, None, [], "no groundwater map is read yet (BGS, MacDonald et al. 2012)"
    )

    # --- slope within 1 km of the polygon (Copernicus DEM GLO-30)
    from gisele.data import resource as _resource

    b1 = (
        poly.bounds[0] - _deg(1.0, lat0),
        poly.bounds[1] - 0.01,
        poly.bounds[2] + _deg(1.0, lat0),
        poly.bounds[3] + 0.01,
    )
    dem = _resource.DEM.fetch_bounds(ctx, b1, iso3)
    slope = None
    if dem.provenance:
        z = dem.payload.data.astype(np.float64)
        da, _, dcx, _, de, dcy = dem.payload.transform
        gy, gx = np.gradient(
            z, abs(de) * 110574.0, abs(da) * 111320.0 * math.cos(math.radians(lat0))
        )
        sl = np.hypot(gx, gy) * 100.0
        from rasterio import features as _rf
        from rasterio.transform import Affine as _Af

        m1 = _rf.geometry_mask(
            [shapely.geometry.mapping(project(shapely.buffer(poly_m, 1000.0), crs, "EPSG:4326"))],
            out_shape=z.shape,
            transform=_Af(da, 0, dcx, 0, de, dcy),
            invert=True,
        )
        vals = sl[m1 & np.isfinite(sl)]
        slope = float(np.median(vals)) if vals.size else None
        sources += [f"{p.dataset_id}@{p.version}" for p in dem.provenance]
    feats["slope_pct"] = _f(
        slope, "%", Tag.PROXY, ["copernicus-dem-glo30"], "median slope within 1 km of the polygon"
    )

    # --- roads at the site
    segs = adapters.SEGMENTS.fetch(ctx, aoi, _deg(0.5, lat0))
    roads_m = None
    rc = ra = 0.0
    if len(segs.payload):
        sc = segs.payload.column("class").astype(str)
        sf = (
            segs.payload.column("surface").astype(str)
            if "surface" in segs.payload.columns
            else np.full(len(sc), "None")
        )
        sg = project(segs.payload.geometry, "EPSG:4326", crs)
        touch = np.asarray(shapely.distance(sg, poly_m)) <= 100.0
        through = {"motorway": 1.0, "trunk": 1.0, "primary": 1.0, "secondary": 0.7, "tertiary": 0.3}
        for k_, s_ in zip(sc[touch], sf[touch], strict=True):
            rc = max(rc, through.get(k_, 0.0))
            paved = s_ in ("paved", "asphalt", "concrete") or k_ in ("motorway", "trunk", "primary")
            ra = max(
                ra,
                1.0
                if paved
                else 0.7
                if k_ in ("secondary", "tertiary", "unclassified", "residential")
                else 0.3
                if k_ in ("track", "service", "living_street")
                else 0.0,
            )
        drive = ~np.isin(sc, ["path", "footway", "steps", "pedestrian", "bridleway", "cycleway"])
        if (touch & drive).any():
            roads_m = shapely.union_all(sg[touch & drive])
        sources += [f"{p.dataset_id}@{p.version}" for p in segs.provenance]
    feats["road_class_score"] = _f(
        rc,
        "score",
        Tag.PROXY,
        ["overture-segments"],
        "through traffic: primary or trunk 1.0, secondary 0.7, tertiary 0.3, other 0 (ASSUMPTION)",
    )
    feats["road_access_score"] = _f(
        ra,
        "score",
        Tag.PROXY,
        ["overture-segments"],
        "paved 1.0, unpaved all-weather 0.7, track 0.3 (ASSUMPTION)",
    )

    # --- travel time and economic mass from the precompute cells
    cells, csrc = _extract_table(ctx, "productive-cells", iso3)
    if cells is not None:
        ids_c = cells.column("h3").to_pylist()
        index = MEMO.get(("cells-index", csrc or ""), lambda: {h: i for i, h in enumerate(ids_c)})
        near = h3.grid_disk(h3.latlng_to_cell(lat0, float(c.x), 7), 1)
        near_rows = [index[h_] for h_ in near if h_ in index]
        centre = index.get(h3.latlng_to_cell(lat0, float(c.x), 7))
        for thr in ("10k", "20k", "50k", "100k"):
            v = [float(cells.column(f"tt_{thr}_h")[i].as_py()) for i in near_rows]
            v = [x for x in v if math.isfinite(x)]
            feats[f"tt_{thr}_h"] = _f(
                min(v) if v else None,
                "h",
                Tag.PROXY,
                [csrc or ""],
                f"road-network travel time to a town of {thr.replace('k', ',000')} or more "
                "(DRE Atlas towns), the best of the site's cell and its ring",
            )
        for col in cells.column_names:
            if col.startswith("mass_") and centre is not None:
                feats[col] = _f(
                    float(cells.column(col)[centre].as_py()),
                    "CCG units",
                    Tag.PROXY,
                    [csrc or "", "ccg-economic-activity"],
                )
        sources.append(csrc or "")
    else:
        for thr in ("10k", "20k", "50k", "100k"):
            feats[f"tt_{thr}_h"] = _f(
                None, "h", None, [], "no travel-time precompute for this country"
            )

    # --- cattle (GLW4)
    glw, gsrc = _extract_table(ctx, "glw4", iso3)
    if glw is not None:
        lon_g = np.asarray(glw.column("lon").to_pylist())
        lat_g = np.asarray(glw.column("lat").to_pylist())
        heads = np.asarray(glw.column("cattle_heads").to_pylist())
        w5 = _circle_weight(
            float(c.x), lat0, 5.0 + math.sqrt(area_km2 / math.pi), lon_g, lat_g, 1 / 12
        )
        sel = w5 > 0
        # heads in the disk over the disk's area
        disk_km2 = math.pi * (5.0 + math.sqrt(area_km2 / math.pi)) ** 2
        dens_c = float((heads[sel] * w5[sel]).sum() / disk_km2) if sel.any() else 0.0
        feats["cattle_per_km2_5km"] = _f(
            dens_c,
            "head/km2",
            Tag.PROXY,
            [gsrc or ""],
            "GLW4 2015 cattle within 5 km of the polygon, area-weighted",
        )
        sources.append(gsrc or "")
    else:
        feats["cattle_per_km2_5km"] = _f(
            None, "head/km2", None, [], "GLW4 not in the catalogue for this country"
        )

    # --- crops: MapSPAM 2020, or the tagged backup when it is not in the catalogue
    spam, ssrc = _extract_table(ctx, "mapspam-2020", iso3)
    r_eq = math.sqrt(area_km2 / math.pi)
    prod: dict[str, dict[int, float]] = {}
    if spam is not None:
        lon_s = np.asarray(spam.column("lon").to_pylist())
        lat_s = np.asarray(spam.column("lat").to_pylist())
        for r_km in (3, 5, 10):
            w = _circle_weight(float(c.x), lat0, r_km + r_eq, lon_s, lat_s, 1 / 12)
            for col in spam.column_names:
                if col.endswith("_t"):
                    prod.setdefault(col[:-2], {})[r_km] = float(
                        (np.asarray(spam.column(col).to_pylist()) * w).sum()
                    )
        prod.setdefault("millet", {})
        for r_km in (3, 5, 10):
            prod["millet"][r_km] = prod.get("pearl_millet", {}).get(r_km, 0.0) + prod.get(
                "small_millet", {}
            ).get(r_km, 0.0)
        crop_src, crop_tag, fb = [ssrc or ""], Tag.PROXY, False
        crop_note = (
            "MapSPAM 2020 production in the catchment (the polygon's equivalent radius "
            "plus r), area-weighted"
        )
        sources.append(ssrc or "")
    else:
        fb = True
        fallbacks.append(
            "crops: MapSPAM 2020 not in the catalogue, the backup crop model ran (WorldCover "
            "cropland x the DRE Atlas crop list in equal shares x the backup yields), "
            "tagged default"
        )
        listed = list(crops) or ["maize", "cassava"]
        share = 1.0 / len(listed)
        for r_km in (3, 5, 10):
            ha = float(feats[f"cropland_ha_{r_km}km"].value or 0.0)
            for crop in (
                "maize",
                "cassava",
                "groundnut",
                "cowpea",
                "sesame",
                "rice",
                "sorghum",
                "millet",
                "sunflower",
                "soybean",
            ):
                y = cat.f("_fallback", f"yield_t_ha_{crop}", "central", 0.0)
                prod.setdefault(crop, {})[r_km] = ha * share * y if crop in listed else 0.0
        crop_src, crop_tag = ["backup crop model", *wcsrc, "dre-atlas-settlements"], Tag.DEFAULT
        crop_note = (
            "BACKUP: WorldCover cropland x DRE crop list x backup yields (MapSPAM not reachable)"
        )
    dry = cat.f("_fallback", "cassava_dry_share", "central", 0.35)

    def p(crop: str, r: int) -> float:
        return prod.get(crop, {}).get(r, 0.0)

    crop_rows: list[tuple[str, float]] = []
    for r_km in (3, 10):
        crop_rows += [
            (
                f"staple_t_{r_km}km",
                p("maize", r_km)
                + p("sorghum", r_km)
                + p("millet", r_km)
                + p("cassava", r_km) * dry,
            ),
            (f"maize_t_{r_km}km", p("maize", r_km)),
            (
                f"cereal_t_{r_km}km",
                p("maize", r_km) + p("sorghum", r_km) + p("millet", r_km) + p("rice", r_km),
            ),
            (f"rice_t_{r_km}km", p("rice", r_km)),
            (f"cassava_t_{r_km}km", p("cassava", r_km)),
        ]
    crop_rows.append(
        ("oilseed_t_5km", p("groundnut", 5) + p("sesame", 5) + p("sunflower", 5) + p("soybean", 5))
    )
    for key, val in crop_rows:
        feats[key] = _f(val, "t/yr", crop_tag, crop_src, crop_note, fallback=fb)

    # --- GGCMI Phase 3: rainfed maize planting and maturity, printed as the cross-check of
    # FEWS NET's calendar; not used for seasonality (its maturity, day 194 in southern
    # Mozambique after a 234-day season from Dimou et al. 2018, lands three months after
    # the March to May harvest)
    cal, calsrc = _extract_table(ctx, "ggcmi-crop-calendar", iso3)
    if cal is not None:
        cl = cal.to_pandas()
        cm = cl[cl.crop == "maize"]
        if len(cm):
            j = int(((cm.lon - float(c.x)) ** 2 + (cm.lat - lat0) ** 2).idxmin())
            why = (
                "GGCMI Phase 3 rainfed maize (Jaegermeyr et al. 2021; source flag Dimou et al. "
                "2018), a cross-check only: its maturity misses the FEWS NET harvest window"
            )
            for k in ("planting_day", "maturity_day"):
                feats[f"ggcmi_maize_{k}"] = _f(
                    float(cl.loc[j, k]), "day of year", Tag.PROXY, [calsrc or ""], why
                )
        sources.append(calsrc or "")

    site = SiteGeometry(
        polygon=poly_m,
        ids=ids,
        x=bxy[:, 0] if n else np.zeros(0),
        y=bxy[:, 1] if n else np.zeros(0),
        households=hh,
        area_m2=area,
        commercial=klass == "commercial",
        dist_main_road_m=dmr,
        roads=roads_m,
        fishable_water=fishable,
        perennial_water=perennial,
        landing_tags=landing_u,
        nogo=prot,
    )
    return feats, site, sorted({s for s in sources if s}), fallbacks


def cache_key(
    aoi: AOI,
    twin_bytes: bytes,
    b4_bytes: bytes,
    pins: tuple[Pin, ...],
    overrides: dict[str, float],
    versions: list[str],
) -> str:
    body = {
        "code": CODE_VERSION,
        "aoi": aoi.hash,
        "block2": hashlib.sha256(twin_bytes).hexdigest(),
        "block4": hashlib.sha256(b4_bytes).hexdigest(),
        "pins": [p.model_dump(mode="json") for p in pins],
        "overrides": dict(sorted(overrides.items())),
        "versions": versions,
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def site_key(
    ctx: DataContext | None,
    aoi: AOI,
    twin_bytes: bytes,
    pins: tuple[Pin, ...],
    versions: list[str],
) -> str:
    """The site features' key: the polygon, its buildings, the pins, and the version of
    every dataset and table `site_features` reads (`versions` are productive use v2's own);
    not block 4's output, which it never reads."""
    read = sorted(
        f"{a.id}@{getattr(None if ctx is None else ctx.entry(a.id, aoi.iso3), 'version', None)}"
        for a in _SITE_READS
    )
    body = {
        "code": CODE_VERSION,
        "aoi": aoi.hash,
        "block2": hashlib.sha256(twin_bytes).hexdigest(),
        "pins": [p.model_dump(mode="json") for p in pins],
        "versions": [*versions, *read],
    }
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def site_features_once(
    ctx: DataContext,
    aoi: AOI,
    twin_bytes: bytes,
    b4: dict[str, Any],
    pins: tuple[Pin, ...],
    cat: Catalogue,
    versions: list[str],
) -> SiteFeatures:
    """`site_features` once a site: the first pass to ask computes them, a pass beside it
    waits for that, and every pass gets its own copy, so none sees another's changes."""
    key = site_key(ctx, aoi, twin_bytes, pins, versions)
    with _LOCK:
        hit = _SITE.get(key)
        if hit is not None:
            _SITE.move_to_end(key)
            return copy.deepcopy(hit)
        lock = _SITE_LOCKS.setdefault(key, Lock())
    with lock:
        with _LOCK:
            hit = _SITE.get(key)
        if hit is None:
            twin = geoparquet.from_arrow(pq.read_table(io.BytesIO(twin_bytes)))
            hit = site_features(ctx, aoi, twin, b4, pins, cat)
            with _LOCK:
                _SITE[key] = hit
                while len(_SITE) > 8:
                    _SITE.popitem(last=False)
                _SITE_LOCKS.pop(key, None)
    return copy.deepcopy(hit)


def _tables_and_versions(
    ctx: DataContext, aoi: AOI
) -> tuple[Catalogue, Criteria, list[str], list[str]]:
    """The v2 tables, their sources, and the versions a site's features are keyed on: the
    tables' sources and the v2 catalogue's current entries for the site's country."""
    cat, crit, tsrc = tables(ctx)
    versions = [
        *tsrc,
        *sorted(
            f"{e.dataset_id}@{e.version}"
            for e in v2_catalogue(ctx).entries
            if e.iso3 in (None, aoi.iso3) and not e.superseded_by
        ),
    ]
    return cat, crit, tsrc, versions


def preview_b4(b4_bytes: bytes) -> bytes:
    """Block 4's stored output as the preview reads it: only the loads found at the site. Stored
    runs also size modelled candidates; they are not evidence of existing businesses and must not
    fill their own markets in the preview."""
    from gisele.api.productive_wiring import FOUND

    b4 = json.loads(b4_bytes)
    b4["loads"] = [u for u in b4.get("loads") or [] if u.get("status") in FOUND]
    return json.dumps(b4).encode()


def site_features_of(
    ctx: DataContext, aoi: AOI, twin_bytes: bytes, b4_bytes: bytes, pins: tuple[Pin, ...] = ()
) -> SiteFeatures:
    """A stored run's site features exactly as `compute` reads them, through the same once-a-site
    cache: the site context lines read them here and never compute them again."""
    cat, _, _, versions = _tables_and_versions(ctx, aoi)
    return site_features_once(ctx, aoi, twin_bytes, json.loads(b4_bytes), pins, cat, versions)


def compute(
    ctx: DataContext,
    aoi: AOI,
    site_id: str,
    twin_bytes: bytes,
    b4_bytes: bytes,
    pins: tuple[Pin, ...] = (),
    overrides: dict[str, float] | None = None,
    seed: int = 20260924,
    verdict_tariffs: dict[str, float | None] | None = None,
    productive_tariff_ratio: float = 1.0,
    province: str | None = None,
    household_size: Any = None,
    package: bool = False,
    bp3: bool = False,
) -> dict[str, Any]:
    """Productive use v2 on a run's stored block 2 and block 4 outputs. `household_size` is the
    persons per household block 2 recorded (`gisele.core.household_size`), which takes the
    catalogue's 4.4; None keeps the catalogue's (no census or survey for the country). `package` is
    block 4's `productive_fixes_bp2`: the catalogue's carpentry and hair salon as the package reads
    them and every load's day within its rated power; off, as before."""
    from gisele.core.block4 import bricks

    ov = dict(overrides or {})
    cat, crit, tsrc, versions = _tables_and_versions(ctx, aoi)
    site_versions = list(versions)  # the site features read none of what follows
    if package:
        cat = bricks.catalogue(cat)
    if bp3:
        # E4I's operating days and the assumed weights
        from gisele.core.block4 import business_sources

        cat = business_sources.catalogue(cat)
    vt = dict(verdict_tariffs or {})
    size = None if household_size is None else household_size.model_dump(mode="json")
    versions.append(
        json.dumps(
            {
                "verdict": vt,
                "ratio": productive_tariff_ratio,
                "province": province,
                "household_size": size,
                # only on, so a key without the package is the one before it
                **({"package": bricks.CODE_VERSION} if package else {}),
                **({"sources": "productive-sources-bp3/1"} if bp3 else {}),
            },
            sort_keys=True,
        )
    )
    key = cache_key(aoi, twin_bytes, b4_bytes, pins, ov, versions)
    b4: dict[str, Any] = json.loads(b4_bytes)
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit
    feats, site, sources, fallbacks = site_features_once(
        ctx, aoi, twin_bytes, b4, pins, cat, site_versions
    )
    offer = float((b4.get("tariff_usd_kwh", {}) or {}).get("value") or 0.0)
    central, why, lines = tariff_lines(vt, offer, productive_tariff_ratio)
    result = run_v2(
        V2Inputs(
            site_id=site_id,
            aoi_hash=aoi.hash,
            features=feats,
            site=site,
            crs=aoi.crs,
            catalogue=cat,
            criteria=crit,
            tariff_usd_kwh=central,
            tariff_source=why,
            reference_tariffs=lines,
            calendar=calendar_for(ctx, aoi, province),
            existing=list(b4.get("loads") or []),
            pins=pins,
            overrides=ov,
            seed=seed,
            sources=[*tsrc, *sources],
            fallbacks=fallbacks,
            strength_norms=strength_norms(ctx, aoi.iso3, crit.version),
            household_size=household_size,
            cap_at_rated=package,
        )
    )
    out: dict[str, Any] = json.loads(result.model_dump_json())
    out["cache_key"] = key
    with _LOCK:
        _CACHE[key] = out
        while len(_CACHE) > 32:
            _CACHE.popitem(last=False)
    return out
