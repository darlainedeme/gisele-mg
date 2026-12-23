"""Explicit household energy inputs, before growth and the adoption ramp."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

import numpy as np

KEY = "block3.household_demand_kwh_month"
UNIT = "kWh/household/month"
# An input validation ceiling, not a consumption estimate or a model default.
MAX_KWH_MONTH = 100_000.0
BASIS = (
    "User-entered monthly electricity use per connected household, before growth and "
    "the adoption ramp. The model still decides connection and service level and uses "
    "that level's hourly shape. This input replaces the model's price response, so "
    "a different tariff does not scale it. This is an energy input, not an appliance survey."
)


def read(assumptions: Mapping[str, Any] | None) -> dict[str, float]:
    raw = (assumptions or {}).get(KEY, {})
    if isinstance(raw, dict) and "value" in raw:
        raw = raw["value"]
    if not isinstance(raw, dict):
        raise ValueError("household demand overrides must be an object")
    out = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not re.fullmatch(r"hh_[0-9a-f]{16}", key):
            raise ValueError("invalid household id in demand overrides")
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError("household demand must be a finite non-negative number")
        if not math.isfinite(value) or value < 0:
            raise ValueError("household demand must be a finite non-negative number")
        if value > MAX_KWH_MONTH:
            raise ValueError(f"household demand must not exceed {MAX_KWH_MONTH:g} {UNIT}")
        out[key] = float(value)
    return out


def for_key(assumptions: Mapping[str, Any]) -> dict[str, Any]:
    """Keep provenance in the run record, but key household edits only on their values."""
    out = dict(assumptions)
    if KEY in out:
        values = read(out)
        if values:
            out[KEY] = values
        else:
            out.pop(KEY)
    return out


def slot_values(
    edits: Mapping[str, float], keys: np.ndarray, eligible: np.ndarray
) -> tuple[np.ndarray, int]:
    ids = [f"hh_{int(key):016x}" for key in keys]
    available = {key for key, live in zip(ids, eligible, strict=True) if live}
    energy = np.array([edits.get(key, np.nan) if key in available else np.nan for key in ids])
    return energy, len(set(edits) - available)
