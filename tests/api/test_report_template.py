"""The design's production bindings: real run values, honest gaps and readable evidence."""

from __future__ import annotations

import html
import json
import re
from copy import deepcopy

import shapely

from gisele.api import report as rp
from gisele.api import report_evidence_maps as evidence
from gisele.api import report_template as template
from tests.api.test_report import LAT0, LON0, homestead_buildings, run_data


def test_cover_uses_each_lens_and_preserves_saved_results() -> None:
    outs = {
        f"affordability@{lens}": {
            "at_affordable": {
                "grant_per_connection_usd": subsidy + 100,
                "subsidy_pv_per_connection_usd": subsidy,
                "tariff_usd_kwh": tariff,
                "connections_year5": connections,
            }
        }
        for lens, subsidy, tariff, connections in (
            ("planner", 1234, 0.1234, 120),
            ("investor", 2345, 0.2345, 130),
        )
    }
    before = deepcopy(outs)
    d = run_data(outs)
    d.run["params"] = {"bundles": ["high", "low"]}
    cover = rp.cover(d)
    # Each lens leads with its grant per connection, the tariff shortfall beside it
    for expected in (
        "USD 1,334",
        "USD 2,445",
        "Grant per connection in present value",
        "the present value of the tariff shortfall on billed sales: USD 1,234 per connection",
        "0.1234 USD/kWh",
        "130 connections",
        "Report scenario: High",
    ):
        assert expected in cover
    assert "Grant headline pending" not in cover
    assert outs == before


def test_scenario_table_preserves_zero_missing_and_mixed_evidence() -> None:
    page = template.scenario_table(
        {
            "bundles": {
                "low": {"connection_share": {"value": 0, "tag": "measured", "sources": ["Survey"]}},
                "high": {"connection_share": {"value": 1, "tag": "default", "sources": []}},
            }
        },
        "low",
    )
    assert "0.0% [M]" in page and "100.0% [D]" in page
    assert "title='Survey'" in page and "title='Not yet sourced'" in page
    # the cases the run stores, in order; the one it does not is said once, never shown as missing
    assert page.index("Low") < page.index("High")
    assert ">Central<" not in page and "not supplied" not in page.lower()
    assert "the central case comes in a later version of the tool" in page
    # a figure a stored case lacks reads so
    assert "<td>not stored</td>" in page


def test_the_three_cases_stored_read_as_before() -> None:
    v = {"value": 10, "tag": "default", "sources": []}
    case = {"connected_households": v, "connection_share": v, "kwh_per_connection_month": v}
    page = template.scenario_table(
        {"bundles": dict.fromkeys(("low", "central", "high"), case)}, "central"
    )
    assert page.index("Low") < page.index("Central") < page.index("High")
    assert "not uncertainty bounds" in page and "later version" not in page


def test_a_run_with_the_central_case_alone_says_the_others_come_later() -> None:
    v = {"value": 10, "tag": "default", "sources": []}
    page = template.scenario_table({"bundles": {"central": {"connected_households": v}}}, "central")
    assert ">Central<" in page and ">Low<" not in page and ">High<" not in page
    assert "the low and high cases come in a later version of the tool" in page
    assert template.scenario_table({"bundles": {}}, None) == ""


def test_saved_high_case_is_used_even_if_an_old_central_result_exists() -> None:
    d = run_data(
        {
            "block2": {"summary": {"households": {"value": 100}}},
            "block3": {
                "bundles": {
                    "high": {"connected_households": {"value": 71}},
                    "central": {"connected_households": {"value": 999}},
                }
            },
        }
    )
    d.cache["buildings"] = homestead_buildings()
    d.run["params"] = {"bundles": ["high"]}
    assert rp.headline(d)["connections"] == 71
    page = rp.community(rp.Doc(), d).html()
    assert ">71</td>" in page
    assert ">999</td>" not in page


def test_combined_reading_guide_links_to_the_visible_lens() -> None:
    a = [
        "<section id='reading-guide'><a href='#costs'>Costs</a></section>",
        "<section class='section' id='costs'>100</section>",
    ]
    b = [a[0], a[1].replace("100", "200")]
    page = "".join(rp.merge_lenses(("planner", "investor"), a, b))
    assert "href='#costs-investor'" in page
    ids = re.findall(r"\bid='([^']+)'", page)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r"href='#([^']+)'", page)) <= set(ids)


def test_the_reader_document_keeps_prose_hovers_and_map_data() -> None:
    payload = {"layers": [{"label": "Clinic", "xy": [1.25, -2.5]}]}
    page = (
        "<p>Keep the field check.</p>"
        "<span title='Check the meter'>Meter</span>"
        f"<figure data-map='{html.escape(json.dumps(payload))}'></figure>"
        "<script>const n = 1.25;</script>"
    )
    clean = template.reader_document(page)
    assert "Keep the field check." in clean and "Check the meter" in clean
    result = json.loads(html.unescape(re.search(r"data-map='([^']+)'", clean)[1]))
    assert result["layers"][0] == {"label": "Clinic", "xy": [1.25, -2.5]}
    assert "<script>const n = 1.25;</script>" in clean
    assert template.reader_words("block 3's estimate") == "the Demand step's estimate"
    # a step takes its article, keeps one already there, and opens a sentence capitalised
    assert (
        template.reader_words("the tariff block 9 bills a productive kWh at")
        == "the tariff the Business model step bills a productive kWh at"
    )
    assert template.reader_words("a block 7 run") == "a Network step run"
    assert template.reader_words("Block 6 sizes it.") == "The Supply step sizes it."


def test_a_default_source_is_never_only_the_word_default() -> None:
    assert rp.source_text({"source": "default"}) == "Not yet sourced"
    assert rp.source_text({"source": "Published study", "note": "page 4"}) == (
        "Published study; page 4"
    )


def test_missing_map_evidence_is_not_replaced_with_example_geometry() -> None:
    doc, d = rp.Doc(), run_data({})
    for section in ("context", "community", "supply", "risks", "fieldplan"):
        maps = "".join(evidence.slots(doc, d, section))
        # each slot says why it is not drawn, never "not supplied"
        assert "not drawn" in maps or "no intake or power-house location to map" in maps
        assert "not supplied" not in maps.lower()
        assert "data-map=" not in maps


def test_facility_map_reads_stored_public_points_only() -> None:
    public = shapely.box(LON0, LAT0, LON0 + 0.001, LAT0 + 0.001)
    private = shapely.box(LON0 + 0.002, LAT0 + 0.002, LON0 + 0.003, LAT0 + 0.003)
    d = run_data(
        {},
        distributed=True,
        cache={
            "buildings": [
                {"class": "public", "subtype": "clinic", "geom": public},
                {"class": "residential", "subtype": "home", "geom": private},
            ]
        },
    )
    page = "".join(evidence.slots(rp.Doc(), d, "community"))
    spec = html.unescape(re.search(r"data-map='([^']+)'", page)[1])
    assert "clinic" in spec and "home" not in spec
    assert str(round(public.centroid.x, 6)) in spec
    assert str(round(private.centroid.x, 6)) not in spec


def test_productive_trend_reads_saved_years_and_supplies_the_same_csv() -> None:
    d = run_data(
        {
            "block4": {
                "by_year": [
                    {"year": 1, "users": {"p50": 0}},
                    {"year": 5, "users": {"p50": 12}},
                ]
            }
        }
    )
    page = rp.productive(rp.Doc(), d).html()
    csv = html.unescape(re.search(r"data-csv='([^']+)'", page)[1])
    assert "How productive users change by year" in page
    assert "1,0" in csv and "5,12" in csv
    assert (
        "Yearly productive users: not stored for this run"
        in rp.productive(rp.Doc(), run_data({})).html()
    )


def test_the_cover_names_the_irrigation_points_beside_the_connections() -> None:
    outs = {
        "affordability@planner": {
            "at_affordable": {"grant_per_connection_usd": 807.0, "tariff_usd_kwh": 0.2949,
                              "connections_year5": 1689.5}
        },
        "block4": {"irrigation_points": {"points": 369,
                                         "label": "369 irrigation points on field-edge buildings"}},
    }  # fmt: skip
    cover = rp.cover(run_data(outs))
    assert (
        "1,690 connections in year 5.<br>369 irrigation points on field-edge buildings, "
        "not counted as connections"
    ) in cover
    plain = rp.cover(run_data({k: v for k, v in outs.items() if k != "block4"}))
    assert "irrigation points" not in plain
