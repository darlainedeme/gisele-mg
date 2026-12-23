"""Block 11's field cells.

A home never leaves the tool as a point. The field plan's sample of homes, and any other point to
visit that stands at a home (a business run from a home, an unreachable home, a line end at a home),
is given as the 100 m cell of the report's lattice the home is in (`gisele.core.lattice`): how many
homes to visit there, and the rule for choosing them on the ground.

The field return links by cell too. A household survey answer carries its cell's id, and
the tool applies a cell's answers to that cell's homes in a fixed order: the plan's sampled
homes first, in the plan's order, then the homes block 3 can connect (not served, with a
household), then the rest, each by id. So a return with one answer per sampled home reaches
exactly the sample's homes.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.lattice import cell_grid

# a point this close to a home's centre stands at the home, and goes into its cell
NEAR_M = 3.0
M_PER_DEG_LAT = 110_574.0
M_PER_DEG_LON = 111_320.0


def cell_id(i: int, j: int) -> str:
    """A cell's name on the field map: its column and row on the site's lattice, from the
    south-west cell C0-0."""
    return f"C{i}-{j}"


@dataclass(frozen=True)
class Cell:
    id: str
    bounds: tuple[float, float, float, float]  # west, south, east, north, in degrees
    homes: tuple[str, ...]  # the homes' building ids, in the order answers are applied

    @property
    def centre(self) -> tuple[float, float]:
        w, s, e, n = self.bounds
        return (round((w + e) / 2, 7), round((s + n) / 2, 7))


def _is_home(b: Mapping[str, Any]) -> bool:
    return b.get("class") == "residential" and b.get("lon") is not None and b.get("lat") is not None


class HomeCells:
    """The site's homes (its residential buildings) in their 100 m cells."""

    def __init__(self, buildings: Sequence[Mapping[str, Any]], sampled: Sequence[str] = ()):
        homes = [b for b in buildings if _is_home(b)]
        self._ids = [str(b["id"]) for b in homes]
        self._xy = np.array(
            [(float(b["lon"]), float(b["lat"])) for b in homes], dtype=float
        ).reshape(-1, 2)
        rank = {str(b): k for k, b in enumerate(sampled)}
        can_connect = {
            str(b["id"]): not b.get("served") and int(b.get("households") or 0) > 0 for b in homes
        }

        def order(b: str) -> tuple[bool, int, bool, str]:
            return (b not in rank, rank.get(b, 0), not can_connect[b], b)

        self.cells: dict[str, Cell] = {}
        self.of: dict[str, str] = {}  # a home's building id -> its cell's id
        grid = cell_grid([(float(x), float(y)) for x, y in self._xy])
        if grid is None:
            return
        (x0, y0, dx, dy), members = grid
        for (i, j), ks in members.items():
            cid = cell_id(i, j)
            ids = [self._ids[k] for k in ks]
            self.cells[cid] = Cell(
                cid,
                (
                    round(x0 + i * dx, 7),
                    round(y0 + j * dy, 7),
                    round(x0 + (i + 1) * dx, 7),
                    round(y0 + (j + 1) * dy, 7),
                ),
                tuple(sorted(ids, key=order)),
            )
            for b in ids:
                self.of[b] = cid

    def home_at(self, lon: float, lat: float, m: float = NEAR_M) -> str | None:
        """The home whose centre lies within `m` metres of the point, the nearest, or None."""
        if not len(self._xy):
            return None
        k = M_PER_DEG_LON * math.cos(math.radians(lat))
        d = np.hypot((self._xy[:, 0] - lon) * k, (self._xy[:, 1] - lat) * M_PER_DEG_LAT)
        i = int(np.argmin(d))
        return self._ids[i] if float(d[i]) <= m else None

    def homes_by_cell(self) -> dict[str, list[str]]:
        """Cell id -> its homes in the order a cell's answers are applied (the return path)."""
        return {cid: list(c.homes) for cid, c in self.cells.items()}


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def rule(visit: int, homes: int) -> str:
    """How a team picks `visit` of a cell's `homes` on the ground, from the cell's road side, a
    systematic draw from the middle of the first interval."""
    if visit <= 0:
        return ""
    if visit >= homes:
        return f"Visit every home in the cell ({homes})."
    step = homes // visit
    start = (step + 1) // 2
    if visit == 1:
        return (
            f"Visit 1 of the cell's {homes} homes: the {ordinal(start)} home met from the "
            "cell's road side."
        )
    return (
        f"Visit {visit} of the cell's {homes} homes: from the cell's road side, the "
        f"{ordinal(start)} home met, then every {ordinal(step)} after it."
    )
