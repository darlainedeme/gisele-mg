"""Instalments carry the fee and the household's wiring.

The take-up decision weighs the fee plus the wiring the household pays, spread over the
instalment months. The schedule now carries the same: the household pays the upfront share
of both at connection and the rest in equal months, and the operator, who pays the installer,
fronts what is not paid yet (the financing gap) and carries it at block 9's rate for the lens.
With 0 months, the default, nothing changes.
"""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block3 import model as m3
from gisele.core.block9 import cashflow as cf
from tests.core.test_block9 import _case, _demand

FEE, WIRING = 20.0, m3.DEFAULT_WIRING_USD  # USD 145 at 2025 prices


@pytest.mark.parametrize("months", [1, 6, 12, 24, 60])
@pytest.mark.parametrize("upfront", [None, 0.0, 0.5])
def test_the_household_pays_the_fee_and_its_wiring_over_the_months(
    months: int, upfront: float | None
) -> None:
    """Block 3's offer: the payment at connection plus the months' payments is the fee plus
    the wiring the household pays, the price the take-up decision weighs."""
    offer = m3.Offer(
        tariff_usd_per_kwh=0.2,
        connection_fee_usd=FEE,
        wiring_usd=WIRING,
        instalment_months=months,
        upfront_share=upfront,
    )
    share = 0.2 if upfront is None else upfront  # the parameter's 20% when the offer says none
    assert offer.paid_upfront_share() == pytest.approx(share)
    assert offer.upfront() == pytest.approx(share * (FEE + WIRING))
    assert offer.upfront() + months * offer.instalment() == pytest.approx(FEE + WIRING)
    assert offer.upfront() + months * offer.instalment() == pytest.approx(offer.effective_price())
    # a homestead's other buildings: the price passed in is the one spread
    assert offer.upfront(price=200.0) + months * offer.instalment(price=200.0) == pytest.approx(
        200.0
    )


def test_without_instalments_the_household_pays_everything_at_connection() -> None:
    offer = m3.Offer(tariff_usd_per_kwh=0.2, connection_fee_usd=FEE, upfront_share=0.3)
    assert offer.paid_upfront_share() == 1.0
    assert offer.upfront() == pytest.approx(FEE + m3.DEFAULT_WIRING_USD)
    assert offer.instalment() == 0.0


def test_the_subsidised_wiring_spreads_only_the_households_part() -> None:
    offer = m3.Offer(
        tariff_usd_per_kwh=0.2,
        connection_fee_usd=FEE,
        wiring_usd=WIRING,
        wiring_payer=m3.WiringPayer.SUBSIDISED,
        wiring_subsidy_share=0.5,
        instalment_months=12,
    )
    assert offer.upfront() + 12 * offer.instalment() == pytest.approx(FEE + WIRING / 2)


# ------------------------------------------------------------------ block 9's cash flow


def _tariff(months: int, **kw: float) -> cf.Tariff:
    base: dict[str, float] = {
        "connection_fee": FEE,
        "wiring_usd": WIRING,
        "upfront_share": 0.2 if months else 1.0,
        "instalment_default": 0.1,
    }
    base.update(kw)
    return cf.Tariff(household=0.4, productive=0.4, public=0.4, instalment_months=months, **base)


def _annual(tariff: cf.Tariff, lens: str = "investor", **finance: float) -> cf.Annual:
    """The hand-built case with the tariff indexed to local prices, so the fee and the gap,
    which follow the tariff's indexation, keep their real value year after year."""
    case = _case(**finance) if finance else _case()
    f = cf.Finance(**{**case.finance.__dict__, "lens": lens})
    cur = cf.Currency(**{**case.currency.__dict__, "indexation": "local_cpi"})
    return cf.annual(_demand(), case.costs, tariff, case.collection, cur, f)


def test_the_monthly_payment_times_the_months_is_the_fee_and_wiring_after_upfront() -> None:
    for months in (1, 12, 36):
        t = _tariff(months)
        assert months * cf.monthly_payment(t) == pytest.approx(0.8 * (FEE + WIRING))
        assert t.upfront_share * (FEE + WIRING) + months * cf.monthly_payment(t) == pytest.approx(
            FEE + WIRING
        )
    assert cf.monthly_payment(_tariff(0)) == 0.0


def test_the_operator_fronts_the_gap_of_every_new_household() -> None:
    """The gap the operator fronts each year is the fee and wiring after the upfront share
    of each household connecting that year; over the project, of every household."""
    a = _annual(_tariff(12))
    new_hh = np.diff(np.r_[0.0, _demand().households])
    gap = np.asarray(a.real["instalment_gap"])
    assert gap[0] == 0.0
    assert gap[1:] == pytest.approx(new_hh * 0.8 * (FEE + WIRING), rel=1e-9)
    assert gap.sum() == pytest.approx(150.0 * 0.8 * (FEE + WIRING), rel=1e-9)
    # the defaults are the share of the payments never made
    assert np.asarray(a.real["instalment_defaults"]) == pytest.approx(0.1 * gap, rel=1e-9)


def test_the_financing_is_the_gap_less_the_payments_present_value_at_the_lens_rate() -> None:
    t = _tariff(12)
    new = 150.0
    for lens, rate in (("investor", 0.12), ("planner", 0.06)):
        a = _annual(t, lens=lens)
        i = (1 + rate) ** (1 / 12) - 1
        pay = 0.8 * (FEE + WIRING) / 12
        pv = pay * (1 - (1 + i) ** -12) / i
        want = new * (0.8 * (FEE + WIRING) - pv) * 0.9
        assert float(np.sum(a.real["instalment_financing"])) == pytest.approx(want, rel=1e-9)
    investor = np.sum(_annual(t).real["instalment_financing"])
    planner = np.sum(_annual(t, lens="planner").real["instalment_financing"])
    assert investor > planner > 0
    # at a rate of 0 carrying the gap costs nothing
    free = _annual(t, wacc_real=0.0)
    assert float(np.sum(free.real["instalment_financing"])) == pytest.approx(0.0, abs=1e-9)
    # a longer schedule costs more to carry
    longer = np.sum(_annual(_tariff(36)).real["instalment_financing"])
    assert longer > investor


def test_the_costs_of_the_instalments_come_off_ebitda_and_the_fee_is_unchanged() -> None:
    """With instalments the fee is revenue when the household connects, as without, and
    EBITDA falls by exactly the financing and the defaults."""
    with_ = _annual(_tariff(12))
    without = _annual(_tariff(0))
    assert np.asarray(with_.real["sales"]) == pytest.approx(np.asarray(without.real["sales"]))
    drop = np.asarray(without.real["ebitda"]) - np.asarray(with_.real["ebitda"])
    cost = np.asarray(with_.real["instalment_financing"]) + np.asarray(
        with_.real["instalment_defaults"]
    )
    assert drop == pytest.approx(cost, rel=1e-9, abs=1e-6)
    assert cost.sum() > 0


def test_without_instalments_nothing_changes() -> None:
    """Months 0, the default: the household pays its fee at connection and its wiring to the
    installer itself, as before; the three instalment lines are zero."""
    a = _annual(_tariff(0))
    for k in ("instalment_gap", "instalment_financing", "instalment_defaults"):
        assert not np.any(np.asarray(a.real[k]))
    plain = _annual(cf.Tariff(household=0.4, productive=0.4, public=0.4, connection_fee=FEE))
    assert np.asarray(a.real["ebitda"]) == pytest.approx(np.asarray(plain.real["ebitda"]))


# ------------------------------------------------- one missed-payment rate


def test_the_missed_payment_rate_is_one_number_in_block_9() -> None:
    """18%, in block 9, the one place it lives; block 3 has none. Bensch and Grimm 2026 give shares
    of households, not of instalment value, and no 5 to 30% range, so they are not cited."""
    from gisele.core.block9.model import PARAMS as P9
    from gisele.core.types import Tag

    rate = P9["instalment_default"]
    assert rate.value == 0.18
    assert rate.tag == Tag.PROXY
    assert "CrossBoundary 2021 p. 26" in rate.basis and "Kimiti 2023 p. 13" in rate.basis
    assert "8.5%" in rate.basis and "23%" in rate.basis and "Nigeria" in rate.basis
    assert "placeholder" not in rate.basis
    assert "Bensch" not in rate.basis and "5 to 30" not in rate.basis
    assert not any("default_rate" in k for k in m3.PARAMS)
    assert "block9.instalment_default" in m3.PARAMS["upfront_share_with_instalments"].basis


def test_a_file_from_before_reads_block_3s_rate_past() -> None:
    from gisele.api.assumptions import import_set

    out = import_set(
        "key,value\nblock3.instalment_default_rate,0.2\nblock9.instalment_default,0.2\n"
    )
    assert out["errors"] == []
    assert out["assumptions"] == {"block9.instalment_default": 0.2}
    assert any("block3.instalment_default_rate read past" in n for n in out["notes"])
