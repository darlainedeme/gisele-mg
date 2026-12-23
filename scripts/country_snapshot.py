"""uv run python scripts/country_snapshot.py ROWS.csv [--check]

Build the packaged country snapshot from a file of sourced rows with the columns below. It
keeps, unchanged, the rows the tab shows: electricity access and population for each of the seven
countries and Mozambique's 11 provinces, and each country's electricity regulator (and Zanzibar's
beside Tanzania's). Tariff and mini-grid rows are left out: the tab reads those from the country
table's own columns. Each row keeps its source, year, period, URL, locator and notes, so block 1
shows every figure with its own citation. With `--check` it writes nothing and fails if the
packaged table differs from what it would write.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TABLES = ROOT / "packages" / "data" / "src" / "gisele" / "data" / "tables"
TARGET = TABLES / "country_snapshot_v0.csv"

COLUMNS = (
    "iso3",
    "geo_level",
    "area_id",
    "area",
    "residence",
    "metric",
    "variant",
    "value",
    "unit",
    "year",
    "period",
    "status",
    "display_role",
    "source",
    "source_url",
    "source_locator",
    "crosscheck_url",
    "notes",
)


def kept(row: dict[str, str]) -> bool:
    """A row the tab shows: access and population at every level, the regulator by country."""
    if row["metric"] in ("electricity_access", "population"):
        return True
    return row["metric"] == "electricity_regulator" and row["geo_level"] == "country"


def build(text: str) -> str:
    rows = [r for r in csv.DictReader(io.StringIO(text)) if kept(r)]
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({c: r[c] for c in COLUMNS})
    return out.getvalue()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if the packaged table differs")
    ap.add_argument("rows", type=Path, help="the file of sourced rows")
    args = ap.parse_args()
    body = build(args.rows.read_text("utf-8"))
    if args.check:
        if TARGET.read_text("utf-8") != body:
            sys.exit(f"{TARGET.relative_to(ROOT)} differs from {args.rows}")
        print("country snapshot table matches the file")
        return
    TARGET.write_text(body, "utf-8")
    n = body.count("\n") - 1
    print(f"wrote {TARGET.relative_to(ROOT)}: {n} rows")


if __name__ == "__main__":
    main()
