"""What the range search's passes would otherwise compute again in every pass: the parsed tables a
pass reads that no tariff changes. Only the spawned child of `gisele.api.range_process` uses it:
while the child warms up and searches, five functions a pass calls answer from the run's memo
(`using`); everywhere else, and outside those blocks, they are the run's own functions.

The steps' code is left as it is, byte for byte: the memo wraps the five functions from
outside (`install`), so the code each step hashes in the code-versions lock does not move and
no cached result is reused under code it was not computed with. Each wrapper was written
against its function's code as `WRAPPED` records it; `tests/api/test_pass_memo.py` fails when
that code moves, so the wrapper's key is read again against what the function then reads.

Each entry is keyed on the inputs it is computed from, by value (the bytes or the text
parsed, never an object's identity), and holds what the same function returns on them, so a
pass reads the same numbers with or without it. Callers get copies of anything they could
change in place. Bounded: the least recently used entry goes first."""

from __future__ import annotations

import json
import threading
from collections import OrderedDict
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from typing import Any, TypeVar

import numpy as np

T = TypeVar("T")

# entries a run keeps in its child: a pass adds about one (its own design year) beside the
# few that hold for the whole search, and up to four passes run at once
MAX_ENTRIES = 24

# each wrapped function's code as the code-versions lock digests it (`scripts/code_versions`:
# its syntax tree without docstrings) when its wrapper's key was last read against it
WRAPPED = {
    "gisele.api.runner:twin_table": "9275d5c3cc68fda8",
    "gisele.api.runner:cost_catalogue": "abaf17633b4ffb31",
    "gisele.api.network_run:design_year_load": "993fbe91f9cbde8f",
    "gisele.api.productive_v2:tables": "2d3c47ee2806c1af",
    "gisele.core.wealth:NationalWealth.cdfs": "f4af911f1b70faf0",
}


class PassMemo:
    """A bounded, thread-safe memo of values keyed on their inputs."""

    def __init__(self, max_entries: int = MAX_ENTRIES) -> None:
        self.max_entries = max_entries
        self._data: OrderedDict[Hashable, Any] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, key: Hashable, compute: Callable[[], T]) -> T:
        """The value at `key`, computed once by `compute` (outside the lock: two threads
        may compute the same value, and the first stored is kept)."""
        with self._lock:
            if key in self._data:
                self._data.move_to_end(key)
                self.hits += 1
                return self._data[key]  # type: ignore[no-any-return]
            self.misses += 1
        value = compute()
        with self._lock:
            if key in self._data:
                return self._data[key]  # type: ignore[no-any-return]
            self._data[key] = value
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)
        return value

    def __len__(self) -> int:
        return len(self._data)


# the memo the wrappers answer from, None when no `using` block is open (the wrappers then
# call the run's own functions); one at a time, as a child runs one task at a time
_ACTIVE: PassMemo | None = None
_INSTALL = threading.Lock()
_OPEN = 0
_ORIGINAL: dict[str, Any] = {}


def active() -> PassMemo | None:
    return _ACTIVE


@contextmanager
def using(memo: PassMemo) -> Iterator[PassMemo]:
    """The five functions answer from `memo` until the block ends, and are the run's own
    again once the last open block ends."""
    global _ACTIVE, _OPEN
    with _INSTALL:
        if _OPEN == 0:
            install()
        _OPEN += 1
        before, _ACTIVE = _ACTIVE, memo
    try:
        yield memo
    finally:
        with _INSTALL:
            _ACTIVE = before
            _OPEN -= 1
            if _OPEN == 0:
                uninstall()


def install() -> None:
    """Each of the five functions replaced by its wrapper where its callers read it: every
    caller reads it from its module (or its class) when it calls it."""
    from gisele.api import network_run, productive_v2, runner
    from gisele.core.wealth import NationalWealth

    if _ORIGINAL:
        return
    _ORIGINAL.update(
        twin_table=runner.twin_table,
        cost_catalogue=runner.cost_catalogue,
        design_year_load=network_run.design_year_load,
        tables=productive_v2.tables,
        cdfs=NationalWealth.cdfs,
    )
    runner.twin_table = _twin_table
    runner.cost_catalogue = _cost_catalogue
    network_run.design_year_load = _design_year_load
    productive_v2.tables = _tables
    NationalWealth.cdfs = _cdfs  # type: ignore[method-assign]


def uninstall() -> None:
    """The five functions put back."""
    from gisele.api import network_run, productive_v2, runner
    from gisele.core.wealth import NationalWealth

    if not _ORIGINAL:
        return
    runner.twin_table = _ORIGINAL["twin_table"]
    runner.cost_catalogue = _ORIGINAL["cost_catalogue"]
    network_run.design_year_load = _ORIGINAL["design_year_load"]
    productive_v2.tables = _ORIGINAL["tables"]
    NationalWealth.cdfs = _ORIGINAL["cdfs"]  # type: ignore[method-assign]
    _ORIGINAL.clear()


def _twin_table(state: Any) -> Any:
    """Block 2's building table, parsed once a run, keyed on its bytes; a copy each call."""
    from gisele.core.types import FeatureSet

    original = _ORIGINAL["twin_table"]
    memo = _ACTIVE
    if memo is None:
        return original(state)
    data = state.results["block2"].files["buildings.parquet"]
    t = memo.get(("twin_table", data), lambda: original(state))
    return FeatureSet(
        geometry=t.geometry.copy(),
        columns={k: v.copy() for k, v in t.columns.items()},
        crs=t.crs,
    )


def _cost_catalogue(state: Any) -> dict[str, Any]:
    """The unit-cost catalogue with the user's edits, parsed once a run, keyed on the
    catalogue's texts, its mode and the edits; a dict of its own each call over the same
    frozen rows."""
    from gisele.core.costs import DEFAULT_CATALOGUE_MODE
    from gisele.core.costs_regional import DEFAULT_REGIONAL, REGIONAL_CATALOGUES
    from gisele.data import adapters

    original = _ORIGINAL["cost_catalogue"]
    memo = _ACTIVE
    if memo is None:
        return original(state)  # type: ignore[no-any-return]
    text, _prov = adapters.COST_CATALOGUE.text(state.data.ctx)
    # The regional table and the site's country, read only where a table is named (the function
    # reads the site's country only then)
    regional = state.params.assumptions.get("catalogue.regional", DEFAULT_REGIONAL)
    named = REGIONAL_CATALOGUES.get(regional) is not None
    key = (
        "cost_catalogue",
        text,
        state.params.assumptions.get("catalogue.mode", DEFAULT_CATALOGUE_MODE),
        regional if named else None,
        state.aoi.iso3 if named else None,
        adapters.COST_CATALOGUE_06.package_text(),
        json.dumps(state.params.for_block("catalogue"), sort_keys=True, default=repr),
    )
    return dict(memo.get(key, lambda: original(state)))


def _design_year_load(state: Any) -> tuple[int, np.ndarray]:
    """Block 4's year of largest demand and its hours, keyed on block 4's hourly year's
    bytes (a pass's own block 4, which several of its steps read); a copy each call."""
    original = _ORIGINAL["design_year_load"]
    memo = _ACTIVE
    if memo is None:
        return original(state)  # type: ignore[no-any-return]
    data = state.results["block4"].files["load_8760.parquet"]
    dy, hours = memo.get(("design_year_load", data), lambda: original(state))
    return dy, hours.copy()


def _tables(ctx: Any) -> tuple[Any, Any, list[str]]:
    """Productive use v2's catalogue and criteria, parsed once a run, keyed on the tables'
    texts and sources and the two versions; shared and only read, as the run's own are."""
    from gisele.api import productive_v2 as pv
    from gisele.data import adapters

    original = _ORIGINAL["tables"]
    memo = _ACTIVE
    if memo is None:
        return original(ctx)  # type: ignore[no-any-return]
    texts = tuple(
        (a.filename, *pv._table_text(ctx, a))
        for a in adapters.PRODUCTIVE_V2_TABLES
        if a is not adapters.PRODUCTIVE_V2_CALENDAR
    )
    key = (
        "productive_v2_tables",
        adapters.PRODUCTIVE_V2_CATALOGUE.version,
        adapters.PRODUCTIVE_V2_CRITERIA.version,
        texts,
    )
    cat, crit, src = memo.get(key, lambda: original(ctx))
    return cat, crit, list(src)


def _cdfs(self: Any, rho2: float, grid: np.ndarray | None = None) -> tuple[np.ndarray, Any, Any]:
    """The country's wealth copula CDFs on the default grid, keyed on the histogram's arrays
    and the between-cell share; copies each call."""
    original = _ORIGINAL["cdfs"]
    memo = _ACTIVE
    if memo is None or grid is not None:
        return original(self, rho2, grid)  # type: ignore[no-any-return]
    key = (
        "national-wealth-cdfs",
        self.m.tobytes(),
        self.w_all.tobytes(),
        self.w_rural.tobytes(),
        float(rho2),
    )
    z, f_all, f_rural = memo.get(key, lambda: original(self, rho2))
    return z.copy(), np.array(f_all, copy=True), np.array(f_rural, copy=True)
