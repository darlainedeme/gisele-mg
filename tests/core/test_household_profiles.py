"""The household library's profile engine ("Device use, chronology and reproducibility"). Known
answers on synthetic fixtures (C, test only)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction

import numpy as np
import pytest

from gisele.core.block3 import library as lib
from gisele.core.block3 import library_profiles as lp

# ------------------------------------------------------------------ use and normalisation


def test_device_energy_and_the_metered_route_stay_apart() -> None:
    """100 W for 2 h at a duty of 0.5 gives 0.1 kWh; a metered 0.1 kWh stays 0.1, with no
    duty or efficiency applied again."""
    assert lp.device_kwh(count=1, watts=100.0, hours=2.0, duty=0.5) == pytest.approx(0.1)
    assert lp.metered_kwh(0.1) == 0.1
    with pytest.raises(lib.InvalidInput):
        lp.device_kwh(count=1, watts=100.0, hours=2.0, duty=1.5)


def test_normalising_to_a_target() -> None:
    """Raw 2, target 3: factor 1.5. Zero raw with a positive target fails; zero over zero
    returns zero."""
    trace = np.array([1.0, 1.0])
    out = lp.normalise(trace, target_kwh=3.0, dt_hours=1.0)
    assert out.sum() == pytest.approx(3.0) and out[0] / trace[0] == pytest.approx(1.5)
    with pytest.raises(lib.InvalidInput):
        lp.normalise(np.zeros(2), target_kwh=3.0, dt_hours=1.0)
    assert lp.normalise(np.zeros(2), target_kwh=0.0, dt_hours=1.0).sum() == 0.0


# ------------------------------------------------------------------ native duration


def test_a_one_minute_use_keeps_its_energy_when_averaged_to_the_hour() -> None:
    """100 W for one minute: 1/600 kWh, a native peak of 0.1 kW and an hourly mean of
    1/600 kW."""
    trace = np.zeros(60)
    trace[0] = 0.1  # kW, one-minute steps
    hourly = lp.average(trace, native_minutes=1, out_minutes=60)
    assert lp.energy_kwh(trace, minutes=1) == pytest.approx(1 / 600)
    assert lp.energy_kwh(hourly, minutes=60) == pytest.approx(1 / 600)
    assert hourly[0] == pytest.approx(1 / 600) and trace.max() == pytest.approx(0.1)
    with pytest.raises(lib.InvalidInput):
        lp.average(np.zeros(61), native_minutes=1, out_minutes=60)


def test_pulses_sum_before_averaging_and_peaks_stay_apart() -> None:
    """Two 1 kW one-hour pulses: apart, the native peak is 1; together, 2; both 2 kWh."""
    a = np.array([1.0, 0.0])
    b = np.array([0.0, 1.0])
    apart, together = lp.sum_traces([a, b]), lp.sum_traces([a, a])
    assert apart.max() == 1.0 and together.max() == 2.0
    assert lp.energy_kwh(apart, minutes=60) == lp.energy_kwh(together, minutes=60) == 2.0
    peaks = lp.peaks(together, native_minutes=60, out_minutes=120)
    assert peaks == {"native": 2.0, "interval_mean": 1.0}


# ------------------------------------------------------------------ representation


def test_weighted_records_conserve_the_mass_and_the_energy() -> None:
    """Mass 10 as 2 records of weight 5, 1 kWh each: 10; as 5 of weight 2: 10."""
    assert lp.represented([(5.0, 1.0)] * 2) == pytest.approx(10.0)
    assert lp.represented([(2.0, 1.0)] * 5) == pytest.approx(10.0)
    with pytest.raises(lib.InvalidInput):
        lp.represented([(-1.0, 1.0)])


# ------------------------------------------------------------------ calendar


def test_the_calendar_is_the_real_one() -> None:
    """2024 has 8,784 hours and 2025 8,760 (no clock shifts); 1 January 2024 is a Monday
    and 1 February a Thursday: no Monday reset at the start of each month."""
    assert lp.hours_in(2024) == 8784 and lp.hours_in(2025) == 8760
    days = lp.weekdays(2024)
    assert days[0] == "Monday" and days[31] == "Thursday"
    assert len(days) == 366
    # the weekday runs on across the month boundary
    assert days[30] == "Wednesday"


# ------------------------------------------------------------------ stable streams


def _draw(seed: int, *ctx: str) -> np.ndarray:
    return lp.stream(seed, *ctx).random(5)


def test_streams_are_keyed_by_context_not_by_order() -> None:
    """The same seed and context give the same draws whatever the order, in parallel, or
    with an unrelated group added; another context or seed differs."""
    ctx = [("site", "type:small", "fridge", "draw:0"), ("site", "type:large", "tv", "draw:0")]
    first = [_draw(7, *c) for c in ctx]
    reordered = [_draw(7, *c) for c in reversed(ctx)][::-1]
    with ThreadPoolExecutor(2) as ex:
        parallel = list(ex.map(lambda c: _draw(7, *c), ctx))
    _draw(7, "site", "type:new", "radio", "draw:0")  # an unrelated group
    again = [_draw(7, *c) for c in ctx]
    for x in (reordered, parallel, again):
        for a, b in zip(first, x, strict=True):
            assert np.array_equal(a, b)
    assert not np.array_equal(first[0], _draw(8, *ctx[0]))
    assert not np.array_equal(first[0], first[1])
    # the key is a stable hash, not Python's per-process one
    assert lp.stream_key(7, "a", "b") == lp.stream_key(7, "a", "b")
    assert len(lp.stream_key(7, "a", "b")) == 64


def test_growth_and_energy_are_exact_where_they_are_rational() -> None:
    """The use rule on rationals: 100 W x 2 h x 1/2 / 1000 = 1/10 kWh exactly."""
    assert lp.device_kwh(1, Fraction(100), Fraction(2), Fraction(1, 2)) == Fraction(1, 10)


@pytest.mark.parametrize(
    ("trace", "dt"),
    [([-1.0, -1.0], 1.0), ([float("nan"), 1.0], 1.0), ([1.0, 1.0], -1.0), ([1.0, 1.0], 0.0)],
)
def test_invalid_traces_and_steps_are_refused(trace: list[float], dt: float) -> None:
    with pytest.raises(lib.InvalidInput):
        lp.normalise(np.array(trace), target_kwh=2.0, dt_hours=dt)


def test_energy_and_averaging_need_a_real_step() -> None:
    with pytest.raises(lib.InvalidInput):
        lp.energy_kwh(np.array([1.0, 1.0]), minutes=0)
    with pytest.raises(lib.InvalidInput):
        lp.average(np.zeros(4), native_minutes=-1, out_minutes=-2)
    with pytest.raises(lib.InvalidInput):
        lp.average(np.zeros(4), native_minutes=1.5, out_minutes=3)  # type: ignore[arg-type]
    # the valid zero cases stay: zero load to a zero target on a valid grid
    assert lp.normalise(np.zeros(3), target_kwh=0.0, dt_hours=1.0).sum() == 0.0


def test_traces_of_different_lengths_are_never_broadcast() -> None:
    with pytest.raises(lib.InvalidInput, match="native clock"):
        lp.sum_traces([np.array([1.0, 0.0]), np.array([2.0])])


def test_different_contexts_never_share_a_stream() -> None:
    sep = "\x1f"
    assert lp.stream_key(7, f"a{sep}b", "c") != lp.stream_key(7, "a", f"b{sep}c")
    assert lp.stream_key(7, "ab", "c") != lp.stream_key(7, "a", "bc")
    assert lp.stream_key(7, "a") != lp.stream_key(7, "a", "")
