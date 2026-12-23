"""The shared quantile routine."""

from __future__ import annotations

import math

import numpy as np
import pytest

from gisele.core import quantiles as qs


def test_case7_type7_on_five_values() -> None:
    xs = [0.0, 10.0, 20.0, 30.0, 40.0]
    assert qs.quantile(xs, 0.1).value == pytest.approx(4.0, abs=1e-12)
    assert qs.quantile(xs, 0.5).value == 20.0
    assert qs.quantile(xs, 0.9).value == pytest.approx(36.0, abs=1e-12)
    # exact endpoints, order and ties
    assert qs.quantile(xs, 0.0).value == 0.0
    assert qs.quantile(xs, 1.0).value == 40.0
    assert qs.quantile([40.0, 0.0, 30.0, 10.0, 20.0], 0.9).value == pytest.approx(36.0)
    assert qs.quantile([5.0, 5.0, 5.0], 0.3).value == 5.0


@pytest.mark.parametrize("q", [0.0, 0.01, 0.05, 0.1, 0.37, 0.5, 0.9, 0.99, 1.0])
def test_type7_is_numpy_linear(q: float) -> None:
    rng = np.random.default_rng(11)
    xs = rng.normal(1500.0, 30.0, 19)
    assert qs.quantile(xs, q).value == pytest.approx(float(np.percentile(xs, 100 * q)))


def test_case8_weighted_inverse() -> None:
    got = qs.quantile([0.0, 10.0], 0.9, qs.Estimator.WEIGHTED_INVERSE, weights=[0.9, 0.1])
    assert got.value == 0.0
    got = qs.quantile([0.0, 10.0], 0.91, qs.Estimator.WEIGHTED_INVERSE, weights=[0.9, 0.1])
    assert got.value == 10.0
    # weights are normalised: the same answer at nine and one
    assert qs.quantile([10.0, 0.0], 0.9, qs.Estimator.WEIGHTED_INVERSE, weights=[1, 9]).value == 0


@pytest.mark.parametrize("weights", [[0.0, 0.0], [-1.0, 2.0], [math.nan, 1.0], [1.0]], ids=str)
def test_weighted_inverse_refuses_bad_weights(weights: list[float]) -> None:
    with pytest.raises(ValueError, match="weight"):
        qs.quantile([0.0, 10.0], 0.5, qs.Estimator.WEIGHTED_INVERSE, weights=weights)


def test_weighted_needs_weights_and_unweighted_refuses_them() -> None:
    with pytest.raises(ValueError, match="needs weights"):
        qs.quantile([0.0, 10.0], 0.5, qs.Estimator.WEIGHTED_INVERSE)
    with pytest.raises(ValueError, match="takes no weights"):
        qs.quantile([0.0, 10.0], 0.5, weights=[0.5, 0.5])


def test_case9_each_result_keeps_its_estimator_id() -> None:
    xs = [100.0, 110.0, 120.0, 130.0, 140.0]
    t7 = qs.quantile(xs, 0.1)
    left = qs.quantile(xs, 0.1, qs.Estimator.LEFT_INVERSE)
    assert (t7.estimator, left.estimator) == ("type7", "left_inverse")
    assert t7.version == left.version == qs.QUANTILES_VERSION
    assert t7.value == pytest.approx(104.0)
    assert left.value == 100.0  # the smallest x with F(x) >= 0.1
    assert qs.quantile(xs, 0.4, qs.Estimator.LEFT_INVERSE).value == 110.0
    assert qs.quantile(xs, 0.41, qs.Estimator.LEFT_INVERSE).value == 120.0


def test_case10_uniform_and_constant() -> None:
    uniform = np.linspace(0.0, 1.0, 101)
    p = {lvl: qs.exceedance(uniform, lvl).value for lvl in (0.5, 0.9, 0.99)}
    assert p[0.5] == pytest.approx(0.5)
    assert p[0.9] == pytest.approx(0.1)
    assert p[0.99] == pytest.approx(0.01)
    flat = [7.0] * 12
    assert {qs.exceedance(flat, lvl).value for lvl in (0.5, 0.9, 0.95, 0.99)} == {7.0}


def test_case11_sample() -> None:
    xs = [100.0, 110.0, 120.0, 130.0, 140.0]
    got = {lvl: qs.exceedance(xs, lvl) for lvl in (0.5, 0.9, 0.95, 0.99)}
    assert got[0.5].value == 120.0
    assert got[0.9].value == pytest.approx(104.0)
    assert got[0.95].value == pytest.approx(102.0)
    assert got[0.99].value == pytest.approx(100.4)
    # P99 <= P90 <= P50, and the q of an exceedance level is 1 - p
    assert got[0.99].value <= got[0.9].value <= got[0.5].value
    assert got[0.9].q == pytest.approx(0.1)
    # the short-record flag n(1 - p) < 1: five years flag P90 and above, not P50
    assert [qs.short_record(5, lvl) for lvl in (0.5, 0.9, 0.95, 0.99)] == [
        False,
        True,
        True,
        True,
    ]
    assert qs.short_record(19, 0.9) is False and qs.short_record(19, 0.95) is True


@pytest.mark.parametrize("xs", [[], [1.0, math.nan], [1.0, math.inf]], ids=["empty", "nan", "inf"])
def test_case12_a_failed_value_never_becomes_a_number(xs: list[float]) -> None:
    with pytest.raises(ValueError, match=r"no value|not finite"):
        qs.quantile(xs, 0.5)


def test_q_outside_zero_one_is_refused() -> None:
    with pytest.raises(ValueError, match="within 0 and 1"):
        qs.quantile([1.0, 2.0], 1.5)


def test_normal_exceedance_is_the_named_model() -> None:
    # P_p = mu + Phi^-1(1 - p) sigma
    assert qs.normal_exceedance(100.0, 10.0, 0.5) == pytest.approx(100.0)
    assert qs.normal_exceedance(100.0, 10.0, 0.9) == pytest.approx(100.0 - 12.815515655446)
    assert qs.normal_exceedance(100.0, 10.0, 0.99) == pytest.approx(100.0 - 23.263478740408)


def test_variance_of_an_n_year_mean() -> None:
    assert qs.n_year_mean_variance(4.0, [], 1) == 4.0
    assert qs.n_year_mean_variance(4.0, [0.0, 0.0], 3) == pytest.approx(4.0 / 3.0)
    # rho = 0.5 at lag 1, 0.25 at lag 2: 4/9 [3 + 2 (2 x 0.5 + 1 x 0.25)] = 4/9 x 5.5
    assert qs.n_year_mean_variance(4.0, [0.5, 0.25], 3) == pytest.approx(4.0 / 9.0 * 5.5)
    # fully persistent: the variance does not fall
    assert qs.n_year_mean_variance(4.0, [1.0] * 9, 10) == pytest.approx(4.0)
    with pytest.raises(ValueError, match="each lag"):
        qs.n_year_mean_variance(4.0, [0.5], 3)  # a correlation for each lag up to N - 1
