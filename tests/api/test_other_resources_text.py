"""The page's "Other resources" table quotes the wind reading's defaults when the switch was off and
the run carries none (packages/web/src/pages/otherResources.tsx): they must be block 5's own."""

from __future__ import annotations

import re
from pathlib import Path

from gisele.core.block5.wind import PARAMS

TSX = Path(__file__).resolve().parents[2] / "packages/web/src/pages/otherResources.tsx"


def test_the_page_quotes_block_5_s_towers_and_entry_rule() -> None:
    src = TSX.read_text(encoding="utf-8")
    towers = re.search(r"export const WIND_TOWERS_M = \[([\d, .]+)\];", src)
    entry = re.search(r"export const WIND_ENTRY_MS = ([\d.]+);", src)
    assert towers and entry
    assert [float(x) for x in towers.group(1).split(",")] == [
        float(PARAMS[k].value) for k in ("wind_hub_5kw_m", "wind_hub_20kw_m", "wind_hub_50kw_m")
    ]
    assert float(entry.group(1)) == float(PARAMS["wind_entry_ms"].value)
