"""The national wealth table is kept per country. Every country's index and tile table carry the
same version strings, so a memo keyed by the versions alone handed one country's table to the next
country's sites in a warm process: their cells matched none, and their consumption read nothing."""

from __future__ import annotations

import numpy as np

from gisele.data import adapters, wealth


def _tables(keys: list[int], rwi: list[float]) -> tuple[wealth.RwiTable, wealth.TileTable]:
    k = np.array(keys, dtype=np.int64)
    n = len(keys)
    r = wealth.RwiTable(
        x=np.zeros(n),
        y=np.zeros(n),
        key=k,
        rwi=np.array(rwi, dtype=float),
        err=np.full(n, 0.3),
        version="2021-04-08",
    )
    t = wealth.TileTable(
        key=k,
        persons=np.full(n, 100.0),
        rural_persons=np.full(n, 60.0),
        households=np.full(n, 20.0),
        buildings=np.full(n, 25.0),
        version="v2-same-for-every-country",
    )
    return r, t


def test_two_countries_with_the_same_versions_keep_their_own_tables() -> None:
    adapters.MEMO.clear()
    nga = wealth.national(*_tables([11, 12, 13], [-0.4, 0.1, 0.9]), "NGA")
    uga = wealth.national(*_tables([21, 22], [-0.2, 0.5]), "UGA")
    assert set(nga.rwi) == {11, 12, 13}
    assert set(uga.rwi) == {21, 22}
    # the same country read again in the same process is the memoised table
    assert wealth.national(*_tables([11, 12, 13], [-0.4, 0.1, 0.9]), "nga") is nga
