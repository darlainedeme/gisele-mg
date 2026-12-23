"""The report's daily energy by customer class: two figures in the demand section and annex 3, read
only from the run's stored files. The household part is `demand_classes.households`, so the figures
are the page's What each group runs; the units x rated W x hours a day arithmetic, a seasonal
appliance's average day, and a run that keeps no basket."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import shapely

from gisele.api import demand_classes as dc
from gisele.api import report as rp
from gisele.api import report_appliances as ra

SITE = shapely.box(36.77, -13.68, 36.79, -13.66)

END_USES = {
    "levels": ["25 W", "100 W"],
    "appliances": {
        "25 W": [
            {
                "appliance": "light bulb",
                "units": 2,
                "rated_w": 20.0,
                "hours_day": 2.0,
                "end_use": "lighting",
                "months": "all",
            },
            {
                "appliance": "phone charger",
                "units": 2,
                "rated_w": 7.0,
                "hours_day": 4.0,
                "end_use": "appliances",
                "months": "all",
            },
        ],
        "100 W": [
            {
                "appliance": "light bulb",
                "units": 3,
                "rated_w": 20.0,
                "hours_day": 2.0,
                "end_use": "lighting",
                "months": "all",
            },
            {
                "appliance": "TV",
                "units": 1,
                "rated_w": 70.0,
                "hours_day": 1.5,
                "end_use": "appliances",
                "months": "all",
            },
            {
                "appliance": "fan",
                "units": 1,
                "rated_w": 50.0,
                "hours_day": {"1": 3.75, "2": 2.5, "3": 1.25, "10": 1.25, "11": 2.5, "12": 3.75},
                "end_use": "cooling",
                "months": [1, 2, 3, 10, 11, 12],
            },
        ],
    },
    "basket_source": "RAMP household archetypes 1.0.0 (Stevanato 2026)",
}
DAY_25 = [2.0] * 24  # 48 kWh a day, all the 25 W group's connected households
DAY_100 = [3.0] * 24
SCHOOL = [0.0] * 8 + [1.0] * 6 + [0.0] * 10  # 6 kWh, highest first at 08:00
BLOCK3 = {
    "bundles": {
        "central": {
            "level_shares": {"25 W": 0.53, "100 W": 0.16},
            "daily_by_class_kw": {
                "year1": {},
                "year5": {
                    "households, 25 W": DAY_25,
                    "households, 100 W": DAY_100,
                    "public, school": SCHOOL,
                },
            },
        }
    }
}
CASES = {
    "kwh_by_activity": {
        "5": [
            {"kind": "found", "key": "shop", "name": "Retail shop", "units": 3, "kwh": 415.0},
            {"kind": "screen", "key": "feed_mill", "name": "Feed mill", "units": 1, "kwh": 8250.0},
        ]
    }
}


def run_data(files: dict[tuple[str, str], Any], outs: dict[str, Any] | None = None) -> rp.RunData:
    blobs = {k: json.dumps(v).encode() for k, v in files.items()}
    return rp.RunData(
        run={
            "run_id": "r_x",
            "site_id": "s_x",
            "params": {"seed": 7},
            "code_version": "c",
            "git_sha": "abc1234",
        },
        site={
            "geom": shapely.geometry.mapping(SITE),
            "site_card": {"name": "Testville", "area_km2": 4.9},
        },
        read=(outs if outs is not None else {"block3": BLOCK3, "block4": {}}).get,
        file=lambda step, name: blobs.get((step, name)),
        layer=lambda step, name: None,
        lens="planner",
        generated="now",
    )


def stored() -> rp.RunData:
    return run_data(
        {("block3", "demand_end_uses.json"): END_USES, ("block4", "business_cases.json"): CASES}
    )


def test_a_household_s_day_is_units_times_rated_w_times_hours() -> None:
    c = ra.classes(stored())
    assert c is not None
    by = {(a.group, a.name): a for a in c.appliances}
    assert by[("25 W", "light bulb")].kwh_day == pytest.approx(0.08)
    assert by[("25 W", "phone charger")].kwh_day == pytest.approx(0.056)
    assert sum(a.kwh_day for a in c.appliances if a.group == "25 W") == pytest.approx(0.136)


def test_a_seasonal_appliance_stands_at_its_average_day_across_the_year() -> None:
    c = ra.classes(stored())
    assert c is not None
    fan = next(a for a in c.appliances if a.name == "fan")
    assert fan.seasonal
    hours = 31 * 3.75 + 28 * 2.5 + 31 * 1.25 + 31 * 1.25 + 30 * 2.5 + 31 * 3.75
    assert fan.kwh_day == pytest.approx(50 * hours / 365 / 1000)
    assert ra._months_text(fan) == "Jan, Feb, Mar, Oct, Nov, Dec"
    assert ra._hours_text(fan) == "Jan 3.75, Feb 2.5, Mar 1.25, Oct 1.25, Nov 2.5, Dec 3.75"


def test_the_household_part_is_what_the_page_serves() -> None:
    """The groups and baskets are `demand_classes.households`' answer, the route's own."""
    c = ra.classes(stored())
    page = dc.households(END_USES, BLOCK3["bundles"]["central"], None, "year5", ["year1", "year5"])
    assert c is not None
    assert [g for g, _ in c.groups] == [lv["level"] for lv in page["levels"]]
    assert [v for _, v in c.groups] == [pytest.approx(sum(lv["day_kw"])) for lv in page["levels"]]
    served = [
        (lv["level"], a["appliance"], a["units"], a["rated_w"])
        for lv in page["levels"]
        for a in lv["appliances"]
    ]
    assert [(a.group, a.name, a.units, a.rated_w) for a in c.appliances] == served


def test_each_class_s_bar_reads_the_stored_days_and_the_year_s_activities() -> None:
    c = ra.classes(stored())
    assert c is not None
    parts = dict(ra.class_parts(c))
    assert parts["Households"] == [
        ("25 W group", pytest.approx(48.0)),
        ("100 W group", pytest.approx(72.0)),
    ]
    assert parts["Productive users"] == [
        ("Feed mill", pytest.approx(8250 / 365)),
        ("Retail shop", pytest.approx(415 / 365)),
    ]
    assert parts["Public buildings"] == [("school", pytest.approx(6.0))]
    assert c.kinds == [("school", 6.0, 8)]


def test_the_demand_section_carries_both_figures_and_points_to_annex_3() -> None:
    doc = rp.Doc()
    html = "".join(ra.demand(doc, stored()))
    assert html.count("<figure") == 2
    assert "Each class&#x27;s daily energy in year 5, the central case" in html
    assert "What a household of each group runs in a day: units x rated W x hours a day" in html
    assert "Fans and air conditioners run only in the cooling months" in html
    assert f"{ra.ANNEX_LABEL} gives each appliance&#x27;s hours month by month" in html
    # the figures' numbers ride along as CSV for the screen's download button
    assert "data-csv=" in html and "kwh_household_day" in html
    assert doc.figs == 2


def test_annex_3_lists_the_baskets_activities_and_kinds_and_parks_the_hourly_stack() -> None:
    doc = rp.Doc()
    html = ra.annex(doc, stored())
    assert html.startswith(f"<section id='{ra.ANNEX_ID}'")
    assert ra.ANNEX_TITLE in html
    assert "Jan 3.75, Feb 2.5" in html and "all year" in html
    assert "<td class='n'>0.080</td>" in html  # the 25 W group's two bulbs
    assert "Feed mill" in html and "8,250" in html and "22.6" in html
    assert "08:00" in html
    assert "block 3 keeps each appliance&#x27;s hours a day, not its time of day" in html
    # an annex's tables are not listed among the body's sources
    assert doc.sources == []


def test_a_run_without_a_stored_basket_says_so_in_one_line() -> None:
    d = run_data({}, {"block3": {"bundles": {"central": {}}}, "block4": {}})
    c = ra.classes(d)
    assert c is not None and c.basket_state == "missing" and not c.appliances
    html = "".join(ra.demand(rp.Doc(), d))
    assert "<figure" not in html
    # The words; no hourly load stored here, so nothing "above"
    assert html == "<p>This run was made before each group&#x27;s appliances were stored.</p>"
    assert (
        "made before each group&#x27;s appliances were stored, so it lists no basket"
        in ra.annex(rp.Doc(), d)
    )


def test_a_run_without_activities_or_public_days_still_draws_the_households() -> None:
    block3 = {
        "bundles": {"central": {"daily_by_class_kw": {"year5": {"households, 25 W": DAY_25}}}}
    }
    d = run_data({("block3", "demand_end_uses.json"): END_USES}, {"block3": block3, "block4": {}})
    c = ra.classes(d)
    assert c is not None and c.activities == [] and c.kinds == []
    parts = dict(ra.class_parts(c))
    assert parts["Productive users"] == [] and parts["Public buildings"] == []
    html = "".join(ra.demand(rp.Doc(), d))
    assert html.count("<figure") == 2


def test_the_community_section_calls_it_once_and_the_annex_follows_annex_c() -> None:
    import inspect

    assert inspect.getsource(rp.community).count("report_appliances.") == 1
    assert "report_appliances.demand(doc, d)" in inspect.getsource(rp.community)
    # v8's appliance annex (Annex 2) draws `appliance_annex`, which carries the old annex's tables,
    # so the old annex leaves the page
    build = inspect.getsource(rp.build_parts)
    assert "report_appliances.annex(doc, d)" not in build
    assert '("appliance-annex", report_appliances.appliance_annex, False)' in build


def test_an_older_run_with_its_day_by_class_points_to_it() -> None:
    d = run_data(
        {("block4", "load_8760.parquet"): "stored"},
        {"block3": {"bundles": {"central": {}}}, "block4": {}},
    )
    html = "".join(ra.demand(rp.Doc(), d))
    assert (
        "This run was made before each group&#x27;s appliances were stored; "
        "its day by class is shown above." in html
    )


def test_the_annex_reads_hours_to_two_decimals_and_keeps_a_group_s_name_whole() -> None:
    assert ra._h(12.3266) == "12.33"
    assert ra._h(2.0) == "2"
    html = ra.annex(rp.Doc(), stored())
    assert "<td class=''>25 W</td>" in html and "<td class=''>100 W</td>" in html


def test_the_classes_caption_says_where_the_narrow_parts_are_named() -> None:
    html = "".join(ra.demand(rp.Doc(), stored()))
    assert f"Parts too narrow to name are listed in {ra.ANNEX_LABEL}." in html


def test_a_segment_carries_its_name_only_where_the_name_fits() -> None:
    """Riverbend's pin, printed: the fridge's segment holds "fridge"; the water heater's (0.5 of
    an axis to 4.6) and Brick press (electric)'s (38 of 267) are too narrow for their names."""
    assert ra._fits("fridge", 1.73, 3.89 * 1.18)
    assert not ra._fits("water heater", 0.5, 3.89 * 1.18)
    assert ra._fits("25 W group", 48.3, 232 * 1.15)
    assert not ra._fits("Brick press (electric)", 38.0, 232 * 1.15)


PINS = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "report_appliances_pins.json").read_text()
)["pins"]


def pin(name: str) -> rp.RunData:
    p = PINS[name]
    return run_data(
        {
            ("block3", "demand_end_uses.json"): p["demand_end_uses"],
            ("block4", "business_cases.json"): p["business_cases"],
        },
        {"block3": p["block3"], "block4": {}},
    )


@pytest.mark.parametrize("name", ["marlow", "riverbend", "market_town"])
def test_the_three_places_draw_both_figures_and_never_reach_the_fallback(name: str) -> None:
    d = pin(name)
    c = ra.classes(d)
    assert c is not None and len(c.groups) == 5 and c.appliances and c.activities and c.kinds
    html = "".join(ra.demand(rp.Doc(), d))
    assert html.count("<figure") == 2
    assert "could not be drawn" not in html and "made before" not in html
    annex = ra.annex(rp.Doc(), d)
    assert "could not be drawn" not in annex and annex.count("<table") == 3


@pytest.mark.parametrize("name", ["marlow", "riverbend", "market_town"])
def test_a_basket_need_not_match_its_group_s_stored_day_per_household(name: str) -> None:
    """Why the caption says the two need not match: the model scales a group's consumption, so
    units x W x hours is not the stored day per connected household."""
    p, c = PINS[name], ra.classes(pin(name))
    assert c is not None
    for group, day in c.groups:
        basket = sum(a.kwh_day for a in c.appliances if a.group == group)
        assert abs(basket - day / p["connected_year5"][group]) > 0.001, group
    html = "".join(ra.demand(rp.Doc(), pin(name)))
    assert "so it need not match the group&#x27;s stored day per household" in html


def test_a_drawing_failure_says_so_plainly_and_is_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(d: rp.RunData) -> None:
        raise KeyError("level_shares")

    monkeypatch.setattr(ra, "classes", broken)
    with caplog.at_level("WARNING", logger="gisele.api.report_appliances"):
        html = "".join(ra.demand(rp.Doc(), stored()))
        annex = ra.annex(rp.Doc(), stored())
    assert html == (
        "<p>Each class&#x27;s daily energy by appliance could not be drawn from this run&#x27;s "
        "stored files.</p>"
    )
    assert "Not computed" not in html
    assert "This annex could not be drawn from this run&#x27;s stored files." in annex
    assert sum("could not be drawn" in r.getMessage() for r in caplog.records) == 2
    d = run_data({("block4", "load_8760.parquet"): "stored"})
    assert "; the day by class above stands." in "".join(ra.demand(rp.Doc(), d))


def test_the_release_holds_back_a_small_group_s_day_and_shows_it_only_summed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    c0 = ra.classes(stored())
    assert c0 is not None
    granular = dict(ra.class_parts(c0))
    assert [p for p, _ in granular["Households"]] == ["25 W group", "100 W group"]
    monkeypatch.setattr(ra, "_protect", lambda d: True)
    monkeypatch.setattr(ra, "_held_back", lambda d, bundle, shapes: frozenset({"25 W", "100 W"}))
    c = ra.classes(stored())
    assert c is not None
    held = dict(ra.class_parts(c))["Households"]
    assert held == [("2 smaller groups, together", pytest.approx(48.0 + 72.0))]
    # a site that holds fewer than 3 households in all, or whose households can't be counted
    monkeypatch.setattr(ra, "_held_back", lambda d, bundle, shapes: None)
    c = ra.classes(stored())
    assert c is not None and dict(ra.class_parts(c))["Households"] == []
    assert "".join(ra.demand(rp.Doc(), stored())).count("<figure") == 2


def test_the_held_back_groups_are_household_types_own(monkeypatch: pytest.MonkeyPatch) -> None:
    from gisele.api import household_types as ht

    d = run_data({("block3", "households.parquet"): "stored"})
    asked: list[bool] = []

    def summary(data: bytes, bundle: str, year: int, shapes: Any, protect: bool = True) -> Any:
        asked.append(protect)
        return {
            "types": [
                {"type": "25 W", "few_households": False},
                {"type": "200 W", "few_households": True},
                {"type": "500 W", "few_households": True},
            ],
            "totals": {"few_households": False},
        }

    monkeypatch.setattr(ht, "summary", summary)
    assert ra._held_back(d, "central", None) == frozenset({"200 W", "500 W"})
    assert asked == [True]
    monkeypatch.setattr(
        ht, "summary", lambda *a, **k: {"types": [], "totals": {"few_households": True}}
    )
    assert ra._held_back(d, "central", None) is None
    assert ra._held_back(run_data({}), "central", None) is None


def test_each_class_takes_v8_s_colour_and_its_parts_its_shades() -> None:
    assert ra._shade(ra.CLASS_COLOUR["Households"], 0) == ("#8c564b", True)
    lighter, dark = ra._shade(ra.CLASS_COLOUR["Households"], 4)
    assert lighter != "#8c564b" and not dark
    assert ra._shade("#000000", 10)[0] == "#a3a3a3"


# v8's pages: the rows by page key


def v8_pin(name: str) -> rp.RunData:
    d = pin(name)
    d.run["params"] = {**d.run["params"], **{k: v for k, v in PINS[name]["params"].items() if v}}
    return d


@pytest.mark.parametrize("name", ["marlow", "riverbend", "market_town"])
def test_v8_appliances_stacks_the_basic_basket_and_reserves_the_hourly_stack(name: str) -> None:
    """C05 in v8's words: 80 and 56 Wh a day before the model scales consumption; P02 reserved."""
    html = "".join(ra.appliances(rp.Doc(), v8_pin(name)))
    assert html.count("<figure") == 1
    assert (
        "The basic (25 W) group&#x27;s basket, stacked by appliance: "
        "light bulb 80 and phone charger 56 Wh a day" in html
    )
    assert "before the model scales consumption" in html
    assert "Hourly load stacked by appliance: reserved." in html
    assert "Hours per day alone cannot locate a load in time." in html


def test_v8_groups_table_reads_households_by_group_with_the_release_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T05: the page's own summary, blanked as the release blanks it."""
    from gisele.api import household_types as ht

    seen: list[bool] = []

    def summary(data: bytes, bundle: str, year: int, shapes: Any, protect: bool = True) -> Any:
        seen.append(protect)
        return {
            "types": [
                {
                    "type": "25 W",
                    "households": 1326,
                    "few_households": False,
                    "connected": 708.0,
                    "kwh_year": 35061.4,
                },
                {
                    "type": "500 W",
                    "households": 2,
                    "few_households": True,
                    "connected": None,
                    "kwh_year": None,
                },
            ]
        }

    monkeypatch.setattr(ht, "summary", summary)
    d = run_data({("block3", "households.parquet"): "stored"})
    c = ra.classes(stored())
    assert c is not None
    html = ra.groups_table(rp.Doc(), d, c) or ""
    assert seen == [False]  # the granular view: the server's own switch decides
    assert "<td class='n'>708.0</td>" in html and "<td class='n'>35,061</td>" in html
    assert "<td class='n'>4.1</td>" in html  # 35,061 / 708 / 12
    assert "Not shown: fewer than 3 households" in html
    assert ra.groups_table(rp.Doc(), run_data({}), c) is None


@pytest.mark.parametrize(
    ("name", "label", "peak"),
    [
        ("marlow", "health: Clinic A", "peaks at 0.50 kW around 13:00"),
        ("riverbend", "school: Escola Primária de Riverbend", "peaks at"),
        ("market_town", "health: 6 listed facilities and any others of its kind", "peaks at"),
    ],
)
def test_v8_facilities_names_a_kind_by_its_one_facility_and_states_priority_service(
    name: str, label: str, peak: str
) -> None:
    """Marlow's health facility peaks at about 0.5 kW around 13:00 ; the
    priority-service switch is off at every place."""
    html = "".join(ra.facilities(rp.Doc(), v8_pin(name)))
    assert html.count("<figure") == 1
    assert f"{label} {peak}" in html.replace("&#x27;", "'")
    assert "Priority service for critical loads is off in this run" in html
    assert "no appliance list is kept for any facility" in html


@pytest.mark.parametrize("name", ["marlow", "riverbend", "market_town"])
def test_v8_demand_annex_gives_the_cases_band_and_reserves_low_and_high(name: str) -> None:
    """T27: the central case, the report scenario, with its median draw and P10 to P90; P09."""
    html = "".join(ra.demand_annex(rp.Doc(), v8_pin(name)))
    band = PINS[name]["block3"]["bundles"]["central"]["connected_households"]["band"]
    assert "central (the report scenario)" in html
    assert f"{band['p50']:,.0f} ({band['p10']:,.0f} to {band['p90']:,.0f})" in html
    assert "Complete low and high system cases: reserved." in html


@pytest.mark.parametrize("name", ["marlow", "riverbend", "market_town"])
def test_v8_appliance_annex_gives_the_baskets_the_basic_rows_and_its_day(name: str) -> None:
    """T28, T29 and C30: the full baskets, the basic group's rows, its complete day."""
    d = v8_pin(name)
    c = ra.classes(d)
    assert c is not None and c.activities and c.kinds
    html = "".join(ra.appliance_annex(rp.Doc(), d))
    # T28 and T29, then the old annex's activities and kinds
    assert html.count("<table") == 4 and html.count("<figure") == 1
    assert "The basic (25 W) group&#x27;s displayed daily inputs" in html
    assert "Each productive activity in year 5" in html and "Each kind of public building" in html
    assert "complete group profile, not an appliance-timing record" in html
    day = PINS[name]["block3"]["bundles"]["central"]["daily_by_class_kw"]["year5"][
        "households, 25 W"
    ]
    h = max(range(24), key=lambda k: day[k])
    assert f"highest at {day[h]:,.2f} kW around {h:02d}:00" in html


def numbers(html: str) -> set[str]:
    """Every figure a reader sees in a part of the report, as printed."""
    import html as h
    import re

    text = h.unescape(re.sub(r"<[^>]+>", " ", html))
    return set(re.findall(r"-?\d[\d,]*(?:\.\d+)?", text))


@pytest.mark.parametrize("name", ["marlow", "riverbend", "market_town"])
def test_v8_appliance_annex_keeps_every_number_of_the_old_annex(name: str) -> None:
    """So `annex()` can leave the page with no number lost: its baskets are T28's, and its
    activities and kinds tables move into the appliance annex."""
    d = v8_pin(name)
    old, new = numbers(ra.annex(rp.Doc(), d)), numbers("".join(ra.appliance_annex(rp.Doc(), d)))
    assert len(old) > 40
    assert old - new == set()


def test_v8_appliance_annex_keeps_the_activities_and_kinds_of_a_run_without_a_basket() -> None:
    """A run older than the baskets still stores its activities and public days, and the old
    annex listed them: the appliance annex does too, after its one line."""
    d = run_data({("block4", "business_cases.json"): CASES})
    c = ra.classes(d)
    assert c is not None and not c.appliances and c.activities and c.kinds
    html = "".join(ra.appliance_annex(rp.Doc(), d))
    assert "made before each group&#x27;s appliances were stored, so it lists no basket" in html
    assert html.count("<table") == 2
    assert numbers(ra.annex(rp.Doc(), d)) - numbers(html) == set()


def test_v8_pages_say_a_drawing_failure_plainly(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(d: rp.RunData) -> None:
        raise KeyError("x")

    monkeypatch.setattr(ra, "classes", broken)
    d = stored()
    assert "could not be drawn" in "".join(ra.appliances(rp.Doc(), d))
    assert "could not be drawn" in "".join(ra.facilities(rp.Doc(), d))
    assert "could not be drawn" in "".join(ra.appliance_annex(rp.Doc(), d))


def test_each_failed_part_notes_one_hole_so_the_report_is_not_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gisele.api import report_cache

    def broken(*a: Any, **k: Any) -> None:
        raise KeyError("x")

    d = stored()
    monkeypatch.setattr(ra, "classes", broken)
    for part, why in [
        (lambda: ra.demand(rp.Doc(), d), "the demand section's appliance figures: KeyError"),
        (lambda: [ra.annex(rp.Doc(), d)], "the appliance annex: KeyError"),
        (lambda: ra.appliances(rp.Doc(), d), "the appliances page: KeyError"),
        (lambda: ra.facilities(rp.Doc(), d), "the facilities' days: KeyError"),
        (lambda: ra.appliance_annex(rp.Doc(), d), "this annex: KeyError"),
    ]:
        with report_cache.watching() as holes:
            html = "".join(part())
        assert holes == [why]
        assert "could not be drawn" in html
    monkeypatch.undo()
    monkeypatch.setattr(ra, "cases_table", broken)
    with report_cache.watching() as holes:
        assert "could not be drawn" in "".join(ra.demand_annex(rp.Doc(), d))
    assert len(holes) == 1 and holes[0].endswith(": KeyError")
    monkeypatch.undo()
    monkeypatch.setattr(ra, "groups_table", broken)
    with report_cache.watching() as holes:
        html = "".join(ra.appliances(rp.Doc(), v8_pin("riverbend")))
    assert holes == ["the households by group: KeyError"]
    # a failure says so; it never claims the run keeps no record
    assert "The households by group could not be drawn" in html
    assert "keeps no record of its households by group" not in html


@pytest.mark.parametrize("name", ["marlow", "riverbend", "market_town"])
def test_the_pins_draw_every_part_with_no_hole(name: str) -> None:
    from gisele.api import report_cache

    d = v8_pin(name)
    with report_cache.watching() as holes:
        ra.demand(rp.Doc(), d)
        ra.annex(rp.Doc(), d)
        for page in (ra.appliances, ra.facilities, ra.demand_annex, ra.appliance_annex):
            page(rp.Doc(), d)
    assert holes == []


@pytest.mark.parametrize("name", ["marlow", "riverbend", "market_town"])
def test_each_reserved_slot_is_marked_once_so_a_placed_page_shows_it_once(name: str) -> None:
    d = v8_pin(name)
    page = "".join(ra.appliances(rp.Doc(), d))
    annex = "".join(ra.demand_annex(rp.Doc(), d))
    assert page.count("data-slot='P02'") == 1 and "data-slot='P09'" not in page
    assert annex.count("data-slot='P09'") == 1 and "data-slot='P02'" not in annex
    assert "<b>Hourly load stacked by appliance: reserved.</b>" in page
    assert "<b>Complete low and high system cases: reserved.</b>" in annex


def test_a_failed_part_rewinds_the_counts_and_its_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    """A part that printed a table, then failed, leaves no gap in the numbering and no source in
    Annex B without its caption."""

    def half(doc: rp.Doc, *a: Any) -> list[str]:
        doc.table(["a"], [["1"]], "drawn before the failure", "test")
        raise KeyError("x")

    d = v8_pin("riverbend")
    for target, call in [
        ("_facilities", lambda doc: ra.facilities(doc, d)),
        ("_appliance_annex", lambda doc: ra.appliance_annex(doc, d)),
        ("_demand", lambda doc: ra.demand(doc, d)),
        ("_annex", lambda doc: [ra.annex(doc, d)]),
        ("groups_table", lambda doc: ra.appliances(doc, d)),
    ]:
        monkeypatch.setattr(ra, target, half)
        doc = rp.Doc()
        doc.table(["b"], [["2"]], "before the part", "test")
        before = (doc.figs, doc.tabs, list(doc.sources))
        html = "".join(call(doc))
        if target == "groups_table":
            # the basket figure before the table stands; only the failed table is rewound
            assert doc.tabs == before[1] and doc.figs == before[0] + 1
            assert [s for s in doc.sources if s[1] == "drawn before the failure"] == []
        else:
            assert (doc.figs, doc.tabs, doc.sources) == before, target
        assert "could not be drawn" in html and "drawn before the failure" not in html
        monkeypatch.undo()


def nc_level() -> dict[str, Any]:
    """A 100 W basket where the climate has no cooling months: block 3 writes the fan with
    months "none" and no hours (`demand_breakdown`, regime NC)."""
    e = json.loads(json.dumps(END_USES))
    e["appliances"]["100 W"][2] = {
        "appliance": "fan",
        "units": 1,
        "rated_w": 50.0,
        "hours_day": {},
        "end_use": "cooling",
        "months": "none",
    }
    return e


def test_a_climate_with_no_cooling_months_draws_its_figures_and_annex() -> None:
    d = run_data(
        {("block3", "demand_end_uses.json"): nc_level(), ("block4", "business_cases.json"): CASES}
    )
    c = ra.classes(d)
    assert c is not None
    fan = next(a for a in c.appliances if a.name == "fan")
    assert fan.hours == (0.0,) * 12 and fan.kwh_day == 0.0 and ra._months_text(fan) == "none"
    html = "".join(ra.demand(rp.Doc(), d))
    assert html.count("<figure") == 2 and "could not be drawn" not in html
    annex = ra.annex(rp.Doc(), d)
    assert "could not be drawn" not in annex and "<td class=''>none</td>" in annex


def test_any_drawing_failure_is_caught_and_the_annex_never_fails_the_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(c: Any) -> Any:
        raise ZeroDivisionError("a figure")

    monkeypatch.setattr(ra, "classes_figure", broken)
    html = "".join(ra.demand(rp.Doc(), stored()))
    assert "could not be drawn from this run&#x27;s stored files." in html

    def worse(d: rp.RunData) -> Any:
        raise RuntimeError("anything")

    monkeypatch.setattr(ra, "_classes", worse)
    d = stored()
    assert "This annex could not be drawn" in ra.annex(rp.Doc(), d)


def test_a_class_figure_with_nothing_to_stack_is_not_drawn() -> None:
    block3 = {
        "bundles": {"central": {"daily_by_class_kw": {"year5": {"households, 25 W": [0.0] * 24}}}}
    }
    zero = {
        "levels": ["25 W"],
        "appliances": {
            "25 W": [
                {
                    "appliance": "fan",
                    "units": 1,
                    "rated_w": 50.0,
                    "hours_day": {},
                    "end_use": "cooling",
                    "months": "none",
                }
            ]
        },
    }
    d = run_data({("block3", "demand_end_uses.json"): zero}, {"block3": block3, "block4": {}})
    html = "".join(ra.demand(rp.Doc(), d))
    assert "<figure" not in html and "could not be drawn" not in html


def test_electric_cooking_is_a_households_part_where_the_run_has_it() -> None:
    block3 = json.loads(json.dumps(BLOCK3))
    block3["bundles"]["central"]["daily_by_class_kw"]["year5"]["electric cooking"] = [0.5] * 24
    d = run_data({("block3", "demand_end_uses.json"): END_USES}, {"block3": block3, "block4": {}})
    c = ra.classes(d)
    assert c is not None and c.cooking_kwh_day == pytest.approx(12.0)
    assert ("electric cooking", pytest.approx(12.0)) in dict(ra.class_parts(c))["Households"]


def test_the_basket_carries_block_3_s_own_tag() -> None:
    tagged = {**END_USES, "tag": "proxy"}
    d = run_data({("block3", "demand_end_uses.json"): tagged}, {"block3": BLOCK3, "block4": {}})
    c = ra.classes(d)
    assert c is not None and c.basket_tag == "P"
    assert f"{END_USES['basket_source']} (P)" in "".join(ra.demand(rp.Doc(), d))


def test_each_case_without_a_basket_says_what_the_run_holds() -> None:
    not_stored = {"version": 1, "status": "not_stored", "reason": "x"}
    d = run_data({("block3", "demand_end_uses.json"): not_stored}, {"block3": BLOCK3, "block4": {}})
    c = ra.classes(d)
    assert c is not None and c.basket_state == "not_stored"
    html = "".join(ra.demand(rp.Doc(), d))
    # the stored households' and public bars still draw
    assert html.count("<figure") == 1
    assert "Block 3 recorded that it could not store this run&#x27;s appliance lists" in html
    none = run_data({}, {"block4": {}})
    assert ra.classes(none) is None
    assert "keeps no stored demand step" in "".join(ra.demand(rp.Doc(), none))


def test_a_held_back_group_without_its_stored_day_drops_the_segment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ra, "_protect", lambda d: True)
    monkeypatch.setattr(ra, "_held_back", lambda d, bundle, shapes: frozenset({"100 W", "200 W"}))
    c = ra.classes(stored())  # the fixture stores no 200 W day
    assert c is not None
    assert dict(ra.class_parts(c))["Households"] == [("25 W group", pytest.approx(48.0))]


def test_the_stored_files_are_read_once_a_report() -> None:
    d = stored()
    calls: list[str] = []
    read = d.read

    def counting(name: str) -> Any:
        calls.append(name)
        return read(name)

    d.read = counting  # type: ignore[method-assign]
    doc = rp.Doc()
    ra.demand(doc, d)
    ra.annex(doc, d)
    assert calls.count("block3") == 1
