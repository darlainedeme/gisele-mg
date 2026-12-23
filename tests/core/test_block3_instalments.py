"""Debt is optional beside cash, with no central WTP uplift."""

import numpy as np
import pytest

from gisele.core.block3 import model as m
from tests.core.test_block3 import OFFER, _run


@pytest.mark.parametrize("structure", list(m.Structure))
def test_twelve_months_never_reduce_take_up_at_any_price(structure: m.Structure) -> None:
    rng = np.random.default_rng(92)
    conn = m.draw_connection_wtp(rng, (4, 500))
    budgets = rng.uniform(0, 50, conn.shape)
    desired = rng.integers(0, 5, conn.shape)
    tenant = rng.random(conn.shape) < 0.2
    extra = rng.uniform(0, 100, conn.shape[1])
    for tariff in (0.0, 0.1, 0.4, 1.5):
        for fee in (0.0, 10.0, 60.0, 150.0, 400.0, 1000.0):
            offer = m.Offer(structure=structure, tariff_usd_per_kwh=tariff, connection_fee_usd=fee)
            cash = m.decide(offer, conn, budgets, desired, tenant, extra_price=extra)
            both = m.decide(
                offer.model_copy(update={"instalment_months": 12}),
                conn,
                budgets,
                desired,
                tenant,
                extra_price=extra,
            )
            assert np.all(both.connected >= cash.connected), (tariff, fee)
            # With lambda 1 and no observed cash liquidity constraint, debt cannot add
            # acceptance. Each household can also keep its cash level and use exactly.
            assert np.array_equal(both.connected, cash.connected)
            assert np.array_equal(both.level, cash.level)
            assert np.array_equal(both.kwh_month, cash.kwh_month)


@pytest.mark.parametrize("structure", list(m.Structure))
def test_unattractive_debt_keeps_cash_and_its_service(structure: m.Structure) -> None:
    offer = m.Offer(structure=structure, tariff_usd_per_kwh=0.2, connection_fee_usd=1000.0)
    conn = np.array([[2000.0, 0.0]])
    budgets = np.array([[10.0, 10.0]])
    desired, tenant = np.array([[4, 4]]), np.array([[False, False]])
    cash = m.decide(offer, conn, budgets, desired, tenant)
    both = m.decide(
        offer.model_copy(update={"instalment_months": 12}), conn, budgets, desired, tenant
    )
    assert cash.connected.tolist() == [[True, False]]
    assert np.array_equal(both.connected, cash.connected)
    assert np.array_equal(both.kwh_month, cash.kwh_month)
    assert both.financed is not None and not both.financed.any()


def test_finance_checks_repayment_and_records_the_chosen_path() -> None:
    offer = m.Offer(
        tariff_usd_per_kwh=0.2, connection_fee_usd=120.0, wiring_usd=0.0, instalment_months=12
    )
    bill = offer.level_prices()[0]
    # Finance costs USD 8/month. Explicit legacy uplift makes W=100 eligible for
    # finance only. The fourth household must also finance USD 120 of extra wiring.
    conn = np.array([[200.0, 100.0, 100.0, 200.0]])
    budget = np.array([[bill + 8, bill + 8, bill + 7.99, bill + 15.99]])
    dec = m.decide(
        offer,
        conn,
        budget,
        np.zeros((1, 4), int),
        np.zeros((1, 4), bool),
        {**m.DEFAULTS, "instalment_wtp_multiplier": 1.5},
        extra_price=np.array([0.0, 0.0, 0.0, 120.0]),
    )
    assert dec.connected.tolist() == [[True, True, False, False]]
    assert dec.financed is not None
    assert dec.financed.tolist() == [[True, True, False, False]]
    # The central offer never accepts W=100 at P=120, whatever the term.
    for months in (0, 3, 6, 12, 60):
        assert m.instalment_multiplier(months) == 1.0
    central = m.decide(offer, conn, budget, np.zeros((1, 4), int), np.zeros((1, 4), bool))
    assert central.connected.tolist() == [[True, False, False, True]]


def test_demand_curves_and_payment_counts_keep_the_cash_take_up() -> None:
    cash = _run(OFFER, draws=40)
    both = _run(OFFER.model_copy(update={"instalment_months": 12}), draws=40)
    a, b = cash.bundles["central"], both.bundles["central"]
    assert b.affordability_tariff == a.affordability_tariff
    assert b.affordability_fee == a.affordability_fee
    assert b.connection_share == a.connection_share
    paths = b.sensitivities["connection_payments"]
    assert paths["cash"].value + paths["instalments"].value > 0
    cash_counts = np.zeros(40, int)
    finance_counts = np.zeros(40, int)
    for household in paths["by_household"]:
        assert set(household["cash_draws"]).isdisjoint(household["instalment_draws"])
        cash_counts[household["cash_draws"]] += 1
        finance_counts[household["instalment_draws"]] += 1
    assert np.median(cash_counts) == paths["cash"].value
    assert np.median(finance_counts) == paths["instalments"].value
    assert np.median(cash_counts + finance_counts) == b.connected_households.value
    assert both.offer["instalment_wtp_multiplier"].value == 1.0
    assert both.parameters["instalment_wtp_multiplier"].value == 1.0
