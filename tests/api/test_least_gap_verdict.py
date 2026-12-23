"""The loop's never-meet result in words: why no tariff covers the cost, and the tariff at which the
gap is least with the gap there."""

from __future__ import annotations

from gisele.api.affordability import least_gap_verdict


def test_the_verdict_names_why_and_where_the_gap_is_least() -> None:
    inside = least_gap_verdict(0.684, 0.816, interior=True, priced_out=False)
    assert inside.startswith("No tariff covers cost: use falls faster than tariff rises.")
    assert "least at USD 0.684/kWh" in inside and "USD 0.132/kWh above the tariff" in inside
    offer = least_gap_verdict(0.14, 1.862, interior=True, priced_out=False, at_offer=True)
    assert "least at the offer, USD 0.140/kWh" in offer and offer.endswith("widens above it.")
    # at the ceiling the gap is still narrowing: the verdict says where the loop stops
    top = least_gap_verdict(1.5, 2.649, interior=False, priced_out=False)
    assert top.startswith("No tariff up to USD 1.500/kWh, the top of block 3's curve,")
    assert "use falls faster" not in top and "USD 1.149/kWh above the tariff" in top
    out = least_gap_verdict(1.2, 1.5, interior=False, priced_out=True)
    assert out.startswith("No tariff covers cost before households are priced out at USD 1.200")
    assert "no tariff recovers" in least_gap_verdict(0.5, None, interior=True, priced_out=False)
