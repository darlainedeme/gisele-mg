"""uv run python scripts/placeholder_register.py           # write both files
    uv run python scripts/placeholder_register.py --check   # fail if either is out of date

Offline: it reads the package's own tables, no bucket, no network. The tests run the
check (tests/api/test_register.py), so a change that adds or edits a parameter writes both files
again.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from gisele.api import register as reg

ROOT = Path(__file__).resolve().parents[1]
CSV_PATH = ROOT / "docs" / "parameters.csv"
PAGE_PATH = ROOT / "docs" / "parameters.md"
BASIS_CHARS = 160


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= BASIS_CHARS else text[: BASIS_CHARS - 1].rstrip() + "…"


def page(table: list[dict[str, str]]) -> str:
    """The register's page under Methods: what it is, the counts, the country table's
    missing cells, and every placeholder with the start of its basis (the CSV has all)."""
    status = Counter(r["status"] for r in table)
    countries = sorted({r["country"] for r in table if r["country"] != "all"})
    lines = [
        "# Parameters",
        "",
        "Every parameter a study reads, with its value, unit, tag and basis. A value with no good "
        "source yet is a placeholder: it is tagged default (D), its basis says so, and it is "
        "listed at the end of this page. Replace it with a sourced value before you rely on it.",
        "",
        "**Generated, never edited by hand.** `scripts/placeholder_register.py` writes this page "
        "and `parameters.csv` from the parameter tables: the Assumptions drawer's rows "
        "(`gisele.api.assumptions.table`) for a run with no edits, once per country of the "
        "country table. A row the same in every country is listed once, as `all`. A test fails "
        "when either file is out of date, so a change that adds a parameter adds its row. The "
        "prefixes `ws02.` to `ws10.` in some keys are part of the input names.",
        "",
        "**The CSV's columns:** key, country, value, unit, tag, status, basis, source, page "
        "(where it shows) and used_in (the steps whose cache key reads it, from the run's "
        "declared graph). The run's own settings and the supply settings are choices of the "
        "run, not parameters of a method, and are left out. Find sites' screening parameters "
        "(`gisele.core.screen`), which no run reads, are listed too, under `find_sites.`; so "
        "are productive use v2's suitability weights and criteria, under "
        "`productive_v2.`, one row per weight and one per criterion with its scoring rule. "
        "A v2 row whose quality is ASSUMPTION is tagged default and counts as a placeholder; "
        "any other quality is tagged proxy, as the run tags it.",
        "",
        "**Status**, read from what each row's basis and source already say:",
        "- `placeholder`: its basis or source says it is one;",
        "- `missing`: the country table has no value for that country (the run falls back);",
        "- `to check`: a default with no source named and not marked a placeholder;",
        "- `sourced`: it names a published source or comes from a sourced table.",
        "",
        f"**{len(table)} rows**: {status['placeholder']} placeholder, {status['missing']} "
        f"missing, {status['to check']} to check, {status['sourced']} sourced. Countries: "
        f"{', '.join(countries)}.",
        "",
        "## By block",
        "",
        "| Prefix | Placeholder | Missing | To check | Sourced |",
        "|---|---:|---:|---:|---:|",
    ]
    for prefix, by in reg.counts(table).items():
        lines.append(
            f"| `{prefix}` | {by['placeholder']} | {by['missing']} | {by['to check']} | "
            f"{by['sourced']} |"
        )
    missing = [r for r in table if r["status"] == "missing"]
    fields = sorted({r["key"] for r in missing})
    lines += [
        "",
        "## The country table's missing cells",
        "",
        "Each ✗ is a column the country table has no value for in that country.",
        "",
        "| Column | " + " | ".join(countries) + " |",
        "|---|" + "---|" * len(countries),
    ]
    gaps = {(r["key"], r["country"]) for r in missing}
    for key in fields:
        every = (key, "all") in gaps
        marks = ["✗" if every or (key, c) in gaps else "" for c in countries]
        lines.append(f"| `{key}` | " + " | ".join(marks) + " |")
    lines += [
        "",
        "## Every placeholder",
        "",
        f"The basis is cut at {BASIS_CHARS} characters here; the CSV keeps it whole.",
        "",
        "| Key | Country | Value | Unit | Page | Basis |",
        "|---|---|---|---|---|---|",
    ]
    for r in table:
        if r["status"] != "placeholder":
            continue
        value = _short(r["value"]) if len(r["value"]) > 40 else r["value"]
        lines.append(
            f"| `{r['key']}` | {r['country']} | {_cell(value)} | {_cell(r['unit'])} | "
            f"{r['page']} | {_cell(_short(r['basis']))} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail if a file is out of date")
    args = ap.parse_args(argv)
    table = reg.rows()
    want = {CSV_PATH: reg.to_csv(table), PAGE_PATH: page(table)}
    if args.check:
        stale = [p for p, text in want.items() if not p.exists() or p.read_text() != text]
        for p in stale:
            print(f"out of date: {p.relative_to(ROOT)} (run scripts/placeholder_register.py)")
        return 1 if stale else 0
    for p, text in want.items():
        p.write_text(text)
        print(f"wrote {p.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
