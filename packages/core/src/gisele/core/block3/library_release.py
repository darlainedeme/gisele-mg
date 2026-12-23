"""What the household demand library may share: 100 m cells, never a household.

- whatever the library shares leaves as 100 m cells only: each cell's grid index, household
  count and load, with the grid's definition, the run and the unit. No unit id, coordinate,
  type, person, wealth or appliance field, and no reverse mapping;
- each internal unit goes to exactly one cell, by its anchor point and `floor`, so a point
  on a boundary goes to the cell east or north of the line, the same whatever the order;
  mass and load are summed, never rounded;
- suppression is a declared rule (a minimum household count, with its tag and basis) or
  none; a cell below it is withheld, with no count and no load, never zero; visible cells
  keep their values, the release says it is partial and carries no total;
- the equal-service adapter gives every plan the same requested load by cell; a plan
  changes only what it supplies, and unmet is requested less supplied;
- C items are comparisons and never operative: `operative` keeps P and D items only.

No step reads this module yet, so library off is the run as it is. Pure; no I/O.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gisele.core.block3.library import AggregateItem, InvalidInput, _mass

Cell = tuple[int, int]


@dataclass(frozen=True)
class Grid:
    """A grid of `dx` by `dy` cells from (x0, y0) in `crs`, with its version."""

    x0: float
    y0: float
    dx: float
    dy: float
    crs: str
    version: str

    def __post_init__(self) -> None:
        for v, what in ((self.x0, "x0"), (self.y0, "y0")):
            if not math.isfinite(v):
                raise InvalidInput(f"the grid's {what} must be finite")
        for v, what in ((self.dx, "dx"), (self.dy, "dy")):
            if not (math.isfinite(v) and v > 0.0):
                raise InvalidInput(f"the grid's {what} must be positive and finite")
        if not self.crs or not self.version:
            raise InvalidInput("a grid needs its CRS and its version")

    def cell(self, x: float, y: float) -> Cell:
        return math.floor((x - self.x0) / self.dx), math.floor((y - self.y0) / self.dy)


@dataclass(frozen=True)
class Unit:
    """An internal analytical unit: never shared, only summed into its cell."""

    id: str
    x: float
    y: float
    households: float
    load_kwh: float


@dataclass(frozen=True)
class Suppression:
    """A declared release rule: cells under `min_households` are withheld."""

    min_households: float
    tag: str = "D"
    basis: str = ""

    def __post_init__(self) -> None:
        _mass(self.min_households, "the minimum households")
        if self.tag not in ("P", "D", "C") or not self.basis:
            raise InvalidInput("a suppression rule needs its tag and its basis")


@dataclass(frozen=True)
class CellValue:
    cell: Cell
    households: float | None
    load_kwh: float | None
    withheld: bool = False


@dataclass(frozen=True)
class Release:
    """The library's only shareable product: cells and provenance."""

    grid: Grid
    run: str
    cells: tuple[CellValue, ...]
    complete: bool
    total_households: float | None
    suppression: Suppression | None
    unit: str = "households; kWh a year"


def project(
    units: Iterable[Unit], grid: Grid, run: str, suppression: Suppression | None = None
) -> Release:
    """Internal units summed into their one cell each, then the release rule applied."""
    seen: set[str] = set()
    sums: dict[Cell, list[float]] = {}
    for u in units:
        if u.id in seen:
            raise InvalidInput("a unit may enter the release once")
        seen.add(u.id)
        if not (math.isfinite(u.x) and math.isfinite(u.y)):
            raise InvalidInput("a unit's anchor must be finite")
        h = _mass(u.households, "a unit's households")
        e = _mass(u.load_kwh, "a unit's load")
        acc = sums.setdefault(grid.cell(u.x, u.y), [0.0, 0.0])
        acc[0] += h
        acc[1] += e
    cells = []
    for c in sorted(sums):
        h, e = sums[c]
        if suppression is not None and h < suppression.min_households:
            cells.append(CellValue(c, None, None, True))
        else:
            cells.append(CellValue(c, h, e))
    complete = not any(c.withheld for c in cells)
    total = sum(h for h, _ in sums.values()) if complete else None
    return Release(grid, run, tuple(cells), complete, total, suppression)


def payload(release: Release) -> dict[str, Any]:
    """The release as it may be served, an allowlist: nothing else is ever written."""
    g = release.grid
    s = release.suppression
    return {
        "grid": {
            "x0": g.x0,
            "y0": g.y0,
            "dx": g.dx,
            "dy": g.dy,
            "crs": g.crs,
            "version": g.version,
        },
        "run": release.run,
        "unit": release.unit,
        "complete": release.complete,
        "suppression": None
        if s is None
        else {"min_households": s.min_households, "tag": s.tag, "basis": s.basis},
        "cells": [
            {
                "i": c.cell[0],
                "j": c.cell[1],
                "households": c.households,
                "load_kwh": c.load_kwh,
                "withheld": c.withheld,
            }
            for c in release.cells
        ],
    }


@dataclass(frozen=True)
class Service:
    requested: dict[Cell, float]
    supplied: dict[Cell, float]
    unmet: dict[Cell, float]


def equal_service(
    requested: Mapping[Cell, float], supplied: Mapping[str, Mapping[Cell, float]]
) -> dict[str, Service]:
    """Every plan gets the same requested load by cell; it changes only what it supplies."""
    req = {c: _mass(v, f"the requested load of {c}") for c, v in requested.items()}
    out = {}
    for plan, by_cell in supplied.items():
        if set(by_cell) != set(req):
            raise InvalidInput(f"plan {plan!r} must serve the same cells as requested")
        sup = {c: _mass(by_cell[c], f"{plan!r} supply at {c}") for c in req}
        if any(sup[c] > req[c] + 1e-9 for c in req):
            raise InvalidInput(f"plan {plan!r} supplies more than is requested")
        out[plan] = Service(dict(req), sup, {c: req[c] - sup[c] for c in req})
    return out


def operative(items: Sequence[AggregateItem]) -> list[AggregateItem]:
    """The items that may drive a number: P and D, never a C comparison."""
    kept = [i for i in items if i.tag in ("P", "D")]
    if not kept:
        raise InvalidInput("no operative item: a C comparison never takes its place")
    return kept
