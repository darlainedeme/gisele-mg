"""Where businesses could go: a score per 100 m cell inside the outline for each activity productive
use v2 scores.

Productive use v2 scores an activity once for the whole site: every criterion reads a site
feature (households in the polygon, travel time to a town, road access at the polygon, the
polygon's distance to water). No score exists per building or per cell. So the cell score is
built from the same rules, read at the cell wherever what they read varies inside a site, and
adds no criterion:

- **The criteria, read at the cell.** Four features of the criteria table vary inside a site:
  road access and through traffic (the site scores the class and surface of each road
  segment within 100 m of the polygon and keeps the best; a cell keeps the best of the
  segments within 100 m of the cell, by the same classes, and a cell with no segment that
  close reads 0), and the distances to fishable and to perennial water (the site measures
  from the polygon's nearest edge; a cell measures from its centre to the same water when
  that water set the site's value, and keeps the site's value when another source set it,
  so the distance stays on one source). Every other feature (households in the polygon,
  travel time, wealth, protected share) keeps its site value: it describes the market or
  the place, not a spot in it. The activity is scored with v2's own `score_activity` on
  those features, gates and weights included, on the exact distances: `S(cell)`. Where
  none of an activity's criteria varies inside the site, `S` is the site's score at every
  cell.
- **The placement rule, read at the cell.** v2 already places each activity by a rule from
  the criteria table. Each rule reads something that varies inside the site, and the cell
  reads it there, scaled from 0 at the site's worst cell to 1 at its best, `L(cell)`:
  roadside, the distance to a road; market cluster, the commercial buildings within 150 m
  (the market centre); landing site, the distance to a landing tag within 1 km of the
  outline, else to fishable water; field edge, the distance to perennial water; centre of
  gravity, the households in the cell weighted by building footprint (building density and
  plot size, v2's wealth proxy). Each rule falls back when what it reads is missing (the
  methods record lists where a rule or its fallback is adapted from `placement`). A cell
  inside a no-go area reads 0 under every rule (`placement` pushes the centre of gravity
  out of one).
- **The cell score** is `S(cell) x L(cell)`, from 0 to 1. It is flat only where both
  factors are: where no criterion varies, `S` is flat at the site's score and the cell
  score follows `L`, up to the site's score at the best cell.

Every rule here is a D placeholder (tag default) until a site is checked by hand: the cell size, the
scaling from worst to best cell, the product, the cell as the centre of gravity's neighbourhood, and
the coarser cell on a very large outline (the cell doubles until the grid over the outline's bounds
holds at most 40,000 cells, checked before the grid is built).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import shapely

from gisele.core.block4.v2.placement import COMMERCIAL_NEIGHBOUR_M, LANDING_TAG_M, SiteGeometry
from gisele.core.block4.v2.scoring import Feature, score_activity
from gisele.core.block4.v2.tables import Criteria, Level
from gisele.core.types import Tag

CELL_M = 100.0
MAX_CELLS = 40_000  # D: past this the cell doubles until the grid over the bounds fits
ROAD_REACH_M = 100.0  # the site's own rule: the roads within 100 m of the polygon
# the site's own road classes (productive use v2's site features;
# values ASSUMPTION): through traffic by class, road access by surface, else
# by class
THROUGH = {"motorway": 1.0, "trunk": 1.0, "primary": 1.0, "secondary": 0.7, "tertiary": 0.3}
PAVED_SURFACES = ("paved", "asphalt", "concrete")
PAVED_CLASSES = ("motorway", "trunk", "primary")
ALL_WEATHER_CLASSES = ("secondary", "tertiary", "unclassified", "residential")
TRACK_CLASSES = ("track", "service", "living_street")
# the criteria table's features that vary inside a site, and how a cell reads each
ROAD_FEATURES = {"road_access_score": "access", "road_class_score": "through"}
# a water distance is read at the cell when the site's value is the polygon's distance to
# the same water, to within this (the site's value is rounded to 1e-6 of its unit)
SAME_SOURCE_M = 0.01
WATER_FEATURES = {
    "fishable_water_km": ("fishable_water", 1000.0),
    "perennial_water_m": ("perennial_water", 1.0),
}
IN_SITE = (*ROAD_FEATURES, *WATER_FEATURES)
RULE_READS = {
    "roadside": "distance to a road",
    "market_cluster": f"commercial buildings within {COMMERCIAL_NEIGHBOUR_M:.0f} m",
    "landing_site": "distance to a landing, else to fishable water",
    "field_edge": "distance to perennial water",
    "centre_of_gravity": "households weighted by building footprint in the cell",
}


@dataclass(frozen=True)
class Roads:
    """The road segments the site's road features read (those within 100 m of the outline),
    each with its through-traffic and road-access score by the site's own classes."""

    geoms: np.ndarray  # shapely geometries in the site's metric CRS
    through: np.ndarray
    access: np.ndarray


def access_score(road_class: str, road_surface: str) -> float:
    """Road access as the site scores a segment: paved 1.0, unpaved all-weather 0.7, track
    0.3, any other 0."""
    if road_surface in PAVED_SURFACES or road_class in PAVED_CLASSES:
        return 1.0
    if road_class in ALL_WEATHER_CLASSES:
        return 0.7
    if road_class in TRACK_CLASSES:
        return 0.3
    return 0.0


def road_segments(
    geoms: Any, classes: Iterable[Any], surfaces: Iterable[Any], polygon: Any
) -> Roads:
    """The segments within 100 m of the outline with their scores. A class or surface is
    read as text, a missing one as "None", as the site reads them."""
    g = np.asarray(geoms, dtype=object).reshape(-1)
    cls = np.asarray([str(c) for c in classes], dtype=object)
    srf = np.asarray([str(x) for x in surfaces], dtype=object)
    keep = np.asarray(shapely.distance(g, polygon)) <= ROAD_REACH_M if len(g) else np.zeros(0, bool)
    through = np.array([THROUGH.get(c, 0.0) for c in cls[keep]], dtype=np.float64)
    access = np.array(
        [access_score(c, x) for c, x in zip(cls[keep], srf[keep], strict=True)], dtype=np.float64
    )
    return Roads(g[keep], through, access)


@dataclass(frozen=True)
class Grid:
    cell_m: float
    xy: np.ndarray  # (n, 2) cell centres in the site's metric CRS


@dataclass
class Surface:
    activity_id: str
    rule: str
    reads: str  # what the rule reads at the cell
    varies: list[str]  # the activity's criteria features read at the cell
    site_score: float  # v2's score for the site
    criteria_score: np.ndarray  # S(cell)
    location: np.ndarray  # L(cell)
    score: np.ndarray  # S x L
    notes: list[str] = field(default_factory=list)


def _axis(lo: float, hi: float, cell_m: float) -> np.ndarray:
    return np.arange(np.floor(lo / cell_m) * cell_m + cell_m / 2, hi, cell_m)


def grid(polygon: Any, cell_m: float = CELL_M, max_cells: int = MAX_CELLS) -> Grid:
    """The centres of the cells of a square grid aligned on whole multiples of the cell that
    fall inside the outline; one cell at the outline's inner point when none does. The cell
    doubles while the grid over the outline's bounds would hold more than `max_cells`,
    before that grid is built, so neither the grid nor the cells inside pass the cap."""
    x0, y0, x1, y1 = polygon.bounds
    xs, ys = _axis(x0, x1, cell_m), _axis(y0, y1, cell_m)
    while len(xs) * len(ys) > max_cells:
        cell_m *= 2.0
        xs, ys = _axis(x0, x1, cell_m), _axis(y0, y1, cell_m)
    gx, gy = np.meshgrid(xs, ys)
    pts = np.column_stack([gx.ravel(), gy.ravel()])
    inside = shapely.contains_xy(polygon, pts[:, 0], pts[:, 1]) if len(pts) else np.zeros(0, bool)
    xy = pts[inside]
    if not len(xy):
        rp = polygon.representative_point()
        xy = np.array([[rp.x, rp.y]])
    return Grid(cell_m, xy)


def _dist(xy: np.ndarray, geom: Any) -> np.ndarray | None:
    if geom is None or shapely.is_empty(geom):
        return None
    return np.asarray(shapely.distance(shapely.points(xy), geom), dtype=np.float64)


def _road_scores(g: Grid, roads: Roads) -> dict[str, np.ndarray]:
    """The best through-traffic and road-access score of the segments within 100 m of each
    cell; 0 where none is that close."""
    out = {"through": np.zeros(len(g.xy)), "access": np.zeros(len(g.xy))}
    if len(roads.geoms) == 0 or len(g.xy) == 0:
        return out
    cell_i, seg_i = shapely.STRtree(roads.geoms).query(
        shapely.points(g.xy), predicate="dwithin", distance=ROAD_REACH_M
    )
    for k, v in out.items():
        np.maximum.at(v, cell_i, getattr(roads, k)[seg_i])
    return out


def cell_features(
    g: Grid, site: SiteGeometry, feats: Mapping[str, Feature], roads: Roads
) -> dict[str, np.ndarray]:
    """The in-site features at each cell, in the units the criteria table reads them. A
    feature the site does not know stays unknown at every cell. Road access and through
    traffic read the classes of the segments within 100 m of the cell. A water distance is
    the cell's own distance to the water that set the site's value; when another source set
    it (fishable water within a WorldCover ring of the polygon), or the site reads no water
    geometry, every cell keeps the site's value."""
    out: dict[str, np.ndarray] = {}
    known = [n for n in ROAD_FEATURES if n in feats and feats[n].value is not None]
    if known:
        scores = _road_scores(g, roads)
        for name in known:
            out[name] = scores[ROAD_FEATURES[name]]
    for name, (attr, per_unit_m) in WATER_FEATURES.items():
        f = feats.get(name)
        if f is None or f.value is None:
            continue
        site_v = float(f.value)
        water = getattr(site, attr)
        d = _dist(g.xy, water)
        same = (
            d is not None
            and abs(site_v * per_unit_m - float(shapely.distance(site.polygon, water)))
            <= SAME_SOURCE_M
        )
        out[name] = d / per_unit_m if same and d is not None else np.full(len(g.xy), site_v)
    return out


def _closer(d: np.ndarray) -> np.ndarray:
    lo, hi = float(d.min()), float(d.max())
    return np.ones_like(d) if hi - lo <= 0 else (hi - d) / (hi - lo)


def _more(w: np.ndarray) -> np.ndarray:
    hi = float(w.max()) if len(w) else 0.0
    return np.ones_like(w) if hi <= 0 else w / hi


def location(rule: str, g: Grid, site: SiteGeometry) -> tuple[np.ndarray, str]:
    """The placement rule read at each cell, from 0 at the site's worst cell to 1 at its
    best, with the fallback a rule takes when what it reads is missing (roadside falls back
    on no road, where `placement` falls back on no building)."""
    n = len(g.xy)
    if rule == "market_cluster":
        idx = np.flatnonzero(site.commercial)
        if len(idx) == 0:
            v, note = location("roadside", g, site)
            return v, "no commercial building: " + note
        pts = np.asarray(shapely.points(site.x[idx], site.y[idx]), dtype=object).reshape(-1)
        tree = shapely.STRtree(pts)
        pairs = tree.query(
            shapely.points(g.xy), predicate="dwithin", distance=COMMERCIAL_NEIGHBOUR_M
        )
        count = np.bincount(pairs[0], minlength=n).astype(np.float64)
        return _more(count), RULE_READS[rule]
    if rule == "roadside":
        d = _dist(g.xy, site.roads)
        if d is None:
            v, note = location("centre_of_gravity", g, site)
            return v, "no road within reach: " + note
        return _closer(d), RULE_READS[rule]
    if rule == "landing_site":
        tags = site.landing_tags
        if tags is not None and not tags.is_empty:
            near = tags.intersection(site.polygon.buffer(LANDING_TAG_M))
            if not near.is_empty:
                return _closer(_dist(g.xy, near)), "distance to a landing tag"  # type: ignore[arg-type]
        d = _dist(g.xy, site.fishable_water)
        if d is not None:
            return _closer(d), "distance to fishable water"
        v, note = location("centre_of_gravity", g, site)
        return v, "no fishable water in reach: " + note
    if rule == "field_edge":
        d = _dist(g.xy, site.perennial_water)
        if d is not None:
            return _closer(d), RULE_READS[rule]
        v, note = location("centre_of_gravity", g, site)
        return v, "no perennial water in reach: " + note
    # centre of gravity: the households in the cell, weighted by building footprint
    w = np.zeros(n)
    if len(site.ids):
        # each building's cell by its whole multiples of the cell, as the grid is aligned
        cells = {
            (int(k[0]), int(k[1])): i
            for i, k in enumerate(np.floor(g.xy / g.cell_m).astype(np.int64).tolist())
        }
        wb = site.households.astype(np.float64) * np.maximum(site.area_m2.astype(np.float64), 1.0)
        keys = np.floor(np.column_stack([site.x, site.y]) / g.cell_m).astype(np.int64)
        for (kx, ky), wi in zip(keys.tolist(), wb.tolist(), strict=True):
            i = cells.get((kx, ky))
            if i is not None:
                w[i] += wi
    return _more(w), RULE_READS["centre_of_gravity"]


def _nogo(g: Grid, site: SiteGeometry) -> np.ndarray:
    if site.nogo is None or site.nogo.is_empty:
        return np.zeros(len(g.xy), dtype=bool)
    return np.asarray(shapely.contains_xy(site.nogo, g.xy[:, 0], g.xy[:, 1]), dtype=bool)


def surfaces(
    site: SiteGeometry,
    feats: Mapping[str, Feature],
    criteria: Criteria,
    groups: Mapping[str, str],
    activities: Sequence[str],
    level: Level = "central",
    overrides: Mapping[str, float] | None = None,
    g: Grid | None = None,
    *,
    roads: Roads,
) -> tuple[Grid, list[Surface]]:
    """Each activity's cell scores on one grid. `feats` are the features v2 scored the site
    with, `groups` each activity's value-chain group, `roads` the classed segments the
    site's road features read. The gates read each cell's exact distances: the scoring
    cache is keyed on them, not on a rounded value."""
    g = g or grid(site.polygon)
    cf = cell_features(g, site, feats, roads)
    nogo = _nogo(g, site)
    out: list[Surface] = []
    for act in activities:
        group = groups[act]
        site_s = score_activity(act, group, criteria, feats, level, "central", overrides)
        varies = sorted({c.feature for c in criteria.of(act) if c.feature in cf})
        if varies:
            memo: dict[tuple[float, ...], float] = {}
            s = np.empty(len(g.xy))
            for i in range(len(g.xy)):
                key = tuple(float(cf[f][i]) for f in varies)
                if key not in memo:
                    at = dict(feats)
                    for f, v in zip(varies, key, strict=True):
                        at[f] = feats[f].model_copy(update={"value": v})
                    memo[key] = score_activity(
                        act, group, criteria, at, level, "central", overrides
                    ).score
                s[i] = memo[key]
        else:
            s = np.full(len(g.xy), site_s.score)
        rule = criteria.placement.get(act, ("centre_of_gravity", ""))[0]
        loc, reads = location(rule, g, site)
        loc = np.where(nogo, 0.0, loc)
        out.append(
            Surface(
                activity_id=act,
                rule=rule,
                reads=reads,
                varies=varies,
                site_score=site_s.score,
                criteria_score=s,
                location=loc,
                score=s * loc,
                notes=["a no-go area covers some cells: they read 0"] if nogo.any() else [],
            )
        )
    return g, out


TAG = Tag.DEFAULT
