"""Block 3's hourly file with electric cooking on. Each row's cooking year, its participants ramped
as the connections are, is in the site totals block 6 sizes on, and the P50's alone beside them
(`p50_cooking_kw`); the households' part the power floor lifts (`p50_residential_kw`) stays the
baseline's. Off, no such column: the default's bytes (the demand golden and the off goldens hold the
rest)."""

from __future__ import annotations

import io
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest

from gisele.api.runner import _profile_8760
from tests.core.test_block3_cooking import ON, _run


def _table(result: Any) -> Any:
    return pq.read_table(io.BytesIO(_profile_8760(result)))


@pytest.fixture(scope="module")
def tables() -> tuple[Any, Any, Any]:
    on = _run(ON)
    return _table(_run()), _table(on), on


def test_off_has_no_cooking_column(tables: tuple[Any, Any, Any]) -> None:
    off, _, _ = tables
    assert "p50_cooking_kw" not in off.column_names


def test_on_adds_the_cooking_to_the_totals_only(tables: tuple[Any, Any, Any]) -> None:
    off, on, result = tables
    assert on.num_rows == off.num_rows
    cook = on["p50_cooking_kw"].to_numpy().astype(np.float64)
    added = on["p50_kw"].to_numpy().astype(np.float64) - off["p50_kw"].to_numpy()
    assert np.allclose(added, cook, atol=1e-4)
    assert (cook >= 0).all() and cook.sum() > 0
    # the households' part the power floor lifts is the baseline's
    assert np.array_equal(on["p50_residential_kw"].to_numpy(), off["p50_residential_kw"].to_numpy())
    for q in ("p10", "p90"):
        assert (on[f"{q}_kw"].to_numpy() >= off[f"{q}_kw"].to_numpy() - 1e-4).all()
    # year by year, the P50 draw's cooking year times the connections' ramp
    s = result.series["central"]
    years = on["year"].to_numpy()
    for i, r in enumerate(np.asarray(s["ramp"])):
        base = s["cooking_first"]["p50"] if i == 0 else s["cooking"]["p50"]
        got = cook[years == i + 1]
        assert np.allclose(got, np.asarray(base) * r, atol=1e-5)
