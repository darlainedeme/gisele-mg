"""The unit-cost catalogue as typed rows (blocks 6 and 8).

The catalogue is a CSV with one row per item: id, category, item, unit, where it
is bought (imported or local), a low, central and high value, a status, the
source to check and notes. Lifetime rows for batteries read "10 or 4500", years
or cycles whichever comes first. Every row is a placeholder tagged default until
its source is compiled; a user edit (`catalogue.<id>`) replaces the central value
and is tagged user, or measured when marked as a quote.
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Literal

from gisele.core.types import Tag, Value

Case = Literal["low", "central", "high"]
CASES: tuple[Case, ...] = ("low", "central", "high")
CATALOGUE_MODES = ("current_v5_0147", "revised_recalibrated", "revised_uncalibrated")
# 06's sourced lines at the re-solved factor by default, v5's placeholders at 0.147 the named legacy
# alternative
DEFAULT_CATALOGUE_MODE = "revised_recalibrated"
V5_CATALOGUE_MODE = "current_v5_0147"


@dataclass(frozen=True)
class CostRow:
    id: str
    category: str
    item: str
    unit: str
    bought: str
    low: float
    central: float
    high: float
    status: str
    source: str
    notes: str
    cycles: tuple[float, float, float] | None = None  # "years or cycles" rows
    tag: Tag = Tag.DEFAULT
    edit_note: str | None = None
    product_facts: Mapping[str, Any] | None = None
    # the user's flip of `bought` (`catalogue.<id>.bought`), with the default
    bought_edit: str | None = None

    def value(self, case: Case = "central") -> float:
        return float(getattr(self, case))

    def cycles_value(self, case: Case = "central") -> float | None:
        if self.cycles is None:
            return None
        return self.cycles[CASES.index(case)]

    def as_value(
        self, case: Case = "central", scale: float = 1.0, unit: str | None = None
    ) -> Value:
        note = f"{self.item}; {self.status}, source to check: {self.source}"
        if self.edit_note:
            note = f"{self.edit_note}; {note}"
        return Value(
            value=round(self.value(case) * scale, 9),
            unit=unit or self.unit,
            tag=self.tag,
            sources=("cost-catalogue",),
            note=note,
        )


def _split(text: str) -> tuple[float, float | None]:
    """'10 or 4500' -> (10, 4500); '300' -> (300, None)."""
    parts = [p.strip() for p in text.split(" or ")]
    first = float(parts[0])
    return first, float(parts[1]) if len(parts) > 1 else None


def parse_catalogue(text: str) -> dict[str, CostRow]:
    rows: dict[str, CostRow] = {}
    for r in csv.DictReader(io.StringIO(text)):
        vals = [_split(r[c]) for c in CASES]
        cycles = (
            (vals[0][1], vals[1][1], vals[2][1]) if all(v[1] is not None for v in vals) else None
        )
        rows[r["id"]] = CostRow(
            id=r["id"],
            category=r["category"],
            item=r["item"],
            unit=r["unit"],
            bought=r["bought"],
            low=vals[0][0],
            central=vals[1][0],
            high=vals[2][0],
            status=r["status"],
            source=r["source_to_check"],
            notes=r.get("notes") or "",
            cycles=cycles,  # type: ignore[arg-type]
            product_facts=json.loads(r["product_facts"]) if r.get("product_facts") else None,
        )
    return rows


def apply_mode(rows: Mapping[str, CostRow], mode: str, revised_text: str) -> dict[str, CostRow]:
    """06's sourced central values with 06's own low and high (its planning spreads), so no revised
    line draws from a v5 band end."""
    if mode not in CATALOGUE_MODES:
        raise ValueError(f"unknown catalogue mode {mode!r}")
    out = dict(rows)
    if mode == V5_CATALOGUE_MODE:
        return out
    for r in csv.DictReader(io.StringIO(revised_text)):
        rid = r["id"]
        if rid not in out:
            raise ValueError(f"the catalogue has no line {rid!r}")
        out[rid] = replace(
            out[rid],
            low=float(r["low"]),
            central=float(r["central"]),
            high=float(r["high"]),
            status="sourced",
            source=f"{r['source']}; {r['basis']}; {r['currency_year']}",
            tag=Tag.DEFAULT,
            edit_note=None,
        )
    return out


# what `catalogue.<id>.bought` takes
BOUGHT_EDITS = ("imported", "local")


def apply_edits(
    rows: Mapping[str, CostRow], overrides: Mapping[str, Any] | None, prefix: str = "catalogue"
) -> dict[str, CostRow]:
    """The user's edits of the central values: `catalogue.<id>` -> a value, or
    {"value": v, "measured": true, "note": "..."} for a quote (tagged measured)."""
    out = dict(rows)
    for key, raw in (overrides or {}).items():
        block, _, rid = key.partition(".")
        line, _, field_ = rid.partition(".")
        if block == prefix and field_ == "bought" and line in out:
            # a line flipped imported or local: its duty follows the flag
            flip = raw.get("value") if isinstance(raw, Mapping) else raw
            if str(flip) in BOUGHT_EDITS and str(flip) != rows[line].bought:
                old = out[line]
                out[line] = replace(
                    old,
                    bought=str(flip),
                    bought_edit=f"set by the user to {flip}; the catalogue's {old.bought}",
                )
            continue
        if block != prefix or rid not in out:
            continue
        value, measured, note = raw, False, None
        if isinstance(raw, Mapping) and "value" in raw:
            value, measured, note = raw["value"], bool(raw.get("measured")), raw.get("note")
        old = out[rid]
        what = "a quote or survey figure" if measured else "a what-if"
        text = f"entered by the user as {what}" + (f" ({note})" if note else "")
        out[rid] = replace(
            old,
            central=float(value),
            tag=Tag.MEASURED if measured else Tag.USER,
            edit_note=f"{text}; default {old.central:g}",
        )
    return out


QUOTE_COLUMNS = ("line_id", "value", "unit", "currency", "supplier")


def parse_quotes(
    text: str,
    rows: Mapping[str, CostRow],
    currency: str | None = None,
    fx_per_usd: float | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """A file of local quotes (line id, value, unit, currency, supplier) as catalogue edits the user
    vouches for, tagged measured.

    A value in the country's currency is converted to USD at the country table's rate
    and the note keeps the figure as quoted. A line the catalogue does not have, a unit
    that is not the row's (with USD in place of the currency) or a currency other than
    USD and the country's is refused with the file's line number; the rest still load.
    """
    edits: dict[str, Any] = {}
    errors: list[str] = []
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    missing = [c for c in QUOTE_COLUMNS if c not in (reader.fieldnames or [])]
    if missing:
        return {}, [f"the file needs the columns {', '.join(QUOTE_COLUMNS)}; missing {missing}"]
    for n, r in enumerate(reader, start=2):
        rid = (r["line_id"] or "").strip()
        unit = (r["unit"] or "").strip()
        cur = (r["currency"] or "").strip().upper() or "USD"
        supplier = (r["supplier"] or "").strip() or "no supplier named"
        if rid not in rows:
            errors.append(f"line {n}: the catalogue has no line {rid!r}")
            continue
        try:
            value = float(r["value"])
        except (TypeError, ValueError):
            errors.append(f"line {n}: {r['value']!r} is not a number")
            continue
        if value < 0 or value != value:
            errors.append(f"line {n}: a quote cannot be negative")
            continue
        expected = rows[rid].unit
        shown = unit.replace(cur, "USD", 1) if cur != "USD" else unit
        if shown != expected:
            errors.append(f"line {n}: {rid} is priced in {expected!r}, the quote in {unit!r}")
            continue
        if cur == "USD" or "USD" not in expected:
            usd, how = value, f"{value:g} {unit}"
        elif currency and cur == currency.upper() and fx_per_usd:
            usd = value / fx_per_usd
            how = f"{value:g} {unit}, at {cur} {fx_per_usd:g} per USD (country table)"
        else:
            errors.append(f"line {n}: {cur} is neither USD nor the country's currency")
            continue
        edits[f"catalogue.{rid}"] = {
            "value": round(usd, 9),
            "measured": True,
            "note": f"quote from {supplier}: {how}",
        }
    return edits, errors
