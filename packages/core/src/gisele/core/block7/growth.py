"""Population growth in the network's customers.

New households live in the mapped homesteads (densification), so a building's households, and the
load they add, are today's times the year's index. Meters are whole: they are given out by
cumulative rounding along the order the connected set is drawn in, so any set the draw stops at
holds the right number of meters to the nearest one."""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np


def meters_of(households: np.ndarray, order: Sequence[int], index: float) -> np.ndarray:
    """Each building's household meters in a year whose households are `index` times today's."""
    if index == 1.0:
        return np.asarray(np.rint(households), dtype=np.int64)
    idx = np.asarray(list(order), dtype=np.int64)
    run = np.floor(np.cumsum(np.asarray(households, dtype=np.float64)[idx] * index) + 0.5)
    out = np.zeros(len(households), dtype=np.int64)
    out[idx] = np.diff(np.r_[0.0, run]).astype(np.int64)
    return out
