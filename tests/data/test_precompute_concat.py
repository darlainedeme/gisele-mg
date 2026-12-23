"""The precompute reader joins partitions that disagree on an all-null column (a window
across two partitions, one with no lit building: `served` typed null there, bool elsewhere)."""

from __future__ import annotations

import pyarrow as pa

from gisele.data.precompute import concat


def test_a_column_all_null_in_one_partition_is_promoted() -> None:
    a = pa.table({"id": ["a", "b"], "served": pa.array([None, None], type=pa.null())})
    b = pa.table({"id": ["c"], "served": pa.array([True])})
    t = concat([a, b])
    assert t.num_rows == 3
    assert t.column("served").type == pa.bool_()
    assert t.column("served").to_pylist() == [None, None, True]
