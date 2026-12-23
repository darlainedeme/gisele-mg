"""Block 10's `existing_minigrid` row.

- an overlap of the site's customer area with a listed system's service area reads
  "review", a referral for a person to check, never a severity; where a list draws no
  service area, a listed system's mapped point inside the site is the overlap;
- the point distance to the nearest listed system is context only, with its method and the
  list's date, and no distance makes the row low or medium;
- no overlap in a dated list is not clearance: "No match in the available dated list;
  coverage incomplete", not assessed, never green;
- no list: "Mini-grid overlap not assessed: no verified inventory and service-area coverage
  for this country and date. Nearby projects may exist.", the distance unknown;
- a list that cannot be read: "Assessment unavailable because the source could not be
  retrieved".

No study number moves.
"""

from __future__ import annotations

from gisele.core.block10 import register as rg
from gisele.core.block11 import plan as fp
from tests.core.test_block10 import inputs, rows

NEAR = {
    "minigrid_km": 3.6,
    "minigrid_name": "Vila Nova",
    "minigrid_operator": "FUNAE",
    "minigrid_status": "existing",
    "minigrid_overlap": None,
    "minigrid_inside": False,
    "minigrid_coverage": "points",
    "minigrid_sources": ["minigrids@v1-test"],
    "minigrid_source_note": "test-list, 2026-10-20",
}
NO_LIST = (
    "Mini-grid overlap not assessed: no verified inventory and service-area coverage for this "
    "country and date. Nearby projects may exist."
)
PARTIAL = "No match in the available dated list; coverage incomplete"
FAILED = "Assessment unavailable because the source could not be retrieved"


def row(**kw: object) -> rg.RiskRow:
    return rows(rg.build_register(inputs(**kw)))["existing_minigrid"]


def test_the_code_version_and_the_level() -> None:
    assert rg.CODE_VERSION == "block10/8"  # 8: missing data not read as safe
    assert "review" in rg.ORDER and rg.ORDER["field"] < rg.ORDER["review"] < rg.ORDER["medium"]


def test_a_listed_system_near_the_site_is_not_cleared_and_not_a_severity() -> None:
    r = row(**NEAR)
    assert r.level == "not_assessed" and r.category == "spatial" and r.item == "Existing mini-grid"
    assert r.evidence.startswith(PARTIAL)
    # the distance is context, with its method and the list's date
    assert "Vila Nova" in r.evidence and "3.6 km" in r.evidence
    assert "test-list, 2026-10-20" in r.evidence and "context only" in r.evidence
    assert "placeholder" not in r.evidence and "10 km" not in r.evidence
    assert r.sources == ["minigrids@v1-test"]
    assert r.measure == {"minigrid_km": 3.6, "overlap": None, "inside": False}
    assert r.send_to_field
    assert "regulator" in r.field_check


def test_no_distance_moves_the_level() -> None:
    for km in (0.4, 3.6, 10.0, 25.0, 140.0):
        assert row(**{**NEAR, "minigrid_km": km}).level == "not_assessed", km
    edited = rg.build_register(inputs(**NEAR, assumptions={"block10.minigrid_near_km": 2.0}))
    assert rows(edited)["existing_minigrid"].level == "not_assessed"


def test_an_overlapping_service_area_is_review() -> None:
    r = row(**{**NEAR, "minigrid_overlap": True, "minigrid_coverage": "areas"})
    assert r.level == "review"
    assert "service area overlaps the site's customer area" in r.evidence
    assert "not a severity" in r.evidence and "3.6 km" in r.evidence
    assert r.field_check.startswith("Visit the mini-grid operator (FUNAE)")
    assert "licence" in r.field_check


def test_a_point_inside_the_site_is_review_where_the_list_draws_no_area() -> None:
    r = row(**{**NEAR, "minigrid_km": 0.0, "minigrid_inside": True})
    assert r.level == "review"
    assert "mapped point lies inside the site's customer area" in r.evidence
    assert "draws no service area" in r.evidence


def test_a_list_with_areas_and_no_overlap_is_not_clearance() -> None:
    r = row(**{**NEAR, "minigrid_overlap": False, "minigrid_coverage": "areas"})
    assert r.level == "not_assessed" and r.evidence.startswith(PARTIAL)


def test_no_list_reads_the_fixed_sentence_and_the_distance_stays_unknown() -> None:
    r = row(minigrid_note="no mini-grid list for MOZ")
    assert r.level == "not_assessed" and r.evidence == NO_LIST
    assert r.value_tag is None and r.measure["minigrid_km"] is None
    assert r.field_check == "Ask locally whether any mini-grid serves or plans to serve the site"
    # the default inputs (no mini-grid layer read at all) read the same
    assert row().evidence == NO_LIST


def test_a_failed_read_says_so_and_is_not_green() -> None:
    r = row(minigrid_coverage="failed", minigrid_note="the list could not be read")
    assert r.level == "not_assessed" and r.evidence.startswith(FAILED)
    assert r.measure["minigrid_km"] is None


def test_the_status_is_kept_and_an_unknown_one_stays_unknown() -> None:
    dev = row(**{**NEAR, "minigrid_status": "under_development"})
    assert "under development" in dev.evidence
    unknown = row(**{**NEAR, "minigrid_status": None})
    assert "status unknown" in unknown.evidence


def test_review_raises_no_screening_category() -> None:
    """A referral is not a severity: the review row flags no standard and moves no framework
    category, which follow the high and medium rows only."""
    base = rg.build_register(inputs(**NEAR))
    review = rg.build_register(
        inputs(**{**NEAR, "minigrid_overlap": True, "minigrid_coverage": "areas"})
    )
    assert review.screen.level == base.screen.level
    assert review.screen.frameworks["ifc"].category == base.screen.frameworks["ifc"].category


def test_the_field_plan_carries_the_review() -> None:
    reg = rg.build_register(
        inputs(**{**NEAR, "minigrid_overlap": True, "minigrid_coverage": "areas"})
    )
    risks = [r.model_dump() for r in reg.rows]
    titles = [it.title for it in fp.risk_items(fp.FieldPlanInputs("s", {}, 1.0, risks=risks))]
    assert "Existing mini-grid (review from the desk)" in titles
    assert fp.RISK_ORDER["review"] == rg.ORDER["review"]
