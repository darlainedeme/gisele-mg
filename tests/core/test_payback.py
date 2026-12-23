"""The discounted payback's known answers. Synthetic numbers, not parameters."""

from __future__ import annotations

import pytest

from gisele.core.block4.payback import NOT_COMPUTABLE, NOT_WITHIN, PAID, discounted_payback


def test_t12_pays_back_in_year_two() -> None:
    """K 100, CF 60, r 0.10, life 2: year 1 about -45.4545, year 2 about 4.1322."""
    out = discounted_payback(100.0, 60.0, 0.10, 2.0)
    assert out["status"] == PAID and out["year"] == 2
    assert out["balances"] == pytest.approx([-45.4545, 4.1322], abs=1e-4)
    assert out["remaining_usd"] is None and out["later_deficit"] is False


def test_t12_no_crossing_at_40_a_year() -> None:
    out = discounted_payback(100.0, 40.0, 0.10, 2.0)
    assert out["status"] == NOT_WITHIN and out["year"] is None
    assert out["remaining_usd"] == pytest.approx(100 - 40 / 1.1 - 40 / 1.21)


def test_t12_a_replacement_inside_the_life_is_counted_once() -> None:
    """A documented replacement of 60 in year 1 stops the 60-a-year case paying back."""
    out = discounted_payback(100.0, 60.0, 0.10, 2.0, {1: 60.0})
    assert out["status"] == NOT_WITHIN
    assert out["balances"] == pytest.approx([-100.0, -100 + 60 / 1.21])
    # a replacement outside the life is not bought
    assert discounted_payback(100.0, 60.0, 0.10, 2.0, {3: 60.0})["year"] == 2


@pytest.mark.parametrize(
    ("args", "missing"),
    [
        ((100.0, 60.0, None, 2.0), ["rate"]),
        ((100.0, 60.0, 0.10, None), ["lifetime_years"]),
        ((None, 60.0, 0.10, 2.0), ["capex_usd"]),
        ((100.0, None, None, 2.0), ["margin_usd", "rate"]),
        ((100.0, 60.0, 0.10, 0.5), ["lifetime_years"]),
    ],
)
def test_t12_missing_rate_or_life_is_not_computable(args: tuple, missing: list[str]) -> None:
    out = discounted_payback(*args)
    assert out["status"] == NOT_COMPUTABLE and out["year"] is None
    assert out["missing"] == missing


def test_a_zero_rate_is_a_rate_not_a_missing_one() -> None:
    out = discounted_payback(100.0, 60.0, 0.0, 2.0)
    assert out["status"] == PAID and out["year"] == 2


def test_a_later_deficit_after_the_first_crossing_is_flagged() -> None:
    out = discounted_payback(100.0, 60.0, 0.0, 3.0, {3: 90.0})
    assert out["year"] == 2 and out["later_deficit"] is True
