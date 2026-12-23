"""Tests of report lengths."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from gisele.api import report as rp


def v(x: float, unit: str = "m") -> dict[str, Any]:
    return {"value": x, "unit": unit, "tag": "default", "status": "computed"}


MILLBROOK = {
    "cable_m": {"ABC 4x16": v(18485.38), "ABC 4x35": v(5039.42)},
    "mv_cable_m": {"ACSR 25 Gopher": v(7113.21)},
    "lengths": {"cable_total_m": v(23525.0)},
    "bill": {"service_drops": v(1665, "drops")},
}


def test_the_lengths_are_block_7s_in_the_network_pages_words() -> None:
    assert rp.cable_rows(MILLBROOK) == [
        ("LV cable: Aerial bundled cable 4 × 16 mm²", "18,485.4 m"),
        ("LV cable: Aerial bundled cable 4 × 35 mm²", "5,039.4 m"),
        ("MV cable: Aluminium conductor, steel reinforced 25 Gopher", "7,113.2 m"),
        ("Total LV cable, per circuit", "23,525 m"),
        ("Service drops", "1,665"),
    ]
    # the page's own names (`cableName` in networkDisplay.ts)
    assert rp.cable_name("ABC 4x70") == "Aerial bundled cable 4 × 70 mm²"
    assert rp.cable_name("ACSR 50 Rabbit") == "Aluminium conductor, steel reinforced 50 Rabbit"
    # a run that stores no lengths prints none, never a measured one
    assert rp.cable_rows({}) == []


def test_the_report_never_measures_a_drawn_line() -> None:
    # a length is read from block 7's stored network, never scaled off a drawn geometry
    source = Path(rp.__file__).read_text(encoding="utf-8")
    assert "affinity.scale" not in source and ".length for g in" not in source
    assert "rows = cable_rows(b7)" in source


def plan(days: Any, team: Any, tag: str = "default") -> dict[str, Any]:
    return {
        "parameters": {
            "days": {"value": days, "tag": tag, "unit": "days"},
            "team": {"value": team, "tag": tag, "unit": "people"},
        }
    }


def test_the_field_plans_days_and_team_are_the_plans_own() -> None:
    assert rp.days_and_team(plan(5, 4)) == (
        "at the default of 5 days and a team of 4, not yet set for this study"
    )
    assert rp.days_and_team(plan(7, 3, "user")) == "at 7 days and a team of 3"
    assert "five days" not in rp.days_and_team(plan(5, 4))
    assert rp.days_and_team({}) == "at the days and team the plan does not record"
