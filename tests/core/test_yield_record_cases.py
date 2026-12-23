"""Carried here or in test_quantiles.py and test_yield_record.py: energy units, exceedance
direction, short record, mean versus median, uniform sample, normal reference, covariance,
horizon, persistent path, one proxy year, geometry, trace boundary, chronology, weighted
input, normal negative tail, off and baseline (the off goldens, tests/api).

Left for later, by name: missing daytime hour (block 5's fill rule owns the hourly input;
the record reports its rule) and engine and cache lineage beyond block 5's point key (the
chronology replay)."""

from __future__ import annotations

import math

import pytest

from gisele.core import graph
from gisele.core import quantiles as qs
from gisele.core.block5 import yield_record as yr


def test_energy_units() -> None:
    assert yr.specific_energy_kwh_per_kwp([1.0, 2.0], [0.5, 0.5]) == pytest.approx(1.5)


def test_short_record() -> None:
    xs = [float(x) for x in range(100, 119)]  # 100..118 inclusive, n = 19
    assert qs.exceedance(xs, 0.5).value == pytest.approx(109.0)
    assert qs.exceedance(xs, 0.9).value == pytest.approx(101.8)
    assert qs.exceedance(xs, 0.99).value == pytest.approx(100.18)
    assert qs.short_record(19, 0.99) is True


def test_mean_versus_median() -> None:
    xs = [1.0, 2.0, 9.0]
    assert sum(xs) / 3 == 4.0
    assert qs.exceedance(xs, 0.5).value == 2.0


def test_uniform_sample_invents_no_uncertainty() -> None:
    xs = [100.0] * 8
    assert qs.sample_sd(xs) == 0.0
    assert {qs.exceedance(xs, p).value for p in (0.5, 0.9, 0.95, 0.99)} == {100.0}


def test_normal_reference() -> None:
    assert qs.normal_exceedance(100.0, 10.0, 0.9) == pytest.approx(87.1844843446, abs=1e-9)


def test_covariance() -> None:
    assert qs.combined_variance([0.03, 0.04], 0.0) == pytest.approx(0.0025)
    assert qs.combined_variance([0.03, 0.04], 1.0) == pytest.approx(0.0049)
    assert qs.combined_variance([0.03, 0.04], -1.0) == pytest.approx(0.0001)


def test_horizon_and_persistent_path() -> None:
    persistent, annual = 0.03, 0.04
    indep = persistent**2 + qs.n_year_mean_variance(annual**2, [0.0] * 3, 4)
    assert indep == pytest.approx(0.0013)
    linked = persistent**2 + qs.n_year_mean_variance(annual**2, [1.0] * 3, 4)
    assert linked == pytest.approx(0.0025)
    # the same persistent multiplier on every year: N does not reduce it
    for n in (1, 4, 30):
        assert persistent**2 + qs.n_year_mean_variance(0.0, [0.0] * (n - 1), n) == pytest.approx(
            persistent**2
        )


def test_trace_boundary_returns_a_scalar_not_a_year() -> None:
    xs = [100.0, 110.0, 120.0, 130.0, 140.0]
    p90 = qs.exceedance(xs, 0.9).value
    assert p90 == pytest.approx(104.0) and p90 not in xs
    assert isinstance(p90, float)


def test_weighted_input_is_refused_when_invalid() -> None:
    for w in ([-1.0, 2.0], [0.0, 0.0]):
        with pytest.raises(ValueError, match="weight"):
            qs.exceedance([0.0, 10.0], 0.9, qs.Estimator.WEIGHTED_INVERSE, weights=w)


def test_normal_negative_tail_is_a_suitability_warning() -> None:
    p99 = qs.normal_exceedance(1.0, 1.0, 0.99)
    assert p99 < 0  # the routine never clips; the record labels it unsuitable
    assert math.isfinite(p99)


def test_the_record_rekeys_with_block5() -> None:
    # engine and cache lineage, the part this slice holds: a changed geometry or loss model
    # changes block 5's point key and output, and the record is keyed on block 5
    node = graph.by_id()["row11_yield"]
    assert node.after == ("block5",) and node.keyed_upstream == ("block5",)
