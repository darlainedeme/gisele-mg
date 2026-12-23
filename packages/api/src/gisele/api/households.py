"""Read-only views of block 3's stored synthetic household draws."""

from __future__ import annotations

import io
import json
from collections.abc import Callable, Collection
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

FILE = "households.parquet"
BASIS = (
    "Synthetic households at block 3's offer, one Monte Carlo draw at a time. "
    "Connection year: not individually drawn. Connected shares follow the stored "
    "adoption ramp; demand and energy bills include that share and the year's growth. "
    "Bills exclude connection payments. A draw's totals need not equal the separate P50 bands."
)
# with income feedback on the pages read the second pass, which keeps no record
FIRST_PASS = (
    "Income feedback is on: these are block 3's first-pass households, before the income "
    "pass, which keeps no household record. The Demand page's figures are the second pass's."
)
SORTS = frozenset(
    {"id", "type", "connection_year", "connected", "demand_kwh_month", "bill_usd_month"}
)


def write(records: dict[str, dict[str, Any]]) -> bytes:
    tables = []
    metadata = {}
    schema = pa.schema(
        [
            ("bundle", pa.string()),
            ("draw", pa.int32()),
            ("id", pa.string()),
            ("type", pa.string()),
            ("connected", pa.bool_()),
            ("profile", pa.int32()),
        ]
    )
    for bundle, record in sorted(records.items()):
        columns = record["columns"]
        tables.append(
            pa.table({"bundle": [bundle] * len(columns["draw"]), **columns}, schema=schema)
        )
        metadata[bundle] = record["metadata"]
    table = pa.concat_tables(tables) if tables else pa.Table.from_batches([], schema=schema)
    table = table.replace_schema_metadata({b"households": json.dumps(metadata).encode()})
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue()


def read(
    data: bytes, bundle: str, draw: int | None, year: int, *, ids: Collection[str] | None = None
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    source = pa.BufferReader(data)
    meta = json.loads(pq.read_schema(source).metadata[b"households"])
    if bundle not in meta:
        raise ValueError("no such household bundle")
    info = meta[bundle]
    selected = info["median_draw"] if draw is None else draw
    if not 0 <= selected < info["draws"] or not 1 <= year <= len(info["adoption"]):
        raise ValueError("household draw or year is out of range")
    filters: list[tuple[str, str, Any]] = [("bundle", "=", bundle), ("draw", "=", selected)]
    if ids:
        filters.append(("id", "in", list(ids)))
    rows = (
        pq.read_table(pa.BufferReader(data), filters=filters).to_pylist()
        if ids is None or ids
        else []
    )
    return rows_for_year(rows, info, year), {
        "bundle": bundle,
        "draw": selected,
        "median_draw": info["median_draw"],
        "draws": info["draws"],
        "year": year,
        "years": len(info["adoption"]),
        "basis": BASIS,
        "tariff_usd_kwh": info["tariff_usd_kwh"],
    }


def connected_at(row: dict[str, Any], info: dict[str, Any], year: int) -> float:
    """New share overrides retain the household's connection on both sides of year N."""
    profiles = info.get("connected_by_profile")
    return (
        float(profiles[row["profile"]][year - 1])
        if profiles is not None
        else (float(info["adoption"][year - 1]) if row["connected"] else 0.0)
    )


def rows_for_year(
    stored: list[dict[str, Any]], info: dict[str, Any], year: int
) -> list[dict[str, Any]]:
    rows = []
    for row in stored:
        profile = row["profile"]
        rows.append(
            {
                "id": row["id"],
                "type": row["type"],
                "connection_year": None,
                "connected": connected_at(row, info, year),
                "demand_kwh_month": info["demand_kwh_month"][profile][year - 1],
                "bill_usd_month": info["bill_usd_month"][profile][year - 1],
            }
        )
    return rows


def totals(rows: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "households": len(rows),
        **{
            key: sum(row[key] for row in rows)
            for key in ("connected", "demand_kwh_month", "bill_usd_month")
        },
    }


def watts(kind: str) -> float:
    """A service type's power in W ("100 W" is 100.0), so types order by size, not as text."""
    return float(kind.removesuffix(" W"))


def _sort_key(column: str) -> Callable[[dict[str, Any]], Any]:
    if column == "type":
        return lambda r: watts(r["type"])
    # gaps (None) gather at one end, never compared with a number
    return lambda r: (r[column] is None, r[column] if r[column] is not None else 0)


def page(
    data: bytes,
    bundle: str,
    draw: int | None,
    year: int,
    sort: str,
    descending: bool,
    offset: int,
    limit: int,
) -> dict[str, Any]:
    if sort not in SORTS:
        raise ValueError("no such household sort column")
    rows, info = read(data, bundle, draw, year)
    # Stable ids break ties, in either direction.
    rows.sort(key=lambda r: r["id"])
    if sort == "connection_year" and all(r["connection_year"] is None for r in rows):
        # The model draws no connection years, so this order would only pretend: the rows
        # stay in id order, and the answer names the order it applied.
        sort, descending = "id", False
    rows.sort(key=_sort_key(sort), reverse=descending)
    return {
        "status": "stored",
        **info,
        "sort": sort,
        "descending": descending,
        "rows": rows[offset : offset + limit],
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "totals": totals(rows),
    }


def aggregates(data: bytes, bundle: str) -> list[dict[str, Any]]:
    """Only group labels, counts and sums cross into shared reports, never row ids."""
    meta = json.loads(pq.read_schema(pa.BufferReader(data)).metadata[b"households"])
    if bundle not in meta:
        return []
    info = meta[bundle]
    stored = pq.read_table(
        pa.BufferReader(data),
        filters=[("bundle", "=", bundle), ("draw", "=", info["median_draw"])],
        columns=["type", "profile", "connected"],
    ).to_pylist()
    cells = []
    for year in range(1, len(info["adoption"]) + 1):
        for kind in sorted({row["type"] for row in stored}, key=watts):
            group = [row for row in stored if row["type"] == kind]
            cells.append(
                {
                    "type": kind,
                    "year": year,
                    "households": len(group),
                    "connected": sum(connected_at(r, info, year) for r in group),
                    "demand_kwh_month": sum(
                        info["demand_kwh_month"][r["profile"]][year - 1] for r in group
                    ),
                    "bill_usd_month": sum(
                        info["bill_usd_month"][r["profile"]][year - 1] for r in group
                    ),
                }
            )
    return cells
