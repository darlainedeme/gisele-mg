"""The household demand library's hourly profiles, one per type and appliance basket.

- a device's energy is E = n W h duty / 1000 on the count, power and runtime route; a metered
  kWh follows its own route and takes no further duty or efficiency. The two are never
  multiplied together;
- a trace normalised to a target scales by target / raw: a zero raw with a positive target
  is refused, zero over zero is zero;
- native traces are summed first and then averaged to the output interval, keeping the energy
  integral; the native peak and the interval-mean peak are reported apart, and no extra
  coincidence factor is applied to traces that already carry their use;
- representative records keep their mass and energy, sum of weight times energy, without
  claiming the same stochastic peaks;
- the calendar is the real one: 8,784 hours in 2024 and 8,760 in 2025 with no clock shift, and
  the weekday runs on across months;
- random streams are keyed by a stable hash of the seed and the full context (scenario,
  cell, type, device, draw), so reordering, parallel work or an added group never changes an
  existing trace.

No step reads this module yet, so library off is the run as it is. Pure; no I/O.
"""

from __future__ import annotations

import calendar
import datetime as dt
import hashlib
from collections.abc import Iterable, Sequence
from fractions import Fraction

import numpy as np

from gisele.core.block3.library import InvalidInput, _mass


def device_kwh[N: (float, Fraction)](count: N, watts: N, hours: N, duty: N) -> N:
    """E = n W h duty / 1000, in kWh, on the count, power and runtime route."""
    for v, what in ((count, "count"), (watts, "watts"), (hours, "hours"), (duty, "duty")):
        _mass(float(v), what)
    if float(duty) > 1.0:
        raise InvalidInput(f"a duty of {duty} is above one")
    return count * watts * hours * duty / 1000


def metered_kwh(kwh: float) -> float:
    """A metered electrical kWh, as measured: no duty and no efficiency applied again."""
    return _mass(kwh, "a metered kWh")


def _trace(trace: np.ndarray) -> np.ndarray:
    """A demand trace as given: one-dimensional, finite and non-negative, or refused; never clipped,
    flipped or zeroed."""
    a = np.asarray(trace, dtype=float)
    if a.ndim != 1 or not np.all(np.isfinite(a)) or bool((a < 0.0).any()):
        raise InvalidInput("a demand trace must be one-dimensional, finite and non-negative")
    return a


def _step(x: float, what: str) -> float:
    if isinstance(x, bool) or not np.isfinite(x) or x <= 0.0:
        raise InvalidInput(f"{what} must be positive and finite, got {x!r}")
    return float(x)


def normalise(trace: np.ndarray, target_kwh: float, dt_hours: float) -> np.ndarray:
    """`trace` (kW) scaled so its energy is `target_kwh`."""
    a = _trace(trace)
    raw = float(a.sum()) * _step(dt_hours, "the step in hours")
    target = _mass(target_kwh, "a target energy")
    if raw == 0.0:
        if target == 0.0:
            return np.zeros_like(trace, dtype=float)
        raise InvalidInput("a positive target cannot scale a trace with no energy")
    out: np.ndarray = a * (target / raw)
    return out


def energy_kwh(trace: np.ndarray, minutes: float) -> float:
    """The energy of a kW trace at a fixed step of `minutes`."""
    return float(_trace(trace).sum()) * _step(minutes, "the step in minutes") / 60.0


def sum_traces(traces: Iterable[np.ndarray]) -> np.ndarray:
    """Contemporaneous traces summed at their native step, before any averaging."""
    out: np.ndarray | None = None
    for t in traces:
        a = _trace(t)
        if out is not None and a.shape != out.shape:
            # never broadcast: one sample would be repeated into other intervals
            raise InvalidInput(f"traces of {out.size} and {a.size} steps on one native clock")
        out = a.copy() if out is None else out + a
    if out is None:
        raise InvalidInput("no trace to sum")
    return out


def average(trace: np.ndarray, native_minutes: int, out_minutes: int) -> np.ndarray:
    """A native kW trace averaged to `out_minutes`, keeping its energy integral."""
    for v, what in ((native_minutes, "the native step"), (out_minutes, "the output step")):
        if isinstance(v, bool) or not isinstance(v, int | np.integer) or v <= 0:
            raise InvalidInput(f"{what} must be a positive whole number of minutes, got {v!r}")
    if out_minutes % native_minutes:
        raise InvalidInput("the output step must be a whole number of native steps")
    k = out_minutes // native_minutes
    a = _trace(trace)
    if a.size % k:
        raise InvalidInput("the trace does not fill whole output steps")
    out: np.ndarray = a.reshape(-1, k).mean(axis=1)
    return out


def peaks(trace: np.ndarray, native_minutes: int, out_minutes: int) -> dict[str, float]:
    """The native peak and the peak of the interval means, reported apart."""
    return {
        "native": float(np.max(trace)),
        "interval_mean": float(np.max(average(trace, native_minutes, out_minutes))),
    }


def represented(records: Sequence[tuple[float, float]]) -> float:
    """The energy of weighted representative records: sum of weight times energy."""
    return sum(_mass(w, "a weight") * _mass(e, "an energy") for w, e in records)


def hours_in(year: int) -> int:
    """The hours of a calendar year with no clock shift (the sites' zones keep none)."""
    return (366 if calendar.isleap(year) else 365) * 24


def weekdays(year: int) -> list[str]:
    """Each day's weekday through the year, from the real calendar: no reset by month."""
    start = dt.date(year, 1, 1)
    n = 366 if calendar.isleap(year) else 365
    return [calendar.day_name[(start + dt.timedelta(days=i)).weekday()] for i in range(n)]


def stream_key(seed: int, *context: str) -> str:
    """A stable key for a random stream: the sha256 of the seed and the full context, each
    part length-prefixed, never Python's per-process hash or the order streams are asked
    for."""
    # each part length-prefixed, so no two different contexts share a key whatever characters they
    # hold
    h = hashlib.sha256()
    for part in (str(int(seed)), *(str(p) for p in context)):
        b = part.encode()
        h.update(len(b).to_bytes(8, "big") + b)
    return h.hexdigest()


def stream(seed: int, *context: str) -> np.random.Generator:
    """An independent generator for one (scenario, cell, type, device, draw) context."""
    key = stream_key(seed, *context)
    return np.random.default_rng(np.random.SeedSequence(int(key, 16)))
