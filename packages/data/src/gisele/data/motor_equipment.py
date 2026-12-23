"""List prices of the equipment that fixes a motor's start: soft starters, drives with a
single-phase input and three-phase motors, one row a listed unit in `tables/motor_equipment_v1.csv`,
with its source, stock number, page and date.

- Every price is equipment only, excluding VAT, in the currency it was listed in, at the European
  Central Bank's rate of the row's date. Installation, freight, duty and VAT are block 8's.
- Of the units listed for one size, the cheapest is the central price and the dearest the
  sensitivity. Between sizes a machine takes the next listed size up, never a price a kW.
- `reference` is a published list price. A row with the status "search price" was read from a
  search engine's copy, not from the page, and says so.
"""

from __future__ import annotations

import csv
import functools
from pathlib import Path

from gisele.core.block7.starters import Equipment

TABLE = "motor_equipment_v1.csv"


@functools.lru_cache(maxsize=1)
def load() -> tuple[Equipment, ...]:
    """The central unit of each kind and size, with its sensitivity, smallest first."""
    path = Path(__file__).parent / "tables" / TABLE
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    out: dict[tuple[str, float], list[tuple[float, dict[str, str]]]] = {}
    for r in rows:
        usd = float(r["price"]) * float(r["usd_per_unit"])
        out.setdefault((r["kind"], float(r["rated_kw"])), []).append((usd, r))
    found = []
    for (kind, kw), units in sorted(out.items()):
        units.sort(key=lambda x: x[0])
        usd, r = units[0]
        tag = (
            "reference"
            if r["status"] == "listed"
            else "reference, search price, not confirmed on the page"
        )
        found.append(
            Equipment(
                kind=kind,
                kw=kw,
                usd=round(usd, 2),
                usd_high=round(units[-1][0], 2),
                max_a=float(r["max_current_a"]) if r["max_current_a"] else None,
                tag=tag,
                note=f"{r['item']}, {r['currency']} {float(r['price']):,.2f}, {r['source']} "
                f"{r['stock_no']}{', ' + r['url'] if r['url'] else ''}, {r['price_date']}; "
                f"{r['note']}; {r['currency']} at USD {r['usd_per_unit']} ({r['rate_source']}, "
                f"{r['rate_date']})",
            )
        )
    return tuple(found)
