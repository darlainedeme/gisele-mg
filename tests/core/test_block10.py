"""Block 10, the risk register and the E&S screen: the tests the core runs alone."""

from __future__ import annotations

from typing import Any

import pytest

from gisele.core.block10 import register as rg
from gisele.core.block11 import plan as fp

MOZ_EIA = {"framework": "Decreto 54/2015", "categories": "A+,A,B,C", "source": "Decreto 54/2015"}


def inputs(**kw: Any) -> rg.RiskInputs:
    base: dict[str, Any] = {
        "site_id": "s",
        "country": "MOZ",
        "network_m": 1000.0,
        "flood_available": True,
        "plot_flood_m": 0.0,
        "network_flood_share": 0.0,
        "road_flood_share": 0.0,
        "cyclone_available": True,
        "conflict_available": True,
        "events": {10: 0, 25: 0, 50: 0},
        "plot_slope_pct": 1.0,
        "plot_road_m": 20.0,
        "grid_km": 50.0,
        "operating_model": "private_local",
        "payment_rate": 0.98,
        "cap_breach": False,
        "diesel_share": 0.05,
        "imported_share": 0.3,
        "regulation": "yes",
        "regulation_source": "Decreto 93/2021",
        "eia": MOZ_EIA,
        "pole_mount_usd": 40000.0,
    }
    base.update(kw)
    return rg.RiskInputs(**base)


def rows(reg: rg.RiskRegister) -> dict[str, rg.RiskRow]:
    return {r.id: r for r in reg.rows}


def test_cyclone_zone_raises_the_pole_class_line() -> None:
    """A coastal settlement in the cyclone belt is flagged medium or high, and
    the pole-class uplift appears among the lines for block 8."""
    reg = rg.build_register(inputs(storms_hurricane=3, storms_tropical=6, cyclone_max_kt=110.0))
    assert rows(reg)["cyclone"].level == "high"
    line = next(ln for ln in reg.block8_lines if ln["line"] == "pole_class_uplift")
    assert line["usd"] == 40000.0 * 0.25
    calm = rg.build_register(inputs(storms_hurricane=0, storms_tropical=1))
    assert rows(calm)["cyclone"].level == "low"
    assert not any(ln["line"] == "pole_class_uplift" for ln in calm.block8_lines)


def test_protected_area_flags_ps6_and_category_b() -> None:
    """With OSM standing in for the KBA layer, a keyed path."""
    inside = [{"name": "Reserva", "distance_km": 0.0, "plot_inside": True, "network_inside": True}]
    reg = rg.build_register(inputs(protected=inside))
    r = rows(reg)["protected_area"]
    assert r.level == "high" and "PS6" in r.standards
    assert reg.screen.frameworks["ifc"].category == "B"
    assert "PS6" in {s["ps"] for s in reg.screen.standards}
    near = rg.build_register(inputs(protected=[{"name": "R", "distance_km": 0.6}]))
    assert rows(near)["protected_area"].level == "medium"
    far = rg.build_register(inputs(protected=[{"name": "R", "distance_km": 3.0}]))
    assert rows(far)["protected_area"].level == "low"
    assert "within 5 km" in rows(far)["protected_area"].evidence


def test_tree_cover_clearing_line() -> None:
    """Through tree cover a clearing length and its line; through cropland none."""
    reg = rg.build_register(inputs(network_tree_m=300.0))
    line = next(ln for ln in reg.block8_lines if ln["line"] == "clearing")
    assert line["quantity"] == 300.0 and line["usd"] == 600.0
    assert rows(reg)["tree_cover"].level == "medium"
    crop = rg.build_register(inputs(network_tree_m=0.0))
    assert not any(ln["line"] == "clearing" for ln in crop.block8_lines)


@pytest.mark.parametrize("country_class", [None, "low", "medium", "high"])
def test_security_keyless_path_and_missing_data(country_class: str | None) -> None:
    """A country class cannot substitute for missing local UCDP evidence."""
    busy = rg.build_register(inputs(events={10: 2, 25: 6, 50: 9}, deaths_50km=14))
    s = rows(busy)["security"]
    assert s.level == "high" and s.value_tag == "proxy" and "6" in s.evidence
    assert any(ln["line"] == "guard" for ln in busy.block8_lines)
    fallback = rg.build_register(inputs(conflict_available=False, security_class=country_class))
    f = rows(fallback)["security"]
    assert f.level == "not_assessed" and f.value_tag is None
    assert "unavailable" in f.evidence
    assert not any(ln["line"] == "guard" for ln in fallback.block8_lines)
    empty = rows(rg.build_register(inputs(events={10: 0, 25: 0, 50: 0})))["security"]
    assert empty.level == "low" and empty.value_tag == "proxy"


def test_no_regulation_is_medium() -> None:
    assert rows(rg.build_register(inputs(regulation="no")))["regulatory"].level == "medium"
    assert rows(rg.build_register(inputs(regulation="yes")))["regulatory"].level == "low"


def test_every_row_has_a_field_check_and_the_field_items() -> None:
    reg = rg.build_register(inputs())
    assert all(r.field_check.strip() for r in reg.rows)
    by = rows(reg)
    assert by["land_tenure"].level == "field" and by["community_acceptance"].level == "field"
    assert all(r.tag == "desk-based" for r in reg.rows)
    closed = rg.build_register(inputs(closed=["cyclone", "land_tenure"]))
    cb = rows(closed)
    assert cb["cyclone"].send_to_field is False
    assert cb["land_tenure"].send_to_field is True  # a field item always goes


def test_never_the_top_category() -> None:
    """Under all four frameworks, with everything flagged high."""
    worst = inputs(
        protected=[{"name": "P", "distance_km": 0.0, "plot_inside": True}],
        plot_class=90,
        network_wetland_m=200.0,
        plot_flood_m=2.0,
        network_flood_share=0.8,
        storms_hurricane=9,
        events={10: 30, 25: 40, 50: 60},
        heritage=[{"name": "graves", "kind": "cemetery", "distance_m": 10.0}],
        plot_slope_pct=20.0,
        regulation="no",
        payment_rate=0.5,
        cap_breach=True,
        diesel_share=0.9,
        imported_share=0.95,
        underground=True,
    )
    reg = rg.build_register(worst)
    assert reg.screen.level == "high"
    for f in reg.screen.frameworks.values():
        assert f.category != f.top_category
    assert reg.screen.frameworks["national"].category == "A"  # A+ is Mozambique's top
    assert reg.screen.frameworks["wb"].category == "Substantial"
    low = rg.build_register(inputs())
    assert low.screen.frameworks["ifc"].category in ("B", "C")


def test_determinism() -> None:
    """The core half."""
    assert (
        rg.build_register(inputs()).model_dump_json()
        == rg.build_register(inputs()).model_dump_json()
    )


def test_rows_sorted_by_level_and_thresholds_editable() -> None:
    reg = rg.build_register(inputs(plot_slope_pct=7.0))
    order = [rg.ORDER[r.level] for r in reg.rows]
    assert order == sorted(order)
    assert rows(reg)["slope_access"].level == "medium"
    edited = rg.build_register(
        inputs(plot_slope_pct=7.0, assumptions={"block10.slope_medium_pct": 8.0})
    )
    assert rows(edited)["slope_access"].level == "low"
    assert edited.parameters["slope_medium_pct"]["tag"] == "user"


def test_field_plan_carries_every_register_check_once() -> None:
    """Every register row sent to the field
    appears once in the plan; land tenure and acceptance are not repeated."""
    reg = rg.build_register(inputs(closed=["fuel"]))
    risks = [r.model_dump() for r in reg.rows]
    plan = fp.build_plan(
        fp.FieldPlanInputs(
            site_id="s", households_by_section={1: 50}, connections=40.0, risks=risks
        )
    )
    ids = [it.id for it in plan.items if it.id.startswith("risk:")]
    sent = {r.id for r in reg.rows if r.send_to_field} - {"land_tenure", "community_acceptance"}
    assert sorted(ids) == sorted(f"risk:{i}" for i in sent)
    assert "risk:fuel" not in ids
    assert not any("block 10's register is not built" in n for n in plan.notes)


def test_keyed_status_reports_presence_never_values() -> None:
    from gisele.core import keyed

    out = keyed.status({"ACLED_API_KEY": "secret-value", "IBAT_API_KEY": ""})
    by = {s["id"]: s for s in out}
    assert by["acled"]["available"] is True and by["ibat"]["available"] is False
    assert "secret-value" not in repr(out)
    # Planet NICFI's public access ended in January 2025: no longer a keyed source
    assert "planet" not in by


def test_a_missing_grid_distance_is_not_assessed() -> None:
    """No distance from block 1 is not assessed, not low; the 30 km is a placeholder screening
    distance with no legal basis, and the row names the grid layer."""
    none = rows(rg.build_register(inputs(grid_km=None)))["grid_arrival"]
    assert none.level == "not_assessed"
    assert "no distance to a mapped grid connection point" in none.evidence
    src = ["grid-lines@v1-2026-09-23.0"]
    near = rows(rg.build_register(inputs(grid_km=12.0, grid_sources=src)))["grid_arrival"]
    assert near.level == "medium" and near.sources == src
    assert "grid-lines@v1-2026-09-23.0" in near.evidence
    assert "placeholder screening distance with no legal basis" in near.evidence
    assert "Interligação" not in near.evidence and "rule applies" not in near.evidence
    assert rows(rg.build_register(inputs(grid_km=50.0)))["grid_arrival"].level == "low"
    assert rows(rg.build_register(inputs(grid_km=30.0)))["grid_arrival"].level == "low"
    assert rows(rg.build_register(inputs(grid_km=0.0)))["grid_arrival"].level == "medium"
    edited = rg.build_register(inputs(grid_km=12.0, assumptions={"block10.grid_near_km": 10.0}))
    assert rows(edited)["grid_arrival"].level == "low"
    assert "nearer than 10 km" in str(rows(edited)["grid_arrival"].threshold)


def test_a_cyclone_count_on_merged_winds_is_not_assessed() -> None:
    """A mirror that merged the agencies' winds cannot give a 10-minute count, so the row says so
    and proposes no pole uplift; on the 10-minute basis the USA agencies' 1-minute wind is reported
    beside the count, not in it."""
    mixed = rg.build_register(
        inputs(storms_hurricane=1, cyclone_max_kt=70.0, cyclone_basis="mixed")
    )
    r = rows(mixed)["cyclone"]
    assert r.level == "not_assessed" and "1-minute and 10-minute" in r.evidence
    assert not any(ln["line"] == "pole_class_uplift" for ln in mixed.block8_lines)
    ten = rg.build_register(
        inputs(
            storms_tropical=1,
            cyclone_max_kt=50.0,
            cyclone_basis="10-minute",
            cyclone_max_1min_kt=70.0,
            cyclone_only_1min=2,
        )
    )
    c = rows(ten)["cyclone"]
    assert c.level == "low" and "10-minute mean wind" in c.evidence
    assert "1-minute mean, peaks at 70 kt and is not counted" in c.evidence
    assert "2 storms at tropical-storm force with only a 1-minute wind" in c.evidence
    assert c.measure["basis"] == "10-minute" and c.measure["max_1min_kt"] == 70.0
    assert "Saffir" not in rg.PARAMS["cyclone_hurricane_kt"].basis


def test_security_reports_the_events_known_only_to_a_district_or_province() -> None:
    """The share of events UCDP locates only to a district, a province or coarser."""
    reg = rg.build_register(
        inputs(
            events={10: 1, 25: 5, 50: 7},
            events_by_precision={
                25: {"point": 2, "province": 3},
                50: {"point": 3, "district": 1, "province": 3},
            },
        )
    )
    s = rows(reg)["security"]
    assert s.level == "high"  # the level still counts every event
    assert "1 known only to a district, 3 known only to a province" in s.evidence
    assert "57% are known only to a district, a province or coarser" in s.evidence
    assert s.measure["coarse_share_25"] == 3 / 5 and s.measure["coarse_share_50"] == 4 / 7
    assert s.measure["precision_50"] == {"point": 3, "district": 1, "province": 3}


def test_incomplete_and_provisional_cyclones_reach_the_row() -> None:
    reg = rg.build_register(inputs(cyclone_incomplete=2, cyclone_provisional=1))
    row = rows(reg)["cyclone"]
    assert row.level == "not_assessed"
    assert row.measure["incomplete"] == 2 and row.measure["provisional"] == 1
    assert "incomplete: 2 storms" in row.evidence and "1 storms include provisional" in row.evidence
    assert not any(ln["line"] == "pole_class_uplift" for ln in reg.block8_lines)
