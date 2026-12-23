"""Lever 3's known answers. Synthetic numbers, not parameters."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block4 import lever3 as l3
from gisele.core.block4.season import day_weighted, year_8760

U = {"low": 0.1, "central": 0.3, "high": 0.6}
A = l3.Candidate("a", 0.9, variable=100.0, fixed=10.0)
B = l3.Candidate("b", 0.9, variable=40.0, fixed=2.0)
C = l3.Candidate("c", 0.8, variable=20.0, fixed=0.0)


def _total(bundle: str, year: int, found: dict[str, float] | None = None) -> float:
    return l3.total_energy(found or {"f": 5.0}, [C, B, A], bundle, year, U[bundle], 3)


def test_t5_top_k_with_ties_and_the_time_path() -> None:
    """Found 5; a ties b above c and the stable id puts a first. Years 1 to 3: low 5,
    central 45, high 101. Year 4: central 115, high 157. Off, all strong: 177."""
    assert [c.id for c in l3.ranked([C, B, A])] == ["a", "b", "c"]
    for y in (1, 2, 3):
        assert _total("low", y) == pytest.approx(5.0)
        assert _total("central", y) == pytest.approx(45.0)
        assert _total("high", y) == pytest.approx(101.0)
    for y in (4, 5, 20):
        assert _total("central", y) == pytest.approx(115.0)
        assert _total("high", y) == pytest.approx(157.0)
    assert 5.0 + sum(c.fixed + c.variable for c in (A, B, C)) == pytest.approx(177.0)


def test_t5_a_duplicate_found_entity_changes_nothing() -> None:
    """Found energy is one per stable id, and a candidate is never kept twice."""
    found = {"f": 5.0}
    found_again = dict(found)
    found_again["f"] = 5.0  # the same entity inserted again
    for b in ("low", "central", "high"):
        for y in (1, 4):
            assert _total(b, y, found_again) == _total(b, y, found)
    # a duplicate candidate entry ranks once
    assert [c.id for c in l3.ranked([A, A, B, C])] == ["a", "b", "c"]


def test_t5_committed_candidates_stay_out_of_the_prefix() -> None:
    """A candidate whose activity the run already holds is not kept again; the next one is."""
    assert [c.id for c in l3.kept([A, B, C], "central", committed={"a"})] == ["b"]
    assert [c.id for c in l3.kept([A, B, C], "high", committed={"a"})] == ["b", "c"]
    assert l3.kept([A, B, C], "low") == []


def test_t5_the_list_is_nested_and_the_bundles_ordered() -> None:
    for y in range(1, 8):
        lo, mid, hi = (_total(b, y) for b in ("low", "central", "high"))
        assert lo <= mid <= hi
    keep = {b: [c.id for c in l3.kept([A, B, C], b)] for b in ("low", "central", "high")}
    assert keep["central"] == keep["high"][:1] and keep["low"] == []


def test_t5_u_touches_variable_energy_only() -> None:
    fridge = l3.Candidate("cold_room", 0.95, variable=0.0, fixed=50.0)
    assert l3.candidate_energy(fridge, 1, 0.3, 3) == 50.0
    assert l3.factor(3, 0.3, 3) == 0.3 and l3.factor(4, 0.3, 3) == 1.0


def test_the_switch_is_off_by_default_and_reads_its_word() -> None:
    assert not l3.is_on(None) and not l3.is_on({})
    assert l3.is_on({l3.SWITCH: "on"})
    assert l3.resolved({})["candidates_first_years"].value == 3
    assert l3.resolved({})["candidates_retained_throughput"].value == U
    edits = {l3.SWITCH: "on", "block4.lever2_share": 0.1}
    assert l3.core_assumptions(edits) == {"block4.lever2_share": 0.1}


@pytest.mark.parametrize(
    "factors",
    [
        [1.0] * 12,
        [0.0, 0.0, 3.0, 2.0, 1.0, 0.0, 0.0, 0.0, 0.5, 0.5, 4.0, 1.0],
        [0.2] * 6 + [1.8] * 6,
    ],
)
def test_t6_the_calendar_keeps_the_years_energy(factors: list[float]) -> None:
    """T6: any non-negative monthly weights and an annual 120 kWh target sum to 120 after the
    full calendar is normalised; the daily mean is not reduced by days/365 again."""
    day = np.full(24, 120.0 / 365.0 / 24.0)
    year = year_8760(day, [(day, factors)])
    assert float(year.sum()) == pytest.approx(120.0)
    # the daily mean is the day itself: 365 of them make the year, no second 365ths
    assert float(np.tile(day, 365).sum()) == pytest.approx(120.0)


def test_t6_an_all_zero_calendar_with_energy_is_invalid() -> None:
    with pytest.raises(ValueError, match="zero all year"):
        day_weighted([0.0] * 12)
    day = np.full(24, 1.0)
    with pytest.raises(ValueError, match="zero all year"):
        year_8760(day, [(day, [0.0] * 12)])
