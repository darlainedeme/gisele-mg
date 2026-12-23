"""Block 6 reports the critical load exposed in shortage hours, in assessment-only mode. The
dispatch has one unserved term per hour, so the critical part of a shortage is bounded, not
allocated: max(0, U - N) <= Uc <= min(C, U)."""

from __future__ import annotations

import numpy as np
import pytest

from gisele.core.block6.critical import exposure


def _x(meters, serve, c, u, full_year=True):  # type: ignore[no-untyped-def]
    return exposure(
        np.asarray(meters, float),
        np.asarray(serve, float),
        None if c is None else np.asarray(c, float),
        np.asarray(u, float),
        period="test",
        full_year=full_year,
    )


def test_p3_c1_supply_15_bounds_the_critical_shortage_between_0_and_1() -> None:
    """Strict priority would leave the critical whole; assessment only says between 0 and 1 of it
    may be unserved."""
    r = _x([3.0], [3.0], [1.0], [1.5])
    assert r["status"] == "computed"
    assert r["critical_unserved_kwh_low"].value == 0.0
    assert r["critical_unserved_kwh_high"].value == 1.0
    assert r["exposed_hours"].value == 1 and r["exposed_critical_kwh"].value == 1.0


def test_a_shortage_larger_than_the_rest_forces_some_critical_shortage() -> None:
    # P 3, C 2, N 1, 2.5 unserved: at least 1.5 of it is critical
    r = _x([3.0], [3.0], [2.0], [2.5])
    assert r["critical_unserved_kwh_low"].value == 1.5
    assert r["critical_unserved_kwh_high"].value == 2.0


def test_no_shortage_no_exposure() -> None:
    r = _x([3.0, 3.0], [3.0, 3.0], [1.0, 1.0], [0.0, -1e-12])
    assert r["exposed_hours"].value == 0
    assert r["critical_unserved_kwh_high"].value == 0.0
    assert r["critical_kwh"].value == 2.0


def test_the_losses_split_in_proportion() -> None:
    # meters 2 with C 1, the busbar 2.5 (margin and losses): C at the busbar 1.25
    r = _x([2.0], [2.5], [1.0], [0.0])
    assert r["critical_kwh"].value == pytest.approx(1.25)
    assert "same share" in r["loss_split"]
    # The cap's membership is not resolved, and the record says so
    assert r["membership"] == "membership not resolved: pro rata of the cap's kept share"


def test_not_evaluated_without_a_full_year_or_a_series() -> None:
    assert _x([1.0], [1.0], [0.5], [0.0], full_year=False)["status"] == "not_evaluated"
    assert _x([1.0], [1.0], None, [0.0])["status"] == "not_evaluated"
    assert _x([1.0], [1.0], [0.0], [0.5])["status"] == "no_critical_load"


def test_a_critical_load_above_the_meters_is_rejected() -> None:
    with pytest.raises(ValueError, match="within the meters"):
        _x([1.0], [1.0], [2.0], [0.0])
    with pytest.raises(ValueError, match="clock"):
        _x([1.0, 1.0], [1.0], [0.5], [0.0])
