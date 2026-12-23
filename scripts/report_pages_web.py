"""Writes the web's list of the report's pages (`packages/web/src/content/reportPages.ts`) from
the server's own (`report_v8`), so the Report page's contents and the
report cannot drift.

Each edition: its main pages in v8's order (the reading guide is the list itself, so it is
left out), then one line for each annex family, at its first page. A title that states one
site's finding reads neutral, as the report does for a run whose figures differ.

    uv run python scripts/report_pages_web.py          # write it
    uv run python scripts/report_pages_web.py --check  # exit 1 if it differs
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "packages" / "web" / "src" / "content" / "reportPages.ts"
# the decision page's title is the run's own (the report states v8's finding only where the
# stored figures hold it), so the list names the page by its section
DECISION = "The decision"


def pages() -> dict[str, list[list[str]]]:
    from gisele.api import report as rp
    from gisele.api import report_v8 as v8

    out: dict[str, list[list[str]]] = {}
    for lens in v8.EDITIONS:
        rows: list[list[str]] = []
        families: set[str] = set()
        for key, section, title, annex in v8.order(lens):
            if key == "guide":
                continue
            if not annex:
                shown = DECISION if key == "decision" else v8.NEUTRAL_TITLES.get(key, title)
                rows.append([rp.page_id(key), shown])
                continue
            m = re.match(r"Annex (\d+)", title)
            family = m[1] if m else title
            if family not in families:
                families.add(family)
                rows.append([rp.page_id(key), f"Annex {family}: {section}"])
        out[lens] = rows
    return out


def text() -> str:
    body = json.dumps(pages(), indent=2, ensure_ascii=False)
    return (
        "// The report's pages for each edition, as the server orders them: written by\n"
        "// scripts/report_pages_web.py, never by hand.\n"
        f"export const REPORT_PAGES = {body} as const;\n"
    )


def main(argv: list[str]) -> int:
    sys.path.insert(0, str(ROOT))
    want = text()
    if "--check" in argv:
        return 0 if OUT.read_text(encoding="utf-8") == want else 1
    OUT.write_text(want, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
