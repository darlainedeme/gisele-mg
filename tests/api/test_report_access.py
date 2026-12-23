"""The report's headline cost table carries the access track from the nearest mapped road to the
power-house plot: its cost and length when block 8 prices it, why not when it does not, and nothing
on a run saved before the track was priced."""

from __future__ import annotations

import copy
from typing import Any

from gisele.api import report as rp
from tests.api.test_report_fixed_point import run_data, text_of, village

LINE = {
    "line": "civil_works",
    "group": "site",
    "item": "Civil works on the plot",
    "quantity": 1.0,
    "unit": "site",
    "amount_usd": {"value": 8000.0},
}
TRACK = {
    "line": "access_track",
    "group": "site",
    "item": "Access track from the nearest mapped road to the plot",
    "quantity": 1.5,
    "unit": "km",
    "amount_usd": {"value": 28632.0},
}


def _costs(lines: list[dict[str, Any]], notes: list[str] | None = None) -> str:
    outs = copy.deepcopy(village())
    for lens in ("planner", "investor"):
        outs[f"block8@{lens}"]["capex_lines"] = lines
        outs[f"block8@{lens}"]["notes"] = notes or []
    _, page = rp.build(run_data(outs))
    return text_of(page, "costs")


def test_a_priced_track_shows_its_cost_and_length() -> None:
    text = _costs([LINE, TRACK])
    assert f"{rp.ACCESS_ROW} USD 28,632 (1.50 km)" in text


def test_a_track_not_priced_says_why() -> None:
    note = "no mapped road within 5 km: access not priced"
    text = _costs([LINE], [f"{rp.UNPRICED_TRACK}{note}", "other note"])
    assert f"{rp.ACCESS_ROW} not priced: {note}" in text


def test_a_run_saved_before_the_track_has_no_row() -> None:
    assert rp.ACCESS_ROW not in _costs([LINE])
