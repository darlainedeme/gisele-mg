"""Its energy reaches the kWh, ARPU and connections, so it must reach the hourly load block 6 sizes
on and block 9's energy revenue too: a connected household takes at least level 0, as the blocks
branch does, and the year's hourly residential energy equals the billed energy."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block3 import model as m
from tests.core.test_block3 import _run

# USD 1.5 a kWh puts the first level (25 W, 3.03 kWh a month) at USD 4.55 a month, so a
# household with USD 1.5 to 4.55 a month clears the 1 kWh lifeline but not the first level
LOW = m.Offer(
    tariff_usd_per_kwh=1.5,
    connection_fee_usd=5.0,
    structure=m.Structure.PER_KWH,
    lifeline_kwh_month=1.0,
)


def _decide(offer: m.Offer, monthly_usd: list[float]) -> m.Decision:
    n = len(monthly_usd)
    return m.decide(
        offer,
        conn_wtp=np.full((1, n), 1000.0),
        monthly_wtp=np.array([monthly_usd]),
        desired_level=np.full((1, n), 2),
        tenant=np.zeros((1, n), dtype=bool),
    )


def test_a_household_between_the_lifeline_and_the_first_level_takes_level_zero() -> None:
    kwh0 = float(LOW.monthly_kwh()[0])
    assert kwh0 > 1.0
    # USD 1.0 a month misses the lifeline (USD 1.5); USD 2 and 3 buy 1.33 and 2 kWh, under
    # the first level; USD 10 buys 6.67 kWh, above it
    dec = _decide(LOW, [1.0, 2.0, 3.0, 10.0])
    assert dec.connected.tolist() == [[False, True, True, True]]
    assert dec.kwh_month[0, 1] == pytest.approx(2.0 / 1.5)
    assert dec.kwh_month[0, 2] == pytest.approx(2.0)
    assert dec.level[0, 0] == -1
    # every connected household holds a level, and the two under the first level hold level 0
    assert (dec.level[dec.connected] >= 0).all()
    assert dec.level[0, 1] == 0 and dec.level[0, 2] == 0
    # so the energy by level, as block 3 shapes the hourly load, adds up to what is billed
    by_level = sum(
        np.where(dec.level == k, dec.kwh_month, 0.0).sum() for k in range(len(LOW.blocks))
    )
    assert by_level == pytest.approx(dec.kwh_month.sum())


def test_without_a_lifeline_below_the_first_level_nothing_moves() -> None:
    """The default offer is hybrid with no lifeline; a per-kWh offer with no lifeline, or
    one at or above the first level, never bills a use under the first level."""
    for offer in (
        m.Offer(tariff_usd_per_kwh=1.5, connection_fee_usd=5.0),
        m.Offer(tariff_usd_per_kwh=1.5, connection_fee_usd=5.0, structure=m.Structure.PER_KWH),
        m.Offer(
            tariff_usd_per_kwh=1.5,
            connection_fee_usd=5.0,
            structure=m.Structure.PER_KWH,
            lifeline_kwh_month=4.0,
        ),
    ):
        dec = _decide(offer, [1.0, 2.0, 3.0, 5.0, 10.0])
        assert (dec.kwh_month[dec.connected] >= float(offer.monthly_kwh()[0]) - 1e-12).all()
        assert (dec.level[dec.connected] >= 0).all()


@pytest.mark.parametrize("offer", [LOW, LOW.model_copy(update={"lifeline_kwh_month": None})])
def test_the_hourly_residential_year_holds_the_billed_energy(offer: m.Offer) -> None:
    """Block 3 stores the hourly year of the draws at the 10th, 50th and 90th percentile of
    residential energy, before the ramp and growth, and each draw's billed residential kWh
    by year. Year 1's billed kWh is the hourly year times year 1's factor."""
    r = _run(offer, draws=50)
    billed = np.asarray(r.draws["central"]["residential_kwh"])[:, 0]
    series = r.series["central"]
    factor = float(np.asarray(series["factor"])[0])
    order = np.argsort(billed, kind="stable")
    n = len(billed)
    for q, key in ((0.1, "p10"), (0.5, "p50"), (0.9, "p90")):
        draw = int(order[min(n - 1, round(q * (n - 1)))])
        hourly = float(np.sum(series[key])) * factor
        assert hourly == pytest.approx(billed[draw], rel=1e-9), key
