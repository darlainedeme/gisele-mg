"""Canonical serialisation, so block outputs are byte-identical across profiles.

A test compares checksums of block outputs computed on a laptop and
on the hosted instance. Floats are rounded to a fixed number of significant
digits, keys are sorted, separators are fixed and NaN becomes null. That hides
last-bit differences between CPUs (vectorised maths can differ in the last ulp)
without hiding any difference a reader would see.

`normalise` dispatches on the exact type first (plain floats, ints, strings,
lists and dicts are most of any output), which is several times faster than a
chain of `isinstance` tests and gives the same result.
"""

from __future__ import annotations

import hashlib
import json
import math
from enum import Enum
from typing import Any

import numpy as np
from pydantic import BaseModel

SIGNIFICANT_DIGITS = 9


def round_sig(x: float, digits: int = SIGNIFICANT_DIGITS) -> float | None:
    if x is None or not math.isfinite(x):
        return None
    if x == 0:
        return 0.0
    return float(f"{x:.{digits}g}")


def _float(x: float, digits: int) -> float | None:
    if x != x or x in (math.inf, -math.inf):  # NaN or infinite
        return None
    if x == 0:
        return 0.0
    return float(f"{x:.{digits}g}")


def normalise(obj: Any, digits: int = SIGNIFICANT_DIGITS) -> Any:
    """Plain JSON-able structure with rounded floats and no numpy scalars."""
    t = type(obj)
    if t is float:
        return _float(obj, digits)
    if t is str or t is int or t is bool or obj is None:
        return obj
    if t is dict:
        return {str(k): normalise(v, digits) for k, v in obj.items()}
    if t is list or t is tuple:
        return [normalise(v, digits) for v in obj]
    if isinstance(obj, BaseModel):
        return normalise(obj.model_dump(mode="json"), digits)
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {str(k): normalise(v, digits) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [normalise(v, digits) for v in obj]
    if isinstance(obj, np.ndarray):
        return [normalise(v, digits) for v in obj.tolist()]
    if isinstance(obj, bool | np.bool_):
        return bool(obj)
    if isinstance(obj, int | np.integer):
        return int(obj)
    if isinstance(obj, float | np.floating):
        return round_sig(float(obj), digits)
    return obj


def canonical_json(obj: Any, digits: int = SIGNIFICANT_DIGITS) -> bytes:
    return json.dumps(
        normalise(obj, digits),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def digest(obj: Any) -> str:
    """sha256 of the canonical JSON of obj."""
    return sha256_hex(canonical_json(obj))
