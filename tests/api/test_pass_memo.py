"""The range search's pass memo: in the spawned child, what a pass reads that no tariff changes is
parsed once a run, keyed on its inputs, and gives the same values as without it; every caller gets
copies of its own; outside `using` the five functions are the run's own; and each wrapper was
written against the code its function has now."""

from __future__ import annotations

import ast
import importlib.util
import io
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely

from gisele.api import network_run, pass_memo, runner
from gisele.api import productive_v2 as pv
from gisele.api.pass_memo import PassMemo, using
from gisele.api.runner import RunParams
from gisele.core.types import FeatureSet
from gisele.core.wealth import NationalWealth
from gisele.data import geoparquet

ROOT = Path(__file__).resolve().parents[2]


def _cv() -> Any:
    spec = importlib.util.spec_from_file_location(
        "code_versions", ROOT / "scripts" / "code_versions.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("code_versions", mod)
    spec.loader.exec_module(mod)
    return mod


def test_each_wrapper_was_written_against_its_function_as_it_is() -> None:
    """A wrapped function whose code moved: read the wrapper's key against what the function
    now reads (every input of its result, by value), then record the new digest here."""
    cv = _cv()
    got: dict[str, str] = {}
    for name in pass_memo.WRAPPED:
        mod, fn = name.split(":")
        cls, _, meth = fn.partition(".")
        node = cv.load(mod).defs[cls]
        if meth:
            assert isinstance(node, ast.ClassDef)
            node = next(n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == meth)
        got[name] = cv.part_digest(node)
    assert got == pass_memo.WRAPPED


def test_memo_computes_once_and_is_bounded() -> None:
    memo = PassMemo(max_entries=2)
    calls: list[str] = []

    def make(k: str) -> str:
        calls.append(k)
        return k.upper()

    assert memo.get(("a",), lambda: make("a")) == "A"
    assert memo.get(("a",), lambda: make("a")) == "A"
    memo.get(("b",), lambda: make("b"))
    memo.get(("a",), lambda: make("a"))  # a is now the most recent
    memo.get(("c",), lambda: make("c"))  # evicts b, the least recent
    assert len(memo) == 2
    memo.get(("a",), lambda: make("a"))
    memo.get(("b",), lambda: make("b"))
    assert calls == ["a", "b", "c", "b"]


def test_memo_under_threads_keeps_the_first_value() -> None:
    memo = PassMemo()
    got: list[object] = []

    def run() -> None:
        got.append(memo.get(("k",), lambda: object()))

    threads = [threading.Thread(target=run) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({id(x) for x in got}) == 1


def test_outside_using_the_functions_are_the_runs_own() -> None:
    own = (
        runner.twin_table,
        runner.cost_catalogue,
        network_run.design_year_load,
        pv.tables,
        NationalWealth.cdfs,
    )
    with using(PassMemo()):
        assert runner.twin_table is not own[0]
        with using(PassMemo()):
            assert pass_memo.active() is not None
        assert runner.twin_table is not own[0]  # the outer block is still open
    assert pass_memo.active() is None
    assert (
        runner.twin_table,
        runner.cost_catalogue,
        network_run.design_year_load,
        pv.tables,
        NationalWealth.cdfs,
    ) == own


def _state(files: dict[str, dict[str, bytes]]) -> SimpleNamespace:
    return SimpleNamespace(results={k: SimpleNamespace(files=v) for k, v in files.items()})


def _twin_bytes() -> bytes:
    fs = FeatureSet(
        geometry=np.array([shapely.Point(1.0, 2.0), shapely.Point(3.0, 4.0)], dtype=object),
        columns={"id": np.array(["a", "b"], dtype=object), "lon": np.array([1.0, 3.0])},
    )
    return geoparquet.to_bytes(geoparquet.to_arrow(fs))


def test_twin_table_is_the_same_and_a_copy() -> None:
    s = _state({"block2": {"buildings.parquet": _twin_bytes()}})
    plain = runner.twin_table(s)  # type: ignore[arg-type]
    with using(PassMemo()) as memo:
        first = runner.twin_table(s)  # type: ignore[arg-type]
        first.columns["lon"][0] = 99.0
        first.columns["extra"] = np.zeros(2)
        again = runner.twin_table(s)  # type: ignore[arg-type]
    assert memo.misses == 1 and memo.hits == 1
    assert set(again.columns) == set(plain.columns)
    for k, v in plain.columns.items():
        assert np.array_equal(again.columns[k], v)
    assert list(again.geometry) == list(plain.geometry)


def _load_bytes() -> bytes:
    rng = np.random.default_rng(1)
    years = np.repeat(np.arange(1, 4, dtype=np.int16), 8760)
    table = pa.table(
        {
            "year": pa.array(years),
            "hour": pa.array(np.tile(np.arange(8760, dtype=np.int16), 3)),
            "residential_public_kw": pa.array(rng.random(len(years)).astype(np.float32)),
            "productive_kw": pa.array(rng.random(len(years)).astype(np.float32)),
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink, compression="zstd")
    return sink.getvalue()


def test_design_year_load_is_the_same_and_a_copy() -> None:
    s = _state({"block4": {"load_8760.parquet": _load_bytes()}})
    plain = network_run.design_year_load(s)
    with using(PassMemo()) as memo:
        first = network_run.design_year_load(s)
        first[1][:] = -1.0
        again = network_run.design_year_load(s)
    assert memo.misses == 1 and memo.hits == 1
    assert again[0] == plain[0]
    assert again[1].dtype == plain[1].dtype and again[1].tobytes() == plain[1].tobytes()


def _national() -> NationalWealth:
    rng = np.random.default_rng(2)
    return NationalWealth(
        m=np.linspace(-5, 5, 400),
        w_all=rng.random(400),
        w_rural=rng.random(400),
        persons=1.0,
        rural_persons=1.0,
        cells=400,
        source="test",
    )


def test_national_cdfs_are_bit_for_bit_and_copies() -> None:
    nat = _national()
    want = {rho2: nat.cdfs(rho2) for rho2 in (0.3, 0.55)}
    grid = np.linspace(-1, 1, 5)
    on_grid = nat.cdfs(0.3, grid)
    with using(PassMemo()) as memo:
        for rho2 in (0.3, 0.3, 0.55):
            got = nat.cdfs(rho2)
            for a, b in zip(want[rho2], got, strict=True):
                assert a.tobytes() == b.tobytes()
            got[1][:] = 0.0
        assert nat.cdfs(0.3, grid)[1].tobytes() == on_grid[1].tobytes()  # never memoised
    assert memo.misses == 2 and memo.hits == 1


def test_productive_tables_are_the_same() -> None:
    cat0, crit0, src0 = pv.tables(None)
    with using(PassMemo()) as memo:
        cat1, crit1, src1 = pv.tables(None)
        cat2, _, src2 = pv.tables(None)
    assert memo.misses == 1 and memo.hits == 1
    assert cat1 is cat2 and src1 == src2 == src0 and src1 is not src2
    assert cat1.version == cat0.version and cat1.activities == cat0.activities
    assert cat1.params == cat0.params and crit1.weights == crit0.weights
    assert all(np.array_equal(cat1.shapes[k], v) for k, v in cat0.shapes.items())


@pytest.mark.parametrize(
    "assumptions",
    [{}, {"catalogue.pv_module": 0.31}, {"catalogue.pv_module": {"value": 0.29, "measured": True}}],
)
def test_cost_catalogue_is_the_same_and_keyed_on_the_edits(assumptions: dict[str, Any]) -> None:
    def state(a: dict[str, Any]) -> SimpleNamespace:
        return SimpleNamespace(data=SimpleNamespace(ctx=None), params=RunParams(assumptions=a))

    plain = runner.cost_catalogue(state(assumptions))  # type: ignore[arg-type]
    other = runner.cost_catalogue(state({}))  # type: ignore[arg-type]
    with using(PassMemo()) as memo:
        first = runner.cost_catalogue(state(assumptions))  # type: ignore[arg-type]
        first.clear()
        again = runner.cost_catalogue(state(assumptions))  # type: ignore[arg-type]
        unedited = runner.cost_catalogue(state({}))  # type: ignore[arg-type]
    assert memo.hits == (2 if not assumptions else 1)
    assert again == plain and unedited == other
    assert (plain != other) == bool(assumptions)  # the edit reaches the rows
