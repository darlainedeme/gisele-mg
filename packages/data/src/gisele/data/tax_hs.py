"""Tax and duty by HS code, on tagged placeholders.

Two small tables shipped in the package:
- `hs_codes_v0.csv`: each catalogue line's HS 2022 subheading, by the line's main good, a
  placeholder (D) until it is checked against the GOGLA Off-Grid VAT and Duty Tracker and the
  country's tariff schedule. Composite installed lines (an MV line with its poles), services
  and the solar home system kits have none: they pay the country's flat rates.
- `tax_hs_v0.csv`: a country's own rows by HS code, the import duty and VAT on that heading and
  whether it is exempt.

A line whose HS code has a row for the country pays that row's rates (a blank rate is the
country's flat one); every other line pays the country table's flat VAT and duty, as before.
So a country with no rows is taxed at the country table's rates, and its runs keep their keys: the
two tables enter a run's key only for a country that has rows (`digest_rows`).
"""

from __future__ import annotations

import csv
import io
from typing import Any

from gisele.data.adapters import TableAdapter

HS_CODES = TableAdapter("hs-codes", "v0", "hs_codes_v0.csv")
TAX_HS = TableAdapter("tax-hs", "v0", "tax_hs_v0.csv")


def _rows(table: TableAdapter) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(table.package_text())))


def hs_of(rows: list[dict[str, str]] | None = None) -> dict[str, dict[str, str]]:
    """Catalogue line -> its HS row (code, description, note)."""
    return {r["line"]: r for r in (rows if rows is not None else _rows(HS_CODES))}


def country_rows(
    iso3: str | None, rows: list[dict[str, str]] | None = None
) -> dict[str, dict[str, str]]:
    """The country's own rows, by HS code."""
    want = (iso3 or "").upper()
    return {
        r["hs_code"]: r
        for r in (rows if rows is not None else _rows(TAX_HS))
        if (r.get("iso3") or "").upper() == want
    }


def _rate(raw: str | None) -> float | None:
    return None if raw in (None, "") else float(str(raw))


def line_taxes(
    iso3: str | None,
    hs_rows: list[dict[str, str]] | None = None,
    tax_rows: list[dict[str, str]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Each catalogue line whose HS code has a row for the country: its rates and basis."""
    mine = country_rows(iso3, tax_rows)
    if not mine:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for line, hs in hs_of(hs_rows).items():
        row = mine.get(hs["hs_code"])
        if row is None:
            continue
        out[line] = {
            "hs_code": hs["hs_code"],
            "duty": _rate(row.get("import_duty_rate")),
            "vat": _rate(row.get("vat_rate")),
            "exempt": str(row.get("exempt") or "").strip().lower() in ("true", "yes", "1"),
            "basis": f"HS {hs['hs_code']} ({hs['hs_description']}): {row.get('note') or ''}"
            f"; the line's code: {hs['note']}",
        }
    return out


def digest_rows(iso3: str | None) -> list[tuple[str, str, str, str]]:
    """The two tables' versions for a run's key, only where the country has rows, so a
    country with none keeps its key."""
    if not country_rows(iso3):
        return []
    return [(t.id, t.version, "package", "") for t in (HS_CODES, TAX_HS)]
