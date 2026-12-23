"""Block 3 keeps each bundle's connected households' monthly kWh, pooled over draws, from which the
monthly payment per household at any tariff is read."""

from __future__ import annotations

import pytest

from gisele.core.block3 import model as m
from tests.core.test_block3 import OFFER, _run


def test_the_connected_households_kwh_quantiles_are_kept_and_ordered() -> None:
    b = _run(OFFER).bundles["central"]
    k = b.household_kwh_month
    assert k is not None and list(k.quantiles) == ["p10", "p20", "p50", "p80", "p90"]
    q = list(k.quantiles.values())
    assert q == sorted(q) and q[0] > 0
    assert k.draws == 200 and k.household_draws > 0
    # the mean per connection sits inside the households' spread
    assert q[0] <= float(b.kwh_per_connection_month.value) <= q[-1]


def test_a_higher_tariff_never_raises_the_median_household_kwh() -> None:
    low = _run(OFFER).bundles["central"].household_kwh_month
    high = (
        _run(OFFER.model_copy(update={"tariff_usd_per_kwh": 0.6}))
        .bundles["central"]
        .household_kwh_month
    )
    assert low is not None and high is not None
    assert high.quantiles["p50"] <= low.quantiles["p50"]


def test_no_connected_household_keeps_no_quantiles() -> None:
    offer = m.Offer(tariff_usd_per_kwh=0.14, connection_fee_usd=1e6)
    b = _run(offer, draws=20).bundles["central"]
    assert float(b.connected_households.value) == pytest.approx(0.0)
    assert b.household_kwh_month is None
