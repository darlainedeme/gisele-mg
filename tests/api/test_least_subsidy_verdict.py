"""The never-meet sentence with the smallest subsidy, the twin of the page's `leastSubsidyText`
(packages/web/src/pages/loop.tsx): the same words from the same fields, the figures from the
verdict's point on the sizing shown."""

from __future__ import annotations

from gisele.api.affordability import (
    affordable_basis,
    least_subsidy_headline,
    statement_text,
    with_range,
)

# a point with the grant per connection, the tariff shortfall beside it
POINT = {
    "grant_per_connection_usd": 1046.27,
    "subsidy_pv_per_connection_usd": 1162.52,
    "cost_reflective_usd_kwh": 3.86861,
}
SHORT = "the present value of the tariff shortfall on billed sales"


def test_the_whole_range_smallest_at_the_ceiling() -> None:
    st = {
        "id": "least_subsidy",
        "where": "ceiling",
        "tariff_usd_kwh": 1.5,
        "end": "ceiling",
        "flat": False,
        "second_usd_kwh": None,
        "tie_share": 0.1,
        "bound_usd_kwh": None,
    }
    assert statement_text(st, POINT) == (
        "No tariff up to USD 1.500/kWh, the top of block 3's curve, covers cost. The grant "
        "is smallest there and still falls: USD 1046 per connection in present value over "
        f"the project's life ({SHORT}: USD 1163 per connection), where the system needs USD "
        "3.869/kWh, USD 2.369/kWh above the tariff."
    )
    # a point stored before the grant headline: its shortfall alone, under its label
    old = {k: v for k, v in POINT.items() if k != "grant_per_connection_usd"}
    assert statement_text(st, old) == (
        "No tariff up to USD 1.500/kWh, the top of block 3's curve, covers cost. The present "
        "value of the tariff shortfall on billed sales is smallest there and still falls: USD "
        "1163 per connection over the project's life, where the system needs USD 3.869/kWh, "
        "USD 2.369/kWh above the tariff."
    )


def test_the_headline_at_or_below_the_affordable_tariff_with_the_whole_range_beside() -> None:
    """The first sentence is the headline's alone (the tariff, the subsidy per connection and the
    share connecting), and the whole range's smallest only adds a last sentence when its step has
    landed."""
    st = {
        "id": "least_subsidy",
        "where": "affordable",
        "tariff_usd_kwh": 0.5346,
        "connection_share_p50": 0.4529,
        "end": "ceiling",
        "flat": False,
        "second_usd_kwh": None,
        "tie_share": 0.1,
        "bound_usd_kwh": 0.5346,
        "unbounded": {"where": "ceiling", "tariff_usd_kwh": 1.5, "end": "ceiling"},
        "range": "pending",
    }
    point = {
        "grant_per_connection_usd": 701.4,
        "subsidy_pv_per_connection_usd": 769.03,
        "cost_reflective_usd_kwh": 1.20778,
    }
    headline = (
        "At or below the affordable tariff, the grant is smallest at the affordable tariff "
        "itself, USD 0.535/kWh, and still falls there: USD 701 per connection in present value "
        f"over the project's life ({SHORT}: USD 769 per connection), with 45.3% of households "
        "connecting. No tariff covers cost: "
        "there the system needs USD 1.208/kWh, USD 0.673/kWh above the tariff."
    )
    text = statement_text(
        st, point, {"grant_per_connection_usd": 190.5, "subsidy_pv_per_connection_usd": 211.88}
    )
    assert text == (
        f"{headline} Without that bound it is smallest at USD 1.500/kWh, the top of block 3's "
        "curve, and still falls there: USD 190 per connection."
    )
    # on another sizing than the one the whole range was read on, no figure for it
    assert (statement_text(st, point) or "").endswith(
        "Without that bound it is smallest at USD 1.500/kWh, the top of block 3's curve, and "
        "still falls there."
    )
    # before the whole range's step lands, the verdict is the headline's, complete
    assert statement_text({**st, "unbounded": None}, point) == headline


def test_the_bound_is_said_in_one_sentence() -> None:
    """The affordable tariff is the highest at which the standard package costs no more than 5%
    of the site's median household's consumption."""
    rule = {
        "basis": "consumption",
        "share_of_consumption": 0.05,
        "package_kwh_year": 365.0,
        "consumption_usd_month": 94.99,
    }
    assert affordable_basis(rule, 0.1561, 0.1561, 1.5) == (
        "at or below USD 0.156/kWh, the affordable tariff, the highest at which 365 kWh a year "
        "costs no more than 5% of the site's median household's consumption (USD 94.99 a month)"
    )
    assert affordable_basis({"share_of_offer": 0.9}, 1.1006, 1.1006, 1.5) == (
        "at or below USD 1.101/kWh, the affordable tariff, the highest tariff that loses no "
        "more than a tenth of the households who would connect at the offer (block 3's "
        "take-up, P50): a placeholder"
    )
    assert affordable_basis(rule, None, None, 1.5).startswith(
        "no bound: block 3's curve gives no affordable tariff"
    )
    assert "is outside the range searched" in affordable_basis(rule, None, 1.6, 1.5)


def test_the_words_with_no_figure_name_where_the_whole_range_smallest_sits() -> None:
    """The headline's step can only say why no tariff covers cost."""
    head = {
        "verdict": least_subsidy_headline("interior"),
        "least_subsidy": {"range": "pending", "curve": [], "scan": []},
        "statement": {"id": "least_subsidy"},
    }
    assert with_range(head, None)["verdict"] == head["verdict"]
    assert with_range(head, {"status": "failed"}, "failed")["verdict"] == head["verdict"]
    for where, words in (
        ("ceiling", "No tariff up to the top of block 3's curve covers cost."),
        ("priced_out", "No tariff covers cost before households are priced out."),
        ("interior", "No tariff covers cost: use falls faster than tariff rises."),
        ("floor", "No tariff covers cost: use falls faster than tariff rises."),
    ):
        got = with_range(head, {"status": "computed", "where": where, "curve": [], "scan": []})
        assert got["verdict"] == words, where
    # an output from before `where` names it from the whole range's smallest
    older = {"status": "computed", "unbounded": {"where": "ceiling"}, "curve": [], "scan": []}
    assert with_range(head, older)["verdict"] == least_subsidy_headline("ceiling")
    # nothing says where: the headline's words stand
    assert with_range(head, {"status": "computed"})["verdict"] == head["verdict"]
