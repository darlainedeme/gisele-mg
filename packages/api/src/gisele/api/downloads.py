"""The web app's step downloads (Settings, Data and licences) handed out each step's stored
output with its coordinate keys dropped in the browser. The rows kept their building ids:
Demand's `bundles.<case>.buildings` (one row per building, with its chance of connecting, its
kWh a day and its peak), Network's `not_connected`, Productive use's `loads`. Every id joins
to the building layer, which serves the footprints, so each row goes back on its home.

A step's download is built here, on the server, from the stored output:

- every list whose items name a building of the run's twin becomes the totals of its items
  in 100 m cells on the report's fixed lattice (`gisele.core.lattice.cell_grid`), so a row
  says which cell its buildings are in and how many, never which building;
- any other value that names a building of the twin is dropped;
- every coordinate is dropped but the site's own (its centre, the power house's plots and
  the route to the grid), the rule the web app applied (`packages/web/src/stepOutputs.ts`).

Nothing is stored and no number moves: the download is computed on request from the stored output
and block 2's buildings table. The raw block routes go behind the team access key and the field
plan's points become 100 m cells next.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

# 2: a household's id names its building too
VERSION = 2
RULE = (
    "households appear only as 100 m cells. Every list of buildings is given as its totals in "
    "100 m cells on a fixed lattice (the report's), every building id and household id is "
    "dropped, and only the site's own coordinates are kept."
)
# a household's id, as block 3 writes it (`block3/households.py`): `hh_` and the 16 hex digits of
# its draw key, which `demand.py` derives from its building's id, so the id can be joined back to
# the building. It names a building for every rule here, so an output that lists households can
# never slip past.
HOUSEHOLD_ID = re.compile(r"hh_[0-9a-f]{16}")
CELL_M = 100.0
# the keys that hold a position, and x and y when they come as a pair (stepOutputs.ts)
COORDS = frozenset(
    {"lat", "lon", "lng", "latitude", "longitude", "coordinates", "geometry", "centroid"}
)
# a categorical field is counted by value in a cell when it takes at most this many values
CATEGORIES = 20

Path = tuple[str, ...]

# where a step's output keeps its coordinates, by the path of keys from its top (lists add
# nothing to the path), as stepOutputs.ts keeps them. Nothing else keeps any.
KEEP: dict[str, Callable[[Path], bool]] = {
    # Site's centre, which the site card shows
    "block0": lambda p: p[:1] == ("centroid",),
    # the power house's candidate plots and the chosen one
    "block5": lambda p: p[:1] in (("candidates",), ("chosen",)),
    "block5_pick": lambda p: p[:1] == ("chosen",),
    # the same plots, weighed by the network
    "block7_plots": lambda p: p[:1] == ("plots",),
    # the route to the grid: where it starts and where it attaches
    "grid_route": lambda p: True,
}


def keeps_none(path: Path) -> bool:
    """A step that keeps no coordinate."""
    return False


def homes(parquet: bytes | None) -> dict[str, tuple[float, float]]:
    """Each building of block 2's twin, by id, at its centre (lon, lat)."""
    if not parquet:
        return {}
    import pyarrow.parquet as pq

    t = pq.read_table(io.BytesIO(parquet))
    if "id" not in t.column_names:
        return {}
    ids = [str(x) for x in t.column("id").to_pylist()]
    nowhere = (float("nan"), float("nan"))
    if "lon" not in t.column_names or "lat" not in t.column_names:
        return dict.fromkeys(ids, nowhere)
    lon, lat = t.column("lon").to_pylist(), t.column("lat").to_pylist()
    return {
        i: nowhere if x is None or y is None else (float(x), float(y))
        for i, x, y in zip(ids, lon, lat, strict=True)
    }


def _is_coordinate(key: str, o: Mapping[str, Any]) -> bool:
    if key in COORDS:
        return True
    return (
        key in ("x", "y")
        and isinstance(o.get("x"), int | float)
        and isinstance(o.get("y"), int | float)
    )


def _names_a_building(v: Any, ids: Mapping[str, Any]) -> bool:
    """Whether a value names a building of the twin: its id, or a household id, which joins
    back to its building."""
    return isinstance(v, str) and (v in ids or HOUSEHOLD_ID.fullmatch(v) is not None)


def _item_building(item: Mapping[str, Any], ids: Mapping[str, Any]) -> str | None:
    return next((str(v) for v in item.values() if _names_a_building(v, ids)), None)


def _is_number(v: Any) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def cells(
    items: Sequence[Mapping[str, Any]], where: Mapping[str, tuple[float, float]]
) -> dict[str, Any]:
    """A list of buildings' rows as its totals in 100 m cells: each cell's place on the
    lattice and its bounds, how many rows fall in it, the sum of each number, the count of
    each true flag and of each value of a field with few values. Rows whose building has no
    position are totalled apart. Ids, coordinates and nested values are left out, and the
    fields left out are named."""
    from gisele.core.lattice import cell_grid

    placed: list[tuple[float, float]] = []
    rows: list[Mapping[str, Any]] = []
    loose: list[Mapping[str, Any]] = []
    for it in items:
        b = _item_building(it, where)
        xy = where.get(b) if b is not None else None
        if xy is None or xy[0] != xy[0] or xy[1] != xy[1]:  # NaN: no position
            loose.append(it)
        else:
            placed.append(xy)
            rows.append(it)
    left_out: set[str] = set()

    def totals(group: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {"rows": len(group)}
        keys: list[str] = []
        for it in group:
            keys += [k for k in it if k not in keys]
        for k in keys:
            vals = [it[k] for it in group if k in it and it[k] is not None]
            if k in COORDS or k in ("x", "y") or any(_names_a_building(v, where) for v in vals):
                left_out.add(k)
            elif vals and all(isinstance(v, bool) for v in vals):
                out[k] = sum(1 for v in vals if v)
            elif vals and all(_is_number(v) for v in vals):
                out[k] = round(float(sum(vals)), 6)
            elif vals and all(isinstance(v, str) for v in vals):
                distinct = sorted(set(vals))
                if len(distinct) <= CATEGORIES:
                    out[k] = {v: vals.count(v) for v in distinct}
                else:
                    left_out.add(k)
            elif vals:
                left_out.add(k)
        return out

    out_cells: list[dict[str, Any]] = []
    grid = cell_grid(placed, CELL_M)
    if grid is not None:
        (x0, y0, dx, dy), members = grid
        for (i, j), ks in members.items():
            out_cells.append(
                {
                    "cell": [i, j],
                    "bounds": [
                        round(x0 + i * dx, 6),
                        round(y0 + j * dy, 6),
                        round(x0 + (i + 1) * dx, 6),
                        round(y0 + (j + 1) * dy, 6),
                    ],
                    **totals([rows[k] for k in ks]),
                }
            )
    result: dict[str, Any] = {
        "cell_m": CELL_M,
        "rows": len(items),
        "cells": out_cells,
    }
    if loose:
        result["without_position"] = totals(loose)
    if left_out:
        result["left_out"] = sorted(left_out)
    return result


def granular(block: str, output: Any, where: Mapping[str, tuple[float, float]]) -> Any:
    """A step's stored output as the granular view serves it until the release
    (`gisele.api.release`): one row per building, as stored, and beside each bundle's buildings of
    the demand step their totals in 100 m squares (`buildings_cells`, as `cells` writes them), which
    Demand's heat map draws in both views. Every square shows its figures until the release, so each
    is marked `few_buildings: false`. Other steps, and a run whose buildings have no position, are
    served as stored."""
    if block.split("@")[0] != "block3" or not isinstance(output, dict) or not where:
        return output
    bundles = output.get("bundles")
    if not isinstance(bundles, dict):
        return output
    out: dict[str, Any] = {}
    for name, b in bundles.items():
        rows = b.get("buildings") if isinstance(b, dict) else None
        if isinstance(rows, list) and any(
            isinstance(x, dict) and _item_building(x, where) for x in rows
        ):
            squares = cells([x for x in rows if isinstance(x, dict)], where)
            squares["cells"] = [{**c, "few_buildings": False} for c in squares["cells"]]
            b = {**b, "buildings_cells": squares}
        out[name] = b
    return {**output, "bundles": out}


def step_download(block: str, output: Any, where: Mapping[str, tuple[float, float]]) -> Any:
    """A step's stored output as it may be downloaded: its lists of buildings as 100 m cell totals,
    no building id, and no coordinate but the site's own."""
    keep = KEEP.get(block.split("@")[0], keeps_none)

    def walk(v: Any, path: Path) -> Any:
        if isinstance(v, dict):
            out: dict[str, Any] = {}
            for k, x in v.items():
                here = (*path, k)
                if _is_coordinate(k, v) and not keep(here):
                    continue
                if _names_a_building(x, where):
                    continue
                out[k] = walk(x, here)
            return out
        if isinstance(v, list):
            if any(isinstance(x, dict) and _item_building(x, where) for x in v):
                return cells([x for x in v if isinstance(x, dict)], where)
            if v and all(_names_a_building(x, where) for x in v):
                return {"buildings": len(v)}
            return [walk(x, path) for x in v if not _names_a_building(x, where)]
        return v

    body = walk(output, ())
    if isinstance(body, dict):
        return {"download_rule": RULE, "download_version": VERSION, **body}
    return body
