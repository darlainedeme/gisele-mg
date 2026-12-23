"""The table `tables/peak_multiplier_ramp_v1.csv` was made once, offline, by
`scripts/ramp_pool.py`
(RAMP, rampdemand 0.5.0, the library's own archetype inputs, zone F3 and regime OM: every Mozambique
reference site) and `scripts/peak_multiplier.py` (groups of N households, 200 seeded full-year
replications, one-minute resolution). Nothing here runs RAMP.

- `curve(window, mix, basis)`: the median ratio by N, joined by a monotone cubic in log N (smooth,
  through
  every grid median), never below 1, held at its last value past N = 500.
- `basis="group_hourly"` is the plan's ratio: the group's largest w-minute mean over its own largest
  hourly
  mean. `basis="mean_household"` divides the same peak by N times the per-household peak block 7 is
  given
  (each household's tier peak of a 100-household series), the quantity block 7 multiplies c(N) by.
- `coincidence_for(choice)`: block 7's multiplier for `block7.peak_multiplier`. "placeholder" is
  today's
  rule (`profiles.coincidence`), unchanged.

Tag: derived, RAMP archetypes.
"""

from __future__ import annotations

import functools
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

TABLE = "peak_multiplier_ramp_v1.csv"
TAG = "derived, RAMP archetypes"
CHOICES: tuple[tuple[str, str], ...] = (
    (
        "placeholder",
        "1.6 at 20 meters or fewer, 1.0 at 200 or more, log-linear between",
    ),
    (
        "ramp_10min",
        "derived from RAMP groups, 10-minute peak over the group's hourly peak (the plan's "
        "default)",
    ),
    ("ramp_1min", "derived from RAMP groups, 1-minute peak over the group's hourly peak"),
    ("ramp_15min", "derived from RAMP groups, 15-minute peak over the group's hourly peak"),
    (
        "ramp_10min_mean_household",
        "derived from RAMP groups, 10-minute peak over N times the per-household peak block 7 "
        "is given",
    ),
)
_WINDOW = {"ramp_1min": 1, "ramp_10min": 10, "ramp_15min": 15, "ramp_10min_mean_household": 10}


def _dir() -> Path:
    return Path(__file__).parent / "tables"


@functools.lru_cache(maxsize=1)
def load_table() -> pd.DataFrame:
    """The full table: one row per n, mix, window and replication."""
    return pd.read_csv(_dir() / TABLE)


class Curve:
    """c(N) for one window, mix and basis: a monotone cubic through the medians in log N
    (picklable)."""

    def __init__(self, window_min: int, mix: str = "regional", basis: str = "group_hourly") -> None:
        t = load_table()
        col = {"group_hourly": "ratio", "mean_household": "ratio_mean_household"}[basis]
        sel = t[(t["mix"] == mix) & (t["window_min"] == int(window_min))]
        if sel.empty:
            raise KeyError((window_min, mix))
        med = sel.groupby("n")[col].median().sort_index()
        self.window_min, self.mix, self.basis = int(window_min), mix, basis
        self.n = med.index.to_numpy(dtype=np.float64)
        self.values = np.maximum(med.to_numpy(dtype=np.float64), 1.0)

    def __call__(self, n_households: float) -> float:
        from scipy.interpolate import PchipInterpolator

        n = float(min(max(float(n_households), self.n[0]), self.n[-1]))
        f = PchipInterpolator(np.log(self.n), self.values)
        return float(max(float(f(np.log(n))), 1.0))


@functools.lru_cache(maxsize=16)
def curve(window_min: int, mix: str = "regional", basis: str = "group_hourly") -> Curve:
    return Curve(window_min, mix, basis)


def coincidence_for(choice: str) -> Callable[[int], float]:
    """Block 7's peak multiplier for `block7.peak_multiplier`."""
    if choice == "placeholder":
        from gisele.core.block3.profiles import coincidence

        return coincidence
    if choice not in _WINDOW:
        raise ValueError(f"block7.peak_multiplier: unknown choice {choice!r}")
    basis = "mean_household" if choice.endswith("_mean_household") else "group_hourly"
    return curve(_WINDOW[choice], "regional", basis)


def provenance() -> dict[str, Any]:
    side = _dir() / TABLE.replace(".csv", ".json")
    meta = json.loads(side.read_text(encoding="utf-8")) if side.exists() else {}
    return {
        "tag": TAG,
        "source": "RAMP archetype inputs of Stevanato (2026), Load-demand archetypes for rural "
        "users in "
        "Sub-Saharan Africa, v1.0.0, Zenodo, doi 10.5281/zenodo.22832973 (CC BY 4.0), "
        "inputs_ramp_excel.zip, zone F3 and regime OM, run with rampdemand 0.5.0 (Lombardi et "
        "al. 2019)",
        "script": "scripts/peak_multiplier.py",
        "pool_script": "scripts/ramp_pool.py",
        "table": f"gisele/data/tables/{TABLE}",
        "build": meta,
    }
