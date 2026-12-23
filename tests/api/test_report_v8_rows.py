"""v8's rows drawn from what the run stores: each on its own v8 page, its figures the stored ones,
and nothing drawn where the run stores nothing."""

from __future__ import annotations

import html
import re
from typing import Any

from gisele.api import report as rp
from gisele.api import report_v8_rows as rows
from tests.api.test_report_editions import pages_of, run


def text(part: str) -> str:
    part = re.sub(r"<svg.*?</svg>", " ", part, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", part)))


def value(v: float, tag: str = "measured") -> dict[str, Any]:
    return {"value": v, "tag": tag, "status": "computed", "unit": None, "note": None}


def block5(**extra: Any) -> dict[str, Any]:
    from tests.api import test_report as tr

    return {**(tr.outputs().get("block5") or {}), **extra}


def test_every_row_has_a_page_of_v8() -> None:
    from gisele.api import report_v8 as v8

    assert {page for page, _, _ in rows.ROWS} <= v8.KEYS
    ids = [rid for _, rid, _ in rows.ROWS]
    assert len(ids) == len(set(ids))


def test_c02_the_structures_by_kind_on_twin() -> None:
    b2 = {"summary": {"by_subtype": {"residential/house": 1155, "ancillary/tiny": 145}}}
    on = pages_of(rp.build(run(block2=b2))[1])
    assert "The mapped structures by kind" in on["twin"]
    assert "The mapped structures by kind" not in rp.build(run(block2={"summary": {}}))[1]


def test_t08_the_yield_exceeded_in_a_share_of_years_on_sun() -> None:
    yr = {
        "status": "computed",
        "database": "PVGIS-SARAH3",
        "years": [2005, 2023],
        "empirical": {
            p: value(v)
            for p, v in zip(
                ("P50", "P90", "P95", "P99"), (1524.56, 1499.37, 1485.83, 1476.25), strict=True
            )
        },
        "combined": {
            p: value(v, "default")
            for p, v in zip(
                ("P50", "P90", "P95", "P99"), (1532.94, 1412.49, 1378.35, 1314.29), strict=True
            )
        },
    }
    b5 = block5(resource={**(block5().get("resource") or {}), "yield_range": yr})
    sun = text(pages_of(rp.build(run(block5=b5))[1])["sun"])
    assert "The years' own spread 1,525 1,499 1,486 1,476" in sun
    assert "With the estimate's own uncertainty added 1,533 1,412 1,378 1,314" in sun
    # the normal row is not stored here, so it is not drawn
    assert "as a normal distribution" not in sun


def test_t09_the_first_three_reaches_on_water() -> None:
    reach = {
        "reach_id": 11316361,
        "distance_m": 2225.6,
        "fall_m": 23.7,
        "guarded_head_m": 14.11,
        "flow": {"lowest_month_m3s": 0.0},
        "label": "not evaluated",
    }
    b5 = block5(hydro_reaches={"reaches": [reach] * 4})
    water = text(pages_of(rp.build(run(block5=b5))[1])["water"])
    assert water.count("11316361 2,226 m 23.7 m 14.1 m 0.00 m³/s not evaluated") == 3


def test_t32_and_c31_every_candidate_and_the_exclusions_on_the_resource_annex() -> None:
    cand = {
        "rank": 1,
        "score": 0.3798,
        "area_m2": 1313.3,
        "components": {"slope_pct": 1.0857, "load_km": 0.3255, "road_m": 34.0},
        "access_road_m": 8.6,
        "landcover": "shrubland",
    }
    grid = {"excluded_by": {"slope": 190492, "dwelling setback": 25964}}
    b5 = block5(candidates=[cand], grid=grid)
    annex = text(pages_of(rp.build(run(block5=b5))[1])["resource-annex"])
    assert "1 0.380 1,313 m² 1.1 % 0.33 km 9 m shrubland" in annex
    assert "Why the search excluded each cell" in annex


def test_a_row_that_fails_draws_nothing_notes_a_hole_and_leaves_no_gap(monkeypatch: Any) -> None:
    """A failed row draws nothing, as for a run that does not store its field: a hole is noted (the
    report is not kept), no failure line shows, and the counts and sources go back, so the numbering
    has no gap and Annex 9's list no orphan."""
    from gisele.api import report_cache

    def broken(doc: rp.Doc, d: rp.RunData) -> str:
        # it draws a table before it fails, so the counts and the sources have to go back
        doc.table(["a"], [("1",)], "A ROW THAT FAILS.", "nowhere")
        raise KeyError("x")

    def fine(doc: rp.Doc, d: rp.RunData) -> str:
        return doc.table(["a"], [("2",)], "A ROW THAT DRAWS.", "block 2 (D)")

    monkeypatch.setattr(rows, "ROWS", (("twin", "C02", broken), ("twin", "T02", fine)))
    holes: list[str] = []
    monkeypatch.setattr(report_cache, "note_hole", holes.append)
    page = rp.build(run())[1]
    assert holes == ["v8 row C02: KeyError"]
    assert "A ROW THAT FAILS" not in page and "v8 row" not in page and "KeyError" not in page
    assert "A ROW THAT DRAWS" in page
    for kind in ("Figure", "Table"):
        nums = [int(n) for n in re.findall(rf"<b>{kind} (\d+)\.</b>", page)]
        assert nums == list(range(1, len(nums) + 1)), kind


def network(**extra: Any) -> dict[str, Any]:
    from tests.api import test_report as tr

    return {**(tr.outputs().get("block7@planner") or {}), **extra}


def test_c16_t15_the_conductors_and_both_checks_on_the_checks_page() -> None:
    el = {
        "voltage_check": {
            "worst_drop": 0.0251,
            "country_tolerance": 0.1,
            "feeders_over_country_limit": [],
        },
        "motor_starting": {
            "rows": [
                {
                    "status": "checked",
                    "type": "Thresher or sheller",
                    "motor_kw": 1.8,
                    "feeder": 11,
                    "verdict": "flagged, no fix on the network",
                    "text": "it needs a stronger line to its pole",
                },
                {"status": "skipped", "type": "Mill"},
            ]
        },
    }
    b7 = network(electrical=el, cable_m={"ABC 4x16": value(35595.3, "default")})
    on = pages_of(rp.build(run(**{"block7@planner": b7}))[1])
    checks = text(on["checks"])
    assert "The stored cable length by conductor" in checks
    assert "worst drop 2.5% against 10% every feeder within the limit" in checks
    assert (
        "Starting Thresher or sheller (1.8 kW), feeder 12 flagged, no fix on the network" in checks
    )
    assert "Mill" not in checks  # a start not checked is not listed as one


def test_t33_c32_the_public_plants_months_on_the_supply_annex() -> None:
    from tests.api import test_report as tr

    mix = {
        "load": [100.0] * 12,
        "pv_used": [70.0] * 12,
        "genset": [5.0, 0, 0, 0, 0, 10.0, 0, 0, 0, 0, 0, 5.0],
        "battery_discharge": [20.0] * 12,
    }
    b6 = {**(tr.outputs().get("block6@planner") or {}), "monthly_mix_kwh": mix, "design_year": 6}
    annex = text(pages_of(rp.build(run(**{"block6@planner": b6}))[1])["supply-annex"])
    assert "The public detailed plant's energy by month, design year 6." in annex
    assert "Year 1,200 840 240 20" in annex
    assert "generator output by month, design year 6" in annex
    # a month missing from the stored series draws no table
    short = {**b6, "monthly_mix_kwh": {"load": [1.0] * 11}}
    assert "energy by month" not in rp.build(run(**{"block6@planner": short}))[1]


def test_t35_t54_the_bill_and_each_feeder_on_the_network_annexes() -> None:
    feeder = {
        "feeder": 0,
        "length_m": 1910.5,
        "customers": 12.0,
        "coincident_peak_kw": 1.8,
        "breaker_a": 60.0,
        "max_loading": 0.0229,
        "power_factor": 0.9,
        "v_min_pu_horizon": 0.99549,
    }
    bill = {"backbone_route_m": {"value": 35595.3, "unit": "m", "tag": "default"}}
    b7 = network(feeders=[feeder], bill=bill)
    on = pages_of(rp.build(run(**{"block7@planner": b7}))[1])
    assert "Backbone route 35,595 m" in text(on["network-annex"])
    assert "1 1,910 m 12 1.8 kW 60 A 2% 0.90 0.995 pu" in text(on["network-options"])


def indicator(
    key: str, v: float | None, unit: str = "km", src: str = "grid-lines@v1"
) -> dict[str, Any]:
    return {"key": key, "value": {"value": v, "tag": "proxy", "unit": unit, "sources": [src]}}


def test_t02_c03_block_1s_grid_and_land_readings() -> None:
    from tests.api import test_report as tr

    ind = [
        indicator("grid.mapped.centroid_km", 163.421),
        indicator("grid.mapped.edge_km", 160.973),
        indicator("grid.planned.mv.edge_km", None),
        indicator("landcover.cropland", 0.4527, "share", "worldcover"),
        indicator("landcover.mangroves", 0.0, "share", "worldcover"),
    ]
    b1 = {**(tr.outputs().get("block1") or {}), "indicators": ind}
    on = pages_of(rp.build(run(block1=b1))[1])
    grid = text(on["grid-geography"])
    assert (
        "The connection point: a mapped MV line or substation 163.4 km 161.0 km grid-lines@v1"
        in grid
    )
    assert "planned MV" not in grid  # stored as no value: no row
    assert "The land-cover proportions inside the study outline." in on["land"]


def test_c11_t10_the_crops_and_the_residue_season() -> None:
    cohort = {
        "crop": "maize",
        "released": "05-14",
        "expires": "11-14",
        "usable_days": 184,
        "residue_t": 1234.5,
        "kwh": 98765.4,
    }
    residues = {
        "by_crop": {"maize": 9686.832, "millet": 2.224},
        "seasonal": {"status": "computed", "cohorts": [cohort], "storage_months": 6},
    }
    b5 = block5(biomass={"radius_km": 7.448, "residues": residues})
    on = pages_of(rp.build(run(block5=b5))[1])
    assert "The crop tonnage read in the collection disk within 7.4 km, by crop." in on["biomass"]
    assert "Maize 05-14 11-14 184 1,234.5 t 98,765 kWh" in text(on["season"])
    # a season not evaluated draws no table
    residues["seasonal"] = {"status": "not evaluated", "reason": "annual only"}
    assert "residue cohorts" not in rp.build(run(block5=b5))[1]


def test_t53_the_architectures_as_block_7_compared_them() -> None:
    comparison = {
        "lv_only_usd": None,
        "mv_lv_usd": 662310.66,
        "mv_lv_losses_pv_usd": 21691.97,
        "mv_lv_lifetime_usd": 684002.63,
        "lifetime": {"loss_value_usd_kwh": 0.1551, "project_years": 20, "discount_rate": 0.06},
    }
    b7 = network(mv_option={"chosen": "mv_lv", "comparison": comparison})
    options = text(pages_of(rp.build(run(**{"block7@planner": b7}))[1])["network-options"])
    assert "Losses priced at USD 0.155/kWh over 20 years at 6% real" in options
    assert "MV and LV (chosen) 662,311 21,692 684,003" in options
    assert "LV only" not in options  # not priced: no row


def test_t11_what_the_saved_plot_decides_on_the_powerhouse_page() -> None:
    chosen = {
        "area_m2": 1313.3,
        "width_m": 35.6,
        "height_m": 36.9,
        "components": {"slope_pct": 1.0857, "road_m": 34.0},
        "access_road_m": 8.6,
        "landcover": "shrubland",
        "land_status": {"inside_settlement": {"value": False}},
    }
    power = text(pages_of(rp.build(run(block5=block5(chosen=chosen)))[1])["powerhouse"])
    assert "The plot's area 1,313 m² decided from the saved plot" in power
    assert "Its shape 36 m by 37 m" in power and "Inside a mapped settlement no" in power
    assert "Who holds the land not decided at a desk a field item" in power


def test_the_leading_risk_and_the_screens_reasons() -> None:
    d = run()
    d.risks = {
        "rows": [
            {"item": "Grid arrival", "level": "medium", "field_check": "ask the utility"},
            {"item": "Land tenure", "level": "field", "field_check": "meet the chief"},
            {"item": "Flooding", "level": "high", "field_check": "walk the site"},
            {"item": "Noise", "level": "low", "field_check": ""},
        ],
        "screen": {
            "frameworks": {
                "ifc": {
                    "framework": "IFC",
                    "category": "B",
                    "reasons": ["a new line"],
                    "documents": ["ESMP"],
                }
            },
            "standards": [{"ps": "PS6", "title": "Biodiversity", "why": "Tree cover"}],
        },
        "block8_lines": [],
    }
    on = pages_of(rp.build(d)[1])
    risks = text(on["risks"])
    excerpt = risks.split("risk level field check")[1]
    assert "Flooding high walk the site Land tenure field check meet the chief" in excerpt
    assert "Grid arrival" not in excerpt and "Noise" not in excerpt
    annex = text(on["risk-annex"])
    assert "IFC B a new line ESMP" in annex and "PS6, Biodiversity triggered Tree cover" in annex


def test_t23_c22_t42_the_field_plans_samples_priorities_and_visit() -> None:
    d = run()
    d.fieldplan = {
        "samples": [{"section": 1, "households": 120, "sample": 12, "rule": "every tenth home"}],
        "sample_total": 12,
        "items": [
            {"title": "Energy spending", "swing_usd": 410.0},
            {"title": "Tariff acceptance", "swing_usd": 380.0},
            {"title": "A dropped check", "swing_usd": 999.0, "dropped": True},
            {"title": "No swing", "swing_usd": None},
        ],
        "schedule": [{"day": 1, "tasks": ["meet the chief", "walk the site"], "interviews": 6}],
        "budget": {
            "low_usd": 900.0,
            "central_usd": 1200.0,
            "high_usd": 1600.0,
            "cap_usd": 1000.0,
            "within_cap": False,
        },
        "points": [],
    }
    on = pages_of(rp.build(d)[1])
    assert "1 120 12 every tenth home All sections 12" in text(on["field"])
    assert "The field checks that can change the decision most" in on["field-priority"]
    budget = text(on["field-budget"])
    assert "The budget is USD 1,200 (USD 900 to 1,600), over the USD 1,000 cap." in budget
    assert "1 meet the chief; walk the site 6" in budget


def test_c24_the_built_up_area_on_the_context_annex() -> None:
    d = run()
    d.hist = {
        "growth": {
            "ghsl": [
                {"year": 2000, "built_ha": 1.5, "projected": False},
                {"year": 2020, "built_ha": 3.0, "projected": False},
                {"year": 2030, "built_ha": 4.2, "projected": True},
            ]
        }
    }
    on = pages_of(rp.build(d)[1])
    assert "projected epochs remain distinct" in on["context-annex"]
    d.hist = {"growth": {"ghsl": [{"year": 2030, "built_ha": 4.2, "projected": True}]}}
    assert "projected epochs remain distinct" not in rp.build(d)[1]


def test_c10_each_hub_mean_against_the_entry_line_on_wind() -> None:
    def cls(name: str, hub: float, v: float) -> dict[str, Any]:
        return {
            "turbine_class": name,
            "hub_m": hub,
            "hub_mean_ms": {"value": v, "tag": "proxy"},
            "entry": {"threshold_ms": 4.5, "passes": False},
        }

    wind = {
        "placements": [
            {"placement": "plot", "label": "default", "classes": [cls("5 kW", 18, 2.043)]},
            {
                "placement": "windiest",
                "label": "optimistic case",
                "classes": [cls("50 kW", 36, 4.337)],
            },
        ]
    }
    on = pages_of(rp.build(run(block5=block5(wind=wind)))[1])
    assert "optimistic case, against the study's 4.5 m/s entry line" in text(on["wind"])
    assert "Each turbine class's mean wind" not in rp.build(run(block5=block5(wind={})))[1]


def test_t13_what_the_service_statement_covers_on_service() -> None:
    from tests.api import test_report as tr

    sc = {
        "status": "computed",
        "period": "design year 6 (8,760 hours)",
        "demand_kwh": value(95613.72, "default"),
        "hours_with_unserved_load": value(8, "default"),
        "longest_outage_hours": value(5, "default"),
        "note": "Modelled energy shortages, not customer interruptions.",
    }
    b6 = {
        **(tr.outputs().get("block6@planner") or {}),
        "service_continuity": sc,
        "shares": {"unserved": value(0.00054), "renewable": value(0.9907), "diesel": value(0.0093)},
        "power_floor": {"binds": value(True)},
    }
    service = text(pages_of(rp.build(run(**{"block6@planner": b6}))[1])["service"])
    assert "The period it covers design year 6 (8,760 hours)" in service
    assert "Hours with any unserved load 8 h The longest outage 5 h" in service
    assert "Unserved share of the energy 0.05%" in service
    assert "The firm-power floor sets the sizing" in service
    assert "not customer interruptions" in service


def test_t07_every_resource_with_its_result_and_follow_up() -> None:
    from tests.api import test_report as tr

    b5 = block5(
        resource={"annual_kwh_per_kwp": value(1517.37)},
        hydro_reaches={"status": "read", "counted": 13, "admitted": 0},
        biomass={"residues": {"kwh_year": 1950000.0}, "biogas": {"kwh_year": 64000.0}},
    )
    b6 = {**(tr.outputs().get("block6@planner") or {}), "sizes": {"pv_kwp": value(69.883)}}
    on = pages_of(rp.build(run(block5=b5, **{"block6@planner": b6}))[1])
    res = text(on["resources"])
    assert "Solar 1,517 kWh a year per kWp, the typical year 69.9 kWp" in res
    assert "Water 13 reaches read, 0 admitted none built" in res  # sizes stored, no hydro
    assert "Biomass 2,014,000 kWh a year in the collection disk" in res
    assert "Wind" not in res.split("the follow-up", 1)[1]  # no wind reading stored: no row


def test_t14_the_offers_networks_beside_the_pruned_one() -> None:
    from tests.api import test_report as tr

    cs = {"meters_p50": 337, "households_in_set_p90": 329}
    lengths = {"cable_total_m": value(35595.3), "mv_route_m": value(14444.4)}
    b7 = {**(tr.outputs().get("block7@planner") or {}), "connected_set": cs, "lengths": lengths}
    aff = {
        **(tr.outputs().get("affordability@planner") or {}),
        "at_affordable": {
            "network": {
                "status": "computed",
                "meters": 41,
                "lv_cable_m": 3411.9,
                "mv_route_m": None,
            }
        },
    }
    on = pages_of(rp.build(run(**{"block7@planner": b7, "affordability@planner": aff}))[1])
    net = text(on["network"])
    assert "The planner's network, at the offer tariff 337 329 35,595 m 14,444 m" in net
    assert "pruned to the affordable tariff's customers 41 3,412 m not stored" in net


def test_t25_the_conditions_to_take_to_the_institution_on_policy() -> None:
    from tests.api import test_report as tr

    ind = [
        indicator("regulation.licence_exempt_kw", 150.0, "kW", "country-table@v0"),
        indicator("regulation.minigrid_tariff", 0.1039, "USD/kWh", "country-table@v0"),
        indicator("regulation.connection_fee", None, "", "country-table@v0"),
        {"key": "regulation.framework", "value": {"value": "Decreto 93/2021", "tag": "reference"}},
    ]
    b1 = {**(tr.outputs().get("block1") or {}), "indicators": ind}
    policy = text(pages_of(rp.build(run(block1=b1))[1])["policy"])
    assert "The regulation that applies Decreto 93/2021" in policy
    assert "The size below which no licence is needed 150 kW" in policy
    assert "The mini-grid tariff on record 0.1039 USD/kWh" in policy
    assert "The connection fee not verified in the country record: ask the regulator" in policy
