"""uv run python scripts/data_sources.py           # write docs/data-sources.md
    uv run python scripts/data_sources.py --check   # fail if it is out of date

Prints the dataset registry (`gisele.data.sources`) as a page: what each dataset is, how the tool
gets it, its licence and the attribution to show with it. Offline.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from gisele.data.sources import SOURCES, Source

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "data-sources.md"
OWN = ("gisele-", "productive-", "country-table", "cost-catalogue", "tile-households", "ntl-join")
HOW = {
    "mirror": "prepared copy",
    "cloud": "read from the provider's own files",
    "api": "asked from the provider's service",
    "precompute": "worked out once per country",
}

HEAD = """# Data sources

Printed from `packages/data/src/gisele/data/sources.py` by `scripts/data_sources.py`. Edit the
registry, not this page. The full notices are in [NOTICE](../NOTICE).

"Prepared copy" means the tool reads a copy cut to the country and kept in object storage. Those
copies have no public address yet. The version a study read is in its report, Annex B.

HydroRIVERS may be used inside the tool but never handed out as data on its own. The Relative
Wealth Index is for non-commercial use, and so is what a study derives from it. MapSPAM and
OpenCelliD are share-alike.
"""


def _cell(text: str) -> str:
    return " ".join(str(text).split()).replace("|", "\\|")


def _table(rows: list[Source]) -> str:
    out = ["| Dataset | How it's read | Licence | Attribution |", "|---|---|---|---|"]
    for s in rows:
        title = f"[{_cell(s.title)}]({s.homepage})" if s.homepage else _cell(s.title)
        how = HOW.get(str(getattr(s.mode, "value", s.mode)), str(s.mode))
        out.append(f"| {title} | {how} | {_cell(s.licence)} | {_cell(s.attribution)} |")
    return "\n".join(out) + "\n"


def page() -> str:
    seen: set[str] = set()
    ours: list[Source] = []
    others: list[Source] = []
    for key, s in SOURCES.items():
        if s.title in seen:
            continue
        seen.add(s.title)
        (ours if key.startswith(OWN) else others).append(s)
    return (
        f"{HEAD}\n## From others\n\n{_table(others)}\n## Made by this project\n\n"
        f"Tables built from the sources above, by scripts in this repository.\n\n{_table(ours)}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    text = page()
    if parser.parse_args().check:
        if not PAGE.exists() or PAGE.read_text(encoding="utf-8") != text:
            print("docs/data-sources.md is out of date: run scripts/data_sources.py")
            return 1
        return 0
    PAGE.write_text(text, encoding="utf-8")
    print(f"docs/data-sources.md: {text.count(chr(10))} lines")
    return 0


if __name__ == "__main__":
    sys.exit(main())
