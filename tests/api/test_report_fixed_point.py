"""The report on a run whose loop meets at a fixed point: it reads the fixed point, as the verdict
does, instead of saying the loop did not reach a verdict."""

from __future__ import annotations

import html
import json
import pathlib
import re
from typing import Any

import shapely

from gisele.api import report as rp

FIXTURE = pathlib.Path(__file__).parents[1] / "fixtures" / "affordability_loop.json"
# the fixture was stored before the grant headline: its figures are the shortfall's
SHORT = "the present value of the tariff shortfall on billed sales"
SITE = shapely.box(34.0, -19.5, 34.02, -19.48)


def village() -> dict[str, Any]:
    out: dict[str, Any] = json.loads(FIXTURE.read_text())["outputs"]
    return out


def run_data(outs: dict[str, Any], lens: str = "planner") -> rp.RunData:
    return rp.RunData(
        run={"run_id": "r_20260101000000_0000e8a0", "params": {}, "git_sha": "0000000"},
        site={"geom": shapely.geometry.mapping(SITE), "site_card": {"name": "Riverbend"}},
        read=outs.get,
        file=lambda step, name: None,
        layer=lambda step, name: None,
        lens=lens,
        generated="now",
    )


def text_of(page: str, section: str) -> str:
    """A section's words without its tags."""
    part = page.split(f"<section id='{section}'")[1].split("</section>")[0]
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", part))


def test_the_fixture_is_a_fixed_point_under_both_lenses() -> None:
    outs = village()
    for lens in ("planner", "investor"):
        aff = outs[f"affordability@{lens}"]
        assert aff["status"] == "fixed_point" and aff["least_subsidy"] is None
        assert aff["statement"] is None and aff["fixed_point"]["tariff_usd_kwh"] > 0


def test_the_headline_reads_the_fixed_point() -> None:
    model, _ = rp.build(run_data(village()))
    h = model["headline"]
    assert h["kind"] == "fixed_point"
    assert h["tariff"] == 0.6 and h["subsidy"] == 5.05
    assert h["connections"] == 380.0 and h["share"] == 0.475
    assert h["cost_reflective"] == 0.602
    # the affordable ceiling is block 9's, as on a run whose loop never meets
    assert h["bound"] == 0.15


def test_the_summary_says_where_price_and_uptake_meet() -> None:
    _, page = rp.build(run_data(village()))
    assert "did not reach a verdict" not in page
    summary = text_of(page, "summary")
    assert (
        "At the affordable tariff of 0.15 USD/kWh, a solar mini-grid at Riverbend would serve "
        f"about 400 connections, with {SHORT} of USD 1,035 per connection. Price and uptake "
        "meet at 0.60 USD/kWh, the tariff that covers the cost: about 380 connections there, "
        f"with {SHORT} of USD 5 per connection." in summary
    )
    assert rp.BEFORE_GRANT in summary
    assert (
        "Recovering every cost from customers would take 0.60 USD/kWh, above what households "
        "here can pay (the affordable ceiling is 0.15 USD/kWh)." in summary
    )
    # no curve to draw: the box says why instead of a missing search
    assert "price and uptake meet at 0.60 USD/kWh, so the loop searches no range" in summary
    assert "Not computed in this run: the affordability search" not in page


def test_section_8_compares_both_lenses_at_the_affordable_tariff_and_their_fixed_points() -> None:
    _, page = rp.build(run_data(village()))
    business = page.split("<section id='business'")[1].split("</section>")[0]
    # each row opens with its tag, <tr data-tag='...'>
    trs = re.findall(r"<tr[^>]*>(.*?)</tr>", business)
    rows = {
        r[0].split(" ")[0]: r[1:]
        for r in (re.findall(r"<td[^>]*>(.*?)</td>", tr) for tr in trs)
        if r
    }
    # the affordable tariff, the subsidy and connections there, then where price and uptake
    # meet: a surplus is a negative subsidy here
    # no grant on a study stored before it, the shortfall under its label
    assert rows["planner"][:5] == [
        "0.15 USD/kWh",
        "n/a",
        "USD 1,035",
        "400",
        f"0.60 USD/kWh, {SHORT} USD 5",
    ]
    assert rows["investor"][:5] == [
        "0.15 USD/kWh",
        "n/a",
        "USD 1,643",
        "400",
        f"1.30 USD/kWh, {SHORT} USD -16",
    ]


def test_a_surplus_reads_as_one_not_as_a_negative_subsidy() -> None:
    _, page = rp.build(run_data(village(), lens="investor"))
    summary = text_of(page, "summary")
    assert (
        "Price and uptake meet at 1.30 USD/kWh, the tariff that covers the cost: about 340 "
        "connections there, with a surplus: customers would pay about USD 16 per connection "
        f"more than it costs, in present value ({SHORT} below zero)." in summary
    )
    # the key figures keep the number, a negative subsidy, as section 8's table does
    verdict = page.split("<div class='verdict'>")[1].split("</div>")[0]
    assert "USD -16" not in verdict


def test_a_cost_within_the_ceiling_is_not_called_above_it() -> None:
    outs = village()
    outs["block9@planner"] = {"tariffs": {"affordable": {"tariff_usd_kwh": 0.75}}}
    _, page = rp.build(run_data(outs))
    summary = text_of(page, "summary")
    assert (
        "Recovering every cost from customers would take 0.60 USD/kWh, within what "
        "households here can pay (the affordable ceiling is 0.75 USD/kWh)." in summary
    )


def test_a_run_whose_loop_never_meets_reads_the_smallest_subsidy_as_before() -> None:
    outs = village()
    aff = dict(outs["affordability@planner"])
    aff.update(
        status="never_meet",
        fixed_point=None,
        least_subsidy={
            "tariff_usd_kwh": 0.151,
            "subsidy_pv_per_connection_usd": 966.0,
            "connection_share_p50": 0.5,
            "cost_reflective_usd_kwh": 0.55,
            "at": {"connections_year5": 400.0},
        },
    )
    outs["affordability@planner"] = aff
    model, page = rp.build(run_data(outs))
    assert model["headline"]["kind"] == "least_subsidy"
    summary = text_of(page, "summary")
    # the headline at the affordable tariff, and the smallest subsidy where it is lower
    assert (
        "At the affordable tariff of 0.15 USD/kWh, a solar mini-grid at Riverbend would serve "
        f"about 400 connections, with {SHORT} of USD 1,035 per connection." in summary
    )
    assert (
        "The smallest present value of the tariff shortfall on billed sales among affordable "
        "tariffs is about USD 966 per connection, at 0.15 USD/kWh." in summary
    )
    assert "Price and uptake meet" not in summary


def test_a_run_stored_before_the_affordable_point_reads_as_before() -> None:
    outs = village()
    for lens in ("planner", "investor"):
        aff = dict(outs[f"affordability@{lens}"])
        aff.pop("at_affordable")
        outs[f"affordability@{lens}"] = aff
    _, page = rp.build(run_data(outs))
    summary = text_of(page, "summary")
    assert (
        "Price and uptake meet at 0.60 USD/kWh: a solar mini-grid at Riverbend would serve about "
        f"380 connections there, with {SHORT} of USD 5 per connection." in summary
    )
    assert "At the affordable tariff" not in summary


def key_box(page: str) -> dict[str, tuple[str, str]]:
    """The key box's rows: label to (value, which model sized it)."""
    box = page.split("<table class='keybox'>")[1].split("</table>")[0]
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", box):
        th = re.search(r"<th>(.*?)</th>", row)
        n = re.search(r"<td class='n'>(.*?)</td>", row)
        by = re.search(r"<td class='by'>(.*?)</td>", row)
        assert th and n and by, row  # every row names its sizing
        out[html.unescape(th.group(1))] = (html.unescape(n.group(1)), html.unescape(by.group(1)))
    return out


def test_the_key_figures_lead_with_the_subsidy_at_the_affordable_tariff() -> None:
    _, page = rp.build(run_data(village()))
    rows = key_box(page)
    ceiling = "preview, at the ceiling"
    assert rows[f"{SHORT[0].upper()}{SHORT[1:]}, per connection at the affordable tariff"] == (
        "USD 1,035",
        ceiling,
    )
    assert "Grant per connection at the affordable tariff (present value)" not in rows
    assert rows["Connections at the affordable tariff (year 5)"] == ("400", ceiling)
    meet = "preview, where price and uptake meet"
    assert rows["Where price and uptake meet (covers the cost)"] == (
        f"0.60 USD/kWh, {SHORT} USD 5",
        meet,
    )
    assert rows["Cost-reflective tariff"][1] == meet
    assert rows["PV array"] == ("90 kWp", "preview, at the offer")
    assert rows["Capital cost"][1] == "preview, at the offer"
    assert rows["Affordable tariff (ceiling)"][1] == "not sized"
    # the old headline row, the loop's point as the subsidy, is gone
    assert "Subsidy per connection (present value)" not in rows


def test_on_microgridspys_sizing_the_key_box_names_both_models() -> None:
    """A run on MicroGridsPy's sizing: the ceiling's rows stay the preview's, the loop's point's
    rows are MicroGridsPy's, each row says which."""
    data = run_data(village())
    data.engine = "mgpy"
    rows = key_box(rp.build(data)[1])
    by = {label: sized for label, (_, sized) in rows.items()}
    assert by["Connections at the affordable tariff (year 5)"] == "preview, at the ceiling"
    assert by[f"{SHORT[0].upper()}{SHORT[1:]}, per connection at the affordable tariff"] == (
        "preview, at the ceiling"
    )
    for label in ("PV array", "Capital cost", "Cost-reflective tariff"):
        assert by[label] == "MicroGridsPy, where price and uptake meet", label
    assert by["Where price and uptake meet (covers the cost)"] == (
        "MicroGridsPy, where price and uptake meet"
    )


def test_the_report_carries_its_form_as_report_7() -> None:
    _, page = rp.build(run_data(village()))
    assert rp.REPORT_VERSION == "report/20"
    assert "report/20" in page
    assert "Household entrepreneurs:" not in page


def test_the_affordable_figures_are_read_before_microgridspys_swap() -> None:
    outs = village()
    stored = outs.get
    swapped = dict(outs)
    for lens in ("planner", "investor"):
        aff = dict(swapped[f"affordability@{lens}"])
        aff["at_affordable"] = None  # MicroGridsPy's swap keeps no affordable point
        swapped[f"affordability@{lens}"] = aff
    data = run_data(swapped)
    data.stored_read = stored
    h = rp.headline(data)
    assert (h["affordable_tariff"], h["affordable_subsidy"]) == (0.15, 1034.59)
