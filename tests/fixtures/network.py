"""A synthetic village for block 7, built from coordinates alone (no random numbers), so its routed
network can be pinned to the metre.

Three east-west streets 900 m long, 200 m apart, joined by a north-south street
through the middle; a house every 30 m on both sides of each street, 25 m back; a
hamlet of 20 houses 300 m east of the streets, off the road; the power house at the
crossing of the middle street.

`hamlets_route` is the MV option's village: hamlets of 24 houses along one road, `spacing` metres
apart, the power house at the road's west end; dispersed (1.5 km) the LV network cannot reach them,
compact (150 m) it can.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import shapely

from gisele.core.block3.profiles import coincidence
from gisele.core.block7.graph import Route, RouteInputs, RouteParams, route
from gisele.core.block7.network import Customers, NetworkInputs

ROOT = (450.0, 200.0)
STREETS_Y = (0.0, 200.0, 400.0)


def roads() -> list[Any]:
    out = [shapely.LineString([(0.0, y), (900.0, y)]) for y in STREETS_Y]
    out.append(shapely.LineString([(450.0, -100.0), (450.0, 500.0)]))
    return out


def houses(hamlet: bool = True) -> tuple[np.ndarray, np.ndarray]:
    pts = [
        (x, y + side)
        for y in STREETS_Y
        for side in (-25.0, 25.0)
        for x in np.arange(15.0, 900.0, 30.0)
    ]
    if hamlet:
        pts += [(1200.0 + 20.0 * (i % 5), 150.0 + 20.0 * (i // 5)) for i in range(20)]
    xy = np.asarray(pts, dtype=np.float64)
    ids = np.array([f"h{i:03d}" for i in range(len(xy))], dtype=object)
    return ids, xy


def village_route(params: RouteParams | None = None, hamlet: bool = True, **kw: Any) -> Route:
    ids, xy = houses(hamlet)
    return route(
        RouteInputs(
            root_xy=ROOT,
            building_ids=ids,
            building_xy=xy,
            roads=kw.pop("roads", roads()),
            params=params or RouteParams(),
            **kw,
        )
    )


def village_customers(
    r: Route, kw_each: float = 1.2, p50_every: int = 1, p90_every: int = 1
) -> Customers:
    """Every house one household and one meter at `kw_each` kW when it connects; the
    P50 (P90) set is every n-th house, the rest connect with probability 0.3."""
    n = len(r.building_ids)
    idx = np.arange(n)
    p50 = idx % p50_every == 0
    p90 = idx % p90_every == 0
    return Customers(
        ids=r.building_ids,
        lonlat=np.zeros((n, 2)),
        kind=np.array(["residential"] * n, dtype=object),
        households=np.ones(n),
        peak_kw=np.full(n, kw_each),
        meters=np.ones(n, dtype=np.int64),
        meters_3ph=np.zeros(n, dtype=np.int64),
        three_phase=np.zeros(n, dtype=bool),
        probability=np.where(p50, 1.0, 0.3),
        p50=p50,
        p90=p90 | p50,
    )


def village_inputs(
    r: Route, cu: Customers, assumptions: dict[str, Any] | None = None, **kw: Any
) -> NetworkInputs:
    return NetworkInputs(
        site_id="synthetic-village",
        route=r,
        customers=cu,
        coincidence=coincidence,
        unit_costs=kw.pop("unit_costs", {}),
        assumptions=assumptions or {},
        **kw,
    )


def hamlets_route(spacing: float, n: int = 4) -> Route:
    """n hamlets of 24 houses (a 6 x 2 block 25 m apart on each side of the road, 30 m
    back), centred `spacing` metres apart along one east-west road, the power house on
    the road 100 m west of the first."""
    pts = [
        (j * spacing + 25.0 * i, side * (30.0 + 25.0 * row))
        for j in range(n)
        for side in (-1.0, 1.0)
        for row in range(2)
        for i in range(6)
    ]
    xy = np.asarray(pts, dtype=np.float64)
    ids = np.array([f"m{i:03d}" for i in range(len(xy))], dtype=object)
    road = shapely.LineString([(-100.0, 0.0), ((n - 1) * spacing + 250.0, 0.0)])
    return route(RouteInputs(root_xy=(-100.0, 0.0), building_ids=ids, building_xy=xy, roads=[road]))
