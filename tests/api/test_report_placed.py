"""The report's productive-use map shows the businesses the study places apart from the ones found
on the map: a placed business is a proposal to check, never read as one that exists."""

from __future__ import annotations

from typing import Any

from gisele.api import report as rp
from tests.api.test_report import LAT0, LON0, run_data


def load(i: int, status: str, type_id: str, type_name: str) -> dict[str, Any]:
    return {
        "id": f"b:{i}",
        "lon": LON0 + 0.001 * i,
        "lat": LAT0 + 0.001 * i,
        "status": status,
        "type_id": type_id,
        "type_name": type_name,
        "rated_kw": 1.0,
        "daily_kwh_year1": 2.0,
        "three_phase": False,
    }


def section(loads: list[dict[str, Any]]) -> str:
    return "".join(rp.productive(rp.Doc(), run_data({"block4": {"loads": loads}})).body)


def test_placed_businesses_are_mapped_apart_from_the_found_ones() -> None:
    html = section(
        [
            load(1, "existing_untyped", "retail_shop", "Retail shop"),
            load(2, "candidate_v2", "carpentry", "Carpentry workshop"),
            load(3, "candidate_v2", "hammer_mill", "Hammer mill (maize, sorghum)"),
        ]
    )
    assert "Productive users found in the polygon, and the businesses the study places." in html
    assert "existing productive user (1)" in html
    assert "business the study places (2)" in html
    tip = "Carpentry workshop (P): 1 kW rated, 2 kWh a day in year 1 (D); placed by the study"
    assert tip in html


def test_a_run_with_only_found_businesses_reads_as_before() -> None:
    html = section([load(1, "existing", "retail_shop", "Retail shop")])
    assert "Productive users found in the polygon." in html
    assert "the businesses the study places" not in html
    assert "existing productive user (1)" in html


def test_a_run_with_only_placed_businesses_draws_no_empty_found_layer() -> None:
    html = section([load(2, "candidate_v2", "carpentry", "Carpentry workshop")])
    assert "business the study places (1)" in html
    assert "existing productive user (0)" not in html
