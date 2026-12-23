"""The fixed 100 m lattice households are shown on, the report's map cells, the steps' downloads and
block 11's field cells alike.

Moved here from `gisele.api.report` so block 11, in core, lays the same squares: a cell in
the field plan's points file is the cell the report prints.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

# the cell's side, a placeholder (D)
CELL_M = 100.0

Grid = tuple[float, float, float, float]


def lattice_line(v: float, step: float) -> float:
    """The lattice line at or below `v`, a whole number of `step`s from 0: never `v` itself unless
    `v` falls on a line."""
    n = math.floor(v / step)
    line = n * step
    # floating point can put n * step a hair above v; the line is then the one below
    return (n - 1) * step if line > v else line


def cell_grid(
    pts: Sequence[tuple[float, float]], size_m: float = CELL_M
) -> tuple[Grid, dict[tuple[int, int], list[int]]] | None:
    """The grid of `size_m` squares, (x0, y0, dx, dy) in degrees, and for each square that holds a
    point the points' indexes, squares in order. The printed map's cells and the screen's are this
    one grid.

    The origin is snapped to a fixed lattice, never taken from a point: y0 is the line of `dy` (size
    over 110,574 m a degree) from the equator at or below the southernmost point, and x0 the line of
    `dx` (size over 111,320 m cos y0 a degree) from the prime meridian at or below the westernmost
    point. So the grid printed with the cells says only which 100 m cell the south-west home is in,
    never its coordinates.
    """
    if not pts:
        return None
    dy = size_m / 110_574.0
    y0 = lattice_line(min(y for _, y in pts), dy)
    dx = size_m / (111_320.0 * math.cos(math.radians(y0)))
    x0 = lattice_line(min(x for x, _ in pts), dx)
    cells: dict[tuple[int, int], list[int]] = {}
    for k, (x, y) in enumerate(pts):
        cells.setdefault((math.floor((x - x0) / dx), math.floor((y - y0) / dy)), []).append(k)
    return (x0, y0, dx, dy), dict(sorted(cells.items()))
