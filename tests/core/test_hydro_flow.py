"""Hydro's flow module (its first part): the interim RiverATLAS series and its not-evaluated
rules, the abstraction rule, Q30 and Q95, and power."""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np
import pytest

from gisele.core.block5 import hydro_flow as hf
from gisele.core.types import Tag

ROOT = Path(__file__).resolve().parents[2]


def test_a_reach_with_flow_reads_its_lowest_month_every_day_with_label() -> None:
    s = hf.riveratlas_series(11315303, 0.119, 0.014, 0.354)
    assert s.evaluated and s.reason is None
    assert s.q_m3s is not None and len(s.q_m3s) == 365 and set(s.q_m3s) == {0.014}
    assert s.label == (
        "Provisional hydro flow. RiverATLAS lowest monthly mean repeated daily. This monthly "
        "mean can exceed true daily Q95."
    )
    assert s.inputs == {"dis_m3_pyr": 0.119, "dis_m3_pmn": 0.014, "dis_m3_pmx": 0.354}
    assert s.tag == Tag.PROXY and s.firm_credit_kw == 0.0


def test_the_nearest_main_stem_reads_not_evaluated_never_dry() -> None:
    # reach 11315195: a mean and lowest month of 0 beside 48.221 m3/s
    s = hf.riveratlas_series(11315195, 0.0, 0.0, 48.221)
    assert s.outcome == "not_evaluated" and s.q_m3s is None
    assert s.reason is not None and "zero lowest month is not evaluated" in s.reason
    assert hf.flow_case(s) is None


def test_a_zero_lowest_month_beside_a_positive_mean_is_not_evaluated_either() -> None:
    s = hf.riveratlas_series(1, 0.4, 0.0, 2.0)
    assert not s.evaluated and "0 m3/s beside a highest month" in (s.reason or "")


def test_a_reach_dry_in_every_month_is_not_evaluated() -> None:
    s = hf.riveratlas_series(11322457, 0.0, 0.0, 0.0)
    assert not s.evaluated and "every month" in (s.reason or "")


def test_a_mean_below_the_highest_months_share_of_the_shortest_month_is_refused() -> None:
    # 0.04 against 1.0 x 28/365.25 = 0.0767: no year of non-negative months averages that
    s = hf.riveratlas_series(2, 0.04, 0.002, 1.0)
    assert not s.evaluated and "mean and months disagree" in (s.reason or "")
    # the rule can be turned off, and then the lowest month is read
    off = hf.riveratlas_series(2, 0.04, 0.002, 1.0, refuse_inconsistent=False)
    assert off.evaluated and off.q_m3s is not None and off.q_m3s[0] == 0.002
    # exactly at the bound is consistent
    at = hf.riveratlas_series(3, 1.0 * 28 / 365.25, 0.01, 1.0)
    assert at.evaluated


@pytest.mark.parametrize(
    ("pyr", "pmn", "pmx", "words"),
    [
        (None, 0.1, 0.2, "no discharge"),
        (float("nan"), 0.1, 0.2, "no discharge"),
        (0.5, -0.1, 1.0, "negative"),
        (0.5, 0.6, 1.0, "out of order"),
        (1.5, 0.1, 1.0, "out of order"),
    ],
)
def test_a_row_that_cant_be_read_says_why(
    pyr: float | None, pmn: float, pmx: float, words: str
) -> None:
    s = hf.riveratlas_series(9, pyr, pmn, pmx)
    assert not s.evaluated and words in (s.reason or "")


def test_a_known_answer_at_20_and_33_percent() -> None:
    q = np.full(30, 2.2)
    for share, kw in ((0.20, 125.35), (0.33, 206.82)):
        r = hf.residual(q, share=share)
        assert r[0] == pytest.approx(2.2 * share)
        p = hf.power_kw(r[0], 36.3, efficiency=0.8, retained_head=1.0)
        assert round(float(p), 2) == kw


def test_the_batch_gates_dry_season_flow_known_answer() -> None:
    # 5 kW at 29.7 m of guarded net head needs a natural Q95 of about 0.143 m3/s at the 20% share
    # and efficiency 0.60
    natural_q95 = 5.0 / (hf.RHO_KG_M3 * hf.G_M_S2 * 29.7 * hf.EFFICIENCY / 1000.0) / 0.20
    assert round(natural_q95, 3) == 0.143
    r = hf.residual([natural_q95], share=0.20)
    assert float(hf.power_kw(r[0], 29.7, retained_head=1.0)) == pytest.approx(5.0)


def test_the_share_and_the_reserve_take_the_stronger_and_committed_use_comes_off_once() -> None:
    q = np.array([1.0, 2.0, 10.0])
    # 20% share against a 20% reserve: the share binds (0.2 < 0.8)
    assert hf.residual(q).tolist() == pytest.approx([0.2, 0.4, 2.0])
    # a 90% reserve binds below a 20% share
    assert hf.residual(q, share=0.2, reserve_fraction=0.9).tolist() == pytest.approx(
        [0.1, 0.2, 1.0]
    )
    # committed use once, never below zero
    assert hf.residual(q, committed_m3s=0.3).tolist() == pytest.approx([0.0, 0.1, 1.7])
    with pytest.raises(ValueError, match="share"):
        hf.residual(q, share=1.2)
    with pytest.raises(ValueError, match="non-negative"):
        hf.residual([-1.0])


def test_q30_and_q95_are_the_duration_weighted_inverse_empirical_distribution() -> None:
    q = np.arange(1.0, 101.0)  # 1 to 100, one day each
    assert hf.exceeded(q, 95.0) == 5.0  # exceeded or equalled 95% of the time
    assert hf.exceeded(q, 30.0) == 70.0
    assert hf.exceeded(q, 5.0) == 95.0
    # durations weight the distribution: the low value lasting 90% of the time is Q30 too
    assert hf.exceeded([1.0, 10.0], 30.0, durations=[9.0, 1.0]) == 1.0
    assert hf.exceeded([1.0, 10.0], 5.0, durations=[9.0, 1.0]) == 10.0
    # a constant series collapses every statistic to its one value, as the label warns
    s = hf.riveratlas_series(5, 0.5, 0.05, 1.5)
    case = hf.flow_case(s)
    assert case is not None
    assert case.natural_q30_m3s == case.natural_q95_m3s == case.natural_mean_m3s == 0.05
    assert case.residual_q30_m3s == case.residual_q95_m3s == pytest.approx(0.01)
    with pytest.raises(ValueError, match="strictly between"):
        hf.exceeded(q, 100.0)


def test_power_on_gross_head_uses_0_54() -> None:
    # 0.90 retained head x 0.60 efficiency on the gross fall
    assert float(hf.power_kw(0.1, 20.0)) == pytest.approx(9.81 * 0.1 * 20.0 * 0.54)
    assert hf.guarded_head_m(19.11) == pytest.approx(10.0, abs=0.01)
    assert hf.guarded_head_m(5.0) == 0.0


def test_the_module_imports_no_adapter_and_only_the_reaches_reading_reads_it() -> None:
    src = (ROOT / "packages/core/src/gisele/core/block5/hydro_flow.py").read_text()
    names = {n.module or "" for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ImportFrom)} | {
        a.name for n in ast.walk(ast.parse(src)) if isinstance(n, ast.Import) for a in n.names
    }
    assert not any(m.startswith(("gisele.data", "gisele.api")) for m in names)
    # block 5's reaches reading (10.9b's second part) is its one reader in the run's code
    readers = {
        path.name
        for pkg in ("api", "core")
        for path in (ROOT / "packages" / pkg / "src").rglob("*.py")
        if path.name != "hydro_flow.py" and "hydro_flow" in path.read_text(encoding="utf-8")
    }
    assert readers == {"hydro_reaches.py"}
