"""Block 13's batch site list: the DRE Atlas settlements a batch may run on, and the trial's
stratified pick.

Pure functions on the Atlas's columns; reading the mirror and driving the runs is the caller's
work. Mozambique's release (2025-06-10) has no rural flag and no access class, so two
proxies stand in, each tagged and listed in the placeholders:

- unserved: the Atlas's `has_nightlight` false (the release's own lit flag);
- rural: the building cap, 2,000, which leaves out the towns.

The distance is the Atlas's `distance_to_existing_transmission_lines`, a screening
distance read from the list, not block 1's grid rule, which needs a run per site.

The trial ("20 sites chosen to span size, distance to grid and province, with one deliberate
failure") is a stratified pick: each province gets a quota, every slot asks for a size class and a
distance class in turn, and a seeded draw picks the settlement within the slot, so the same list and
seed give the same sites.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
import shapely

from gisele.core.geometry import WGS84, project, utm_zone_array
from gisele.core.params import Param, param
from gisele.core.types import Tag

PARAMS: dict[str, Param] = {
    "min_buildings": param(100, "buildings", "100 to 2,000 buildings"),
    "max_buildings": param(
        2000,
        "buildings",
        "also the rural proxy, since the release has no rural flag; placeholder",
    ),
    "min_grid_km": param(
        5.0,
        "km",
        "block 1's grid rule, default 5 km, read here from the Atlas's "
        "distance to existing lines; placeholder",
    ),
    "unserved_rule": param(
        "no_nightlight",
        None,
        "the Atlas's has_nightlight false stands for its access class, which Mozambique's "
        "release does not carry; proxy",
        tag=Tag.PROXY,
    ),
    # A site clears only against a threshold, editable, and Mozambique has none on record, so the
    # portfolio says so and never marks a site as clearing
    "clear_threshold_usd_per_connection": param(
        None,
        "USD per connection",
        "the country table's rbf_usd_per_connection, the results-based financing a "
        "connection earns; not on record for Mozambique (BRILHO and +SOL give grants per "
        "company, the per-connection rate unverified)",
    ),
}

# Two reference lines so the table still reads where no threshold is on record, Nigeria's DARES
# per-connection grants; another country's figures, never applied.
REFERENCES: dict[str, Param] = {
    "dares_low": param(
        350.0,
        "USD per connection",
        "Nigeria's DARES, the low end of its AC per-connection grant, USD 350 to 600 (the DARES "
        "programme manual, Table 1.7, p. 43); a reference from another country",
        tag=Tag.REFERENCE,
    ),
    "dares_high": param(
        600.0,
        "USD per connection",
        "Nigeria's DARES, the high end of its AC per-connection grant, USD 350 to 600 (the "
        "DARES programme manual, Table 1.7, p. 43); a reference from another country",
        tag=Tag.REFERENCE,
    ),
}

NO_THRESHOLD = "no threshold on record"

# the trial's classes: buildings, and km to existing lines
SIZE_EDGES = (100, 150, 300, 600, 1200)
DIST_EDGES = (5.0, 20.0, 50.0, 100.0)
# a province with fewer candidates than this is an artefact of the admin layer (the
# release names five settlements "Central Region" or "Southern Region")
MIN_PROVINCE = 20
# a settlement with no province in the release takes no slot
MISSING = ("", "None", "nan")
# the release names a settlement it has no name for "Location #<n>"
UNNAMED_PREFIX = "Location #"


def named(names: Sequence[object] | np.ndarray) -> np.ndarray:
    """Whether each settlement has a real name, not the release's "Location #<n>"."""

    def real(n: object) -> bool:
        text = "" if n is None else str(n).strip()
        return text not in MISSING and not text.startswith(UNNAMED_PREFIX)

    return np.array([real(n) for n in names], dtype=bool)


def eligible(
    buildings: np.ndarray,
    lit: np.ndarray,
    grid_km: np.ndarray,
    min_buildings: int = 100,
    max_buildings: int = 2000,
    min_grid_km: float = 5.0,
) -> np.ndarray:
    """A missing light flag counts as unlit; a missing distance never passes."""
    b = np.asarray(buildings, dtype=float)
    d = np.asarray(grid_km, dtype=float)

    def is_lit(v: object) -> bool:
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return False
        return bool(v)

    dark = np.array([not is_lit(v) for v in lit], dtype=bool)
    with np.errstate(invalid="ignore"):
        out: np.ndarray = (b >= min_buildings) & (b <= max_buildings) & dark & (d > min_grid_km)
    return out


def classes(values: np.ndarray, edges: Sequence[float]) -> np.ndarray:
    """The class of each value: 0 below the second edge, len(edges) - 1 at the last."""
    out: np.ndarray = np.clip(
        np.searchsorted(np.asarray(edges, float), values, side="right") - 1, 0, None
    )
    return out


@dataclass(frozen=True)
class Slot:
    province: str
    size_class: int
    dist_class: int


def quotas(provinces: Sequence[str], n: int) -> list[tuple[str, int]]:
    """Each province one site, then one more each from the largest down, until n."""
    names, counts = np.unique(np.asarray(provinces, dtype=str), return_counts=True)
    keep = [
        (str(p), int(c))
        for p, c in zip(names, counts, strict=True)
        if c >= MIN_PROVINCE and str(p) not in MISSING
    ]
    keep.sort(key=lambda x: (-x[1], x[0]))
    q = {p: 0 for p, _ in keep}
    order = [p for p, _ in keep]
    i = 0
    while sum(q.values()) < n and order:
        q[order[i % len(order)]] += 1
        i += 1
    return [(p, q[p]) for p in order if q[p] > 0]


def slots(provinces: Sequence[str], n: int) -> list[Slot]:
    """The trial's n slots: the quotas in turn, each slot the next size class and the
    next distance class, so sizes and distances spread across the provinces."""
    out: list[Slot] = []
    rounds = max((q for _, q in quotas(provinces, n)), default=0)
    qs = quotas(provinces, n)
    k = 0
    for r in range(rounds):
        for p, q in qs:
            if r < q:
                out.append(Slot(p, k % len(SIZE_EDGES), k % len(DIST_EDGES)))
                k += 1
    return out


def pick(
    provinces: Sequence[str],
    buildings: np.ndarray,
    grid_km: np.ndarray,
    named: np.ndarray,
    n: int,
    seed: int,
) -> list[tuple[int, Slot, str]]:
    """The stratified pick over the eligible rows: (row, slot, how the slot was met).
    Within a slot a named settlement is preferred; an empty slot widens to its province
    and size class, then its province and distance class, then its province."""
    names = [str(x) for x in np.asarray(provinces, dtype=str)]
    return pick_slots(slots(names, n), names, buildings, grid_km, named, seed)


def pick_slots(
    slot_list: Sequence[Slot],
    provinces: Sequence[str],
    buildings: np.ndarray,
    grid_km: np.ndarray,
    named: np.ndarray,
    seed: int,
    kept: Mapping[int, int] | None = None,
) -> list[tuple[int, Slot, str]]:
    """The pick over given slots. A slot in `kept` (its index to a row) keeps that row and draws
    nothing; every other slot draws as `pick` does and never takes a kept row. With none kept it is
    `pick` over its own slots, draw for draw. A redraw under the gridfinder filter keeps an earlier
    batch's passing sites this way."""
    prov = np.asarray(provinces, dtype=str)
    sc = classes(np.asarray(buildings, float), SIZE_EDGES)
    dc = classes(np.asarray(grid_km, float), DIST_EDGES)
    nm = np.asarray(named, dtype=bool)
    rng = np.random.default_rng(seed)
    held = dict(kept or {})
    taken: set[int] = set(held.values())
    out: list[tuple[int, Slot, str]] = []
    for k, s in enumerate(slot_list):
        if k in held:
            out.append((held[k], s, "kept"))
            continue
        inp = prov == s.province
        tries = (
            ("exact", inp & (sc == s.size_class) & (dc == s.dist_class)),
            ("any distance", inp & (sc == s.size_class)),
            ("any size", inp & (dc == s.dist_class)),
            ("province only", inp),
        )
        for how, mask in tries:
            rows = [int(i) for i in np.flatnonzero(mask) if int(i) not in taken]
            if not rows:
                continue
            pool = [i for i in rows if nm[i]] or rows
            i = int(pool[int(rng.integers(len(pool)))])
            taken.add(i)
            out.append((i, s, how))
            break
    return out


def line_distance_m(lon: np.ndarray, lat: np.ndarray, lines: Sequence[object]) -> np.ndarray:
    """Metres from each point (WGS 84) to the nearest of `lines`, measured in the point's own UTM
    zone, as block 1 measures a site's centroid distance to the grid; inf with no line. The batch's
    gridfinder filter reads gridfinder's predicted MV line this way from the Atlas point."""
    x, y = np.asarray(lon, float), np.asarray(lat, float)
    out = np.full(len(x), np.inf)
    geoms = np.asarray(list(lines), dtype=object)
    if not len(geoms) or not len(x):
        return out
    zones = utm_zone_array(x, y)
    for zone in np.unique(zones):
        m = zones == zone
        crs = f"EPSG:{int(zone)}"
        tree = shapely.STRtree(project(geoms, WGS84, crs))
        points = project(shapely.points(x[m], y[m]), WGS84, crs)
        _, d = tree.query_nearest(points, return_distance=True, all_matches=False)
        out[m] = d
    return out


def inclusion_probabilities(
    provinces: Sequence[str],
    buildings: np.ndarray,
    grid_km: np.ndarray,
    named: np.ndarray,
    n: int,
    *,
    draws: int = 1000,
    seed: int = 0,
) -> np.ndarray:
    """Estimate each eligible row's inclusion probability by replaying `pick`.

    Keep the frame and its row order fixed; replay seeds `seed` through
    `seed + draws - 1`. Each probability is the number of picks containing that row
    divided by `draws`, including zero for rows the sampler cannot select. This is a
    Monte Carlo estimate conditional on the supplied eligible frame, not a uniform
    sampling weight or a model run. No deliberate failure is added.
    """
    if draws < 1:
        raise ValueError("draws must be positive")
    if n < 0 or seed < 0:
        raise ValueError("n and seed must be non-negative")
    for values in (buildings, grid_km, named):
        if np.asarray(values).shape != (len(provinces),):
            raise ValueError("frame columns must be one-dimensional and have the same length")
    counts = np.zeros(len(provinces), dtype=np.int64)
    for draw_seed in range(seed, seed + draws):
        for row, _, _ in pick(provinces, buildings, grid_km, named, n, draw_seed):
            counts[row] += 1
    return counts / draws


def empty_point(
    lon: np.ndarray, lat: np.ndarray, box: tuple[float, float, float, float], step: float = 0.05
) -> tuple[float, float, float]:
    """The point of a box farthest from every settlement, on a grid of `step` degrees:
    (lon, lat, km to the nearest settlement). The deliberate failure's polygon sits
    there, a place with no buildings."""
    xs = np.arange(box[0], box[2] + 1e-9, step)
    ys = np.arange(box[1], box[3] + 1e-9, step)
    gx, gy = np.meshgrid(xs, ys)
    px, py = gx.ravel(), gy.ravel()
    lat0 = np.deg2rad(np.mean([box[1], box[3]]))
    sx = np.asarray(lon, float) * np.cos(lat0) * 111.32
    sy = np.asarray(lat, float) * 110.57
    best = (float(px[0]), float(py[0]), -1.0)
    for x, y in zip(px, py, strict=True):
        d = float(np.min(np.hypot(sx - x * np.cos(lat0) * 111.32, sy - y * 110.57)))
        if d > best[2]:
            best = (float(x), float(y), d)
    return best


def clears(subsidy_per_connection: float | None, threshold: float | None) -> bool | str | None:
    """Whether a site clears: its subsidy per connection at or below the threshold, the same
    quantity as the RBF a connection earns (the threshold and the DARES lines are subsidies per
    connection; the figure is the Business model page's smallest subsidy per connection at the
    affordable tariffs, in present value). With no threshold, the words "no threshold on record",
    never a yes; with no figure (a failed run), None."""
    if threshold is None:
        return NO_THRESHOLD
    if subsidy_per_connection is None:
        return None
    return bool(subsidy_per_connection <= threshold)


def against_references(subsidy_per_connection: float | None) -> str | None:
    """Where a site's subsidy per connection sits against the two reference lines, for
    reading only: at or below the lower, between them, or above the higher."""
    if subsidy_per_connection is None:
        return None
    low = float(REFERENCES["dares_low"].value)
    high = float(REFERENCES["dares_high"].value)
    if subsidy_per_connection <= low:
        return f"at or below USD {low:,.0f}"
    if subsidy_per_connection <= high:
        return f"USD {low:,.0f} to {high:,.0f}"
    return f"above USD {high:,.0f}"
