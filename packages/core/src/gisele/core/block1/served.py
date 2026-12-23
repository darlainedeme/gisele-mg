"""Already served: the buildings a grid or a mini-grid reaches.

The question is whether a line lies inside the area or within the drop distance of it, and which
lines count. Three tiers of evidence:

1. an OSM-mapped distribution line inside the site or within the drop distance: the flag reads
   "yes". A distribution line is one whose voltage tag is at most block 1's MV ceiling
   (`mv_max_kv`), or an untagged minor line or cable, which the grid layer takes as MV. A line above
   the ceiling is transmission, which carries no service drop, and a power line with no voltage tag
   is of unknown class: both are reported as context (`ServedEvidence.other_line_near`) and are
   evidence of no tier;
2. a gridfinder predicted MV line (modelled from night lights and roads):
   "likely";
3. a DRE Atlas mini-grid record inside the AOI: "likely". Not computed: the
   Atlas's mini-grid list isn't read yet.

All three come from public datasets, so all are tagged proxy: the tag keeps the design's meaning
(measured is what the user enters or uploads), and the flag's state carries the strength of the
evidence. A line the user marks on the Community page would be a measured tier when that edit
arrives.

A building has served evidence when its HREA lightscore is at or above the threshold
and evidence of some tier lies within the drop distance of its footprint (a mini-grid
record counts for the whole AOI). Each such building keeps the strongest tier that
reaches it; the count carries the weakest tier among them. That is the context page's
warning, and it stays as it was.

With that switch off, a building is served only when it is lit and an OSM-mapped line lies within
the drop distance (`served`). A gridfinder line alone, a model, never serves a building, and a DRE
Atlas mini-grid record flags the site without excluding any building. Blocks 1, 2 and 3 all call
`served_evidence`, so the flag, the twin and the demand agree building by building.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np
import shapely

from gisele.core.geometry import WGS84, project
from gisele.core.params import param
from gisele.core.types import AOI, FeatureSet, Tag

TIER_OSM = "osm_line"
TIER_GRIDFINDER = "gridfinder_line"
TIER_DRE = "dre_minigrid"
TIERS = (TIER_OSM, TIER_GRIDFINDER, TIER_DRE)  # strongest first
TIER_TAG = {TIER_OSM: Tag.PROXY, TIER_GRIDFINDER: Tag.PROXY, TIER_DRE: Tag.PROXY}
TIER_KIND = {TIER_OSM: "mapped", TIER_GRIDFINDER: "modelled", TIER_DRE: "registered"}
TIER_TEXT = {
    TIER_OSM: "an OSM-mapped distribution line",
    TIER_GRIDFINDER: "a gridfinder predicted MV line",
    TIER_DRE: "a DRE Atlas mini-grid record",
}

# No HREA page found states 0.5, so the value is a design choice, and the HREA reference is the
# citation of the dataset the lightscore comes from, not of the value
HREA_THRESHOLD_BASIS = (
    "a design choice, not a sourced value: the midpoint of HREA's lightscore, which runs "
    "from 0 to 1; no page found that states it. The lightscore is HREA's (Min "
    "et al., High Resolution Electricity Access, University of Michigan, "
    "https://hrea.isr.umich.edu/data.html); a country value may replace it"
)

# OSM lines within the drop distance that are evidence of no tier: above the MV ceiling, or a power
# line with no voltage tag. Context only.
OTHER_OSM = "osm_other_line"
OTHER_TEXT = "an OSM-mapped line above the MV ceiling or of unknown voltage"

PARAMS = {
    "hrea_threshold": param(0.5, None, HREA_THRESHOLD_BASIS),
    "drop_distance_m": param(
        100.0,
        "m",
        "a design choice, not a sourced value: the reach of a line to a building, the same "
        "100 m as block 7's maximum service drop",
    ),
    "mv_max_kv": param(
        33.0,
        "kV",
        "a grid connection point is a mapped MV line up to the ceiling or an existing mapped "
        "substation; HV and transmission lines above do not count on their own. 66 kV is "
        "sub-transmission, not distribution, so the ceiling is 33 kV",
    ),
}
_PREFILTER_DEG = 0.02  # lines are first cut to the site's box padded by this


@dataclass
class ServedEvidence:
    """Per building: lit, served, the tier that serves it. Per site: each tier's finding."""

    lit: np.ndarray  # bool
    known: np.ndarray  # bool, an HREA value exists
    # lit with a mapped line within the drop distance: what a run excludes as served when the
    # community is not treated as unelectrified
    served: np.ndarray  # bool
    tier: np.ndarray  # object: the strongest tier of evidence that reaches a lit building
    site: dict[str, bool | None]  # a tier inside or within the drop distance of the AOI
    counts: dict[str, int]  # lit buildings by their strongest tier of evidence
    evident: np.ndarray = field(default_factory=lambda: np.empty(0, dtype=bool))  # any tier
    # context, not evidence: an OSM line above the MV ceiling or of unknown voltage inside or within
    # the drop distance of the AOI, and the lit buildings it reaches
    other_line_near: bool = False
    other_line_lit: int = 0

    @property
    def tag(self) -> Tag:
        """The weakest tier among the served buildings (proxy when none is served)."""
        used = [t for t in TIERS if self.counts.get(t)]
        if not used:
            return Tag.PROXY
        return Tag.PROXY if any(TIER_TAG[t] != Tag.MEASURED for t in used) else Tag.MEASURED

    @property
    def site_tier(self) -> str | None:
        """The strongest tier found at the site, or None."""
        return next((t for t in TIERS if self.site.get(t)), None)


POWER_LINE_CLASSES = ("power_line", "minor_line", "cable")
# the classes the grid layer takes as MV when they carry no voltage tag
# (`gisele.data.mirror.grid.voltage_class`)
UNTAGGED_MV_CLASSES = ("minor_line", "cable")
_NUM = re.compile(r"\d+(?:\.\d+)?")


def tag_kv(text: object) -> float | None:
    """Highest voltage in an OSM voltage tag, in kV ("33000;11000" gives 33): volts unless
    the tag says kV. The same reading as the grid layer's (`gisele.data.mirror.grid.
    parse_voltage_kv`), which core does not import."""
    if text is None or (isinstance(text, float) and np.isnan(text)):
        return None
    s = str(text).lower()
    values = [float(v) for v in _NUM.findall(s)]
    if not values:
        return None
    v = max(values)
    return v if "kv" in s else v / 1000.0


def _floats(raw: np.ndarray | None, n: int) -> np.ndarray:
    if raw is None:
        return np.full(n, np.nan)
    return np.asarray([np.nan if v is None else float(v) for v in raw], dtype=np.float64)


def mv_or_lv(grid: FeatureSet, mv_max_kv: float | None = None) -> np.ndarray:
    """Per row of the grid layer, a line at most the MV ceiling: by its voltage tag, or,
    untagged, by the layer's class (an untagged minor line or cable is MV, an untagged power
    line unknown). Block 1's grid connection point uses the same rule (`mapped_mask`)."""
    top = float(PARAMS["mv_max_kv"].value) if mv_max_kv is None else mv_max_kv
    n = len(grid)
    kv = _floats(grid.columns.get("voltage_kv"), n)
    vclass = grid.columns.get("voltage_class")
    if vclass is None:
        lc = grid.columns.get("line_class", np.full(n, None, dtype=object))
        vclass = np.where(np.isin(lc.astype(str), UNTAGGED_MV_CLASSES), "MV", "unknown")
    out: np.ndarray = np.where(np.isnan(kv), np.isin(vclass.astype(str), ("MV", "LV")), kv <= top)
    return out.astype(bool)


def line_sets(
    grid: FeatureSet,
    infrastructure: FeatureSet | None = None,
    mv_max_kv: float | None = None,
) -> dict[str, np.ndarray]:
    """OSM-mapped distribution lines, gridfinder lines and the other OSM lines (points left
    out).

    OSM lines come from the national grid layer and, where a site read is at hand, from Overture's
    infrastructure theme too: the same OSM lines where the grid-lines extract exists, and the only
    ones where it does not (live path). A line counts as distribution at or below `mv_max_kv`
    (`mv_or_lv`); the rest of the OSM lines (`OTHER_OSM`) are context only.
    """
    top = float(PARAMS["mv_max_kv"].value) if mv_max_kv is None else mv_max_kv
    empty = np.empty(0, dtype=object)
    out = {TIER_OSM: empty, TIER_GRIDFINDER: empty, OTHER_OSM: empty}
    if len(grid):
        is_line = np.isin(shapely.get_type_id(grid.geometry), (1, 5))  # (Multi)LineString
        source = grid.column("source").astype(str)
        osm = is_line & (source == "osm")
        dist = mv_or_lv(grid, top)
        out[TIER_OSM] = grid.geometry[osm & dist]
        out[OTHER_OSM] = grid.geometry[osm & ~dist]
        out[TIER_GRIDFINDER] = grid.geometry[is_line & (source == "gridfinder")]
    if infrastructure is not None and len(infrastructure):
        cls = infrastructure.column("class")
        is_power = (infrastructure.column("subtype") == "power") & np.isin(cls, POWER_LINE_CLASSES)
        is_power &= np.isin(shapely.get_type_id(infrastructure.geometry), (1, 5))
        raw = infrastructure.columns.get("tag_voltage")
        tags = [tag_kv(v) for v in raw] if raw is not None else [None] * len(infrastructure)
        kv = _floats(np.array(tags, dtype=object), len(infrastructure))
        dist = np.where(np.isnan(kv), np.isin(cls, UNTAGGED_MV_CLASSES), kv <= top)
        geoms = infrastructure.geometry
        out[TIER_OSM] = np.concatenate([out[TIER_OSM], geoms[is_power & dist]])
        out[OTHER_OSM] = np.concatenate([out[OTHER_OSM], geoms[is_power & ~dist]])
    return out


def served_evidence(
    buildings: FeatureSet,
    grid: FeatureSet,
    aoi: AOI,
    drop_m: float | None = None,
    threshold: float | None = None,
    dre_inside: bool | None = None,
    infrastructure: FeatureSet | None = None,
    mv_max_kv: float | None = None,
) -> ServedEvidence:
    """Lit and served buildings with the tier of evidence for each.

    `dre_inside` is None until the DRE Atlas mirror exists (tier 3 not computed).
    `mv_max_kv` is the MV ceiling of an OSM distribution line (block 1's, by default).
    """
    drop = float(PARAMS["drop_distance_m"].value) if drop_m is None else drop_m
    thr = float(PARAMS["hrea_threshold"].value) if threshold is None else threshold
    n = len(buildings)
    light = buildings.column("hrea_lightscore").astype(float) if n else np.empty(0)
    known = ~np.isnan(light)
    lit = np.where(known, light >= thr, False)
    poly_m = project(aoi.shape(), WGS84, aoi.crs)
    box = shapely.box(*aoi.bounds(_PREFILTER_DEG))
    feet_m = project(buildings.geometry, WGS84, aoi.crs) if n else np.empty(0, dtype=object)
    site: dict[str, bool | None] = {}
    near: dict[str, np.ndarray] = {}
    for tier, lines in line_sets(grid, infrastructure, mv_max_kv).items():
        lines = lines[shapely.intersects(lines, box)] if len(lines) else lines
        near[tier] = np.zeros(n, dtype=bool)
        if len(lines) == 0:
            site[tier] = False
            continue
        lines_m = project(lines, WGS84, aoi.crs)
        site[tier] = bool((shapely.distance(poly_m, lines_m) <= drop).any())
        if n:
            hit, _ = shapely.STRtree(lines_m).query(feet_m, predicate="dwithin", distance=drop)
            near[tier][np.unique(hit)] = True
    site[TIER_DRE] = dre_inside
    near[TIER_DRE] = np.full(n, bool(dre_inside))
    tier_of = np.full(n, None, dtype=object)
    open_ = np.ones(n, dtype=bool)  # no tier assigned yet
    for tier in TIERS:
        pick = lit & near[tier] & open_
        tier_of[pick] = tier
        open_ &= ~pick
    evident = ~open_
    # served needs light and a mapped line: a gridfinder line alone is a model and a DRE record
    # flags the site, neither excludes a building
    served = lit & near[TIER_OSM]
    counts = {t: int(np.sum(tier_of == t)) for t in TIERS}
    other = bool(site.pop(OTHER_OSM))
    return ServedEvidence(
        lit=lit,
        known=known,
        served=served,
        tier=tier_of,
        site=site,
        counts=counts,
        evident=evident,
        other_line_near=other,
        other_line_lit=int(np.sum(lit & near[OTHER_OSM])),
    )


@dataclass
class DreEvidence:
    """Tier 3 from the DRE Atlas settlements (VIDA's release) around the site."""

    inside: bool | None  # a mini-grid within the drop distance; None: records unavailable
    note: str
    overlapping: np.ndarray  # row indices of the settlements that overlap the site
    minigrid_km: float | None  # the nearest mini-grid distance among them, where recorded


def dre_evidence(dre: FeatureSet | None, aoi: AOI, drop_m: float | None = None) -> DreEvidence:
    """The DRE Atlas settlement tables carry `distance_to_minigrid` (km) where the
    country has public mini-grid data; a settlement overlapping the site with a
    mini-grid within the drop distance counts. A release without the field (the
    Mozambique release of 2025-06-10) finds nothing and says so.
    """
    drop = float(PARAMS["drop_distance_m"].value) if drop_m is None else drop_m
    if dre is None:
        return DreEvidence(None, "DRE Atlas settlements not available", np.empty(0, int), None)
    hit = (
        np.flatnonzero(shapely.intersects(dre.geometry, aoi.shape()))
        if len(dre)
        else np.empty(0, int)
    )
    if "distance_to_minigrid" not in dre.columns:
        return DreEvidence(
            False,
            "the country's DRE Atlas release has no mini-grid distance field, so it can show "
            "no mini-grid",
            hit,
            None,
        )
    if len(hit) == 0:
        return DreEvidence(False, "no DRE Atlas settlement overlaps the site", hit, None)
    d = dre.column("distance_to_minigrid").astype(float)[hit]
    known = d[np.isfinite(d)]
    nearest = float(known.min()) if len(known) else None
    inside = bool(nearest is not None and nearest * 1000.0 <= drop)
    note = (
        f"a mini-grid {nearest * 1000:.0f} m from an overlapping DRE Atlas settlement"
        if inside and nearest is not None
        else "no mini-grid within the drop distance of the overlapping DRE Atlas settlements"
    )
    return DreEvidence(inside, note, hit, nearest)


def tag_of_tiers(tiers: np.ndarray) -> Tag:
    """The weakest tier among these served buildings' tiers (proxy when none)."""
    used = {str(t) for t in tiers if t is not None and str(t) in TIER_TAG}
    if not used:
        return Tag.PROXY
    return Tag.PROXY if any(TIER_TAG[t] != Tag.MEASURED for t in used) else Tag.MEASURED


__all__ = [
    "OTHER_OSM",
    "OTHER_TEXT",
    "PARAMS",
    "POWER_LINE_CLASSES",
    "TIERS",
    "TIER_DRE",
    "TIER_GRIDFINDER",
    "TIER_KIND",
    "TIER_OSM",
    "TIER_TAG",
    "TIER_TEXT",
    "DreEvidence",
    "ServedEvidence",
    "dre_evidence",
    "line_sets",
    "mv_or_lv",
    "served_evidence",
    "tag_kv",
    "tag_of_tiers",
]
