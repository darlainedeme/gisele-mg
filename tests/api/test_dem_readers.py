"""Every step that reads the DEM moves its version when the DEM adapter's version moves.

A step's cache key carries the step's own version, not the adapter's, so a reader left behind is
served answers read on the old grid.

The 3D ground is the one reader whose key names the adapter's version itself
(`model3d.terrain`), so it needs no row here. Its key is checked below instead."""

from __future__ import annotations

import ast
import re
from itertools import pairwise
from pathlib import Path

from gisele.core.block4 import income, productive
from gisele.core.block4 import v2 as productive_v2_core
from gisele.core.block5 import siting
from gisele.data import resource

ROOT = Path(__file__).resolve().parents[2]

# each version of the DEM adapter, with the version every reader carried when the adapter
# moved to it. A new adapter version needs a new row, and every reader in it must have moved
READS_AT = {
    "dem/3": {
        "block5": "block5/19",
        "block4": "block4/20",
        "block4v2": "block4v2/6",
        "block4_income": "block4_income/3",
    },
}

# the readers' versions as the code carries them
READERS = {
    "block5": siting.CODE_VERSION,
    "block4": productive.CODE_VERSION,
    "block4v2": productive_v2_core.CODE_VERSION,
    "block4_income": income.CODE_VERSION,
}

# every function that reads the DEM, by file and function, with the reader whose version
# covers it; `None` is a reader that keys on the adapter's version itself
WHERE = {
    ("packages/api/src/gisele/api/runner.py", "_block5"): "block5",
    ("packages/api/src/gisele/api/runner.py", "_hydro_inputs"): "block5",
    ("packages/api/src/gisele/api/productive_v2.py", "site_features"): "block4v2",
    ("packages/api/src/gisele/api/model3d.py", "terrain"): None,
    # the raster store: each run's elevation band, stored with the run and
    # never read by another, its manifest naming the DEM's dataset version
    ("packages/api/src/gisele/api/raster_store.py", "_elevation"): None,
}
# where the run's DEM layers are fetched for the steps above to read: not a reader itself
FETCHERS = {("packages/api/src/gisele/api/sitedata.py", "_fetchers")}

# The pinned fitter accepts a caller-supplied grid and has no adapter access or
# cache. Keep this input-only use explicit without assigning it a run-step version.
SUPPLIED_GRIDS = {("packages/core/src/gisele/core/pv_layout/flood.py", "flood_screen")}

READ = re.compile(r"DEM\.fetch_bounds|\.get\(\s*[\"']dem(?:_wide|_hydro)?[\"']")


def _number(version: str) -> int:
    return int(version.rsplit("/", 1)[1])


def test_the_adapter_s_version_has_a_row() -> None:
    assert resource.DEM.code_version in READS_AT, (
        f"the DEM adapter is {resource.DEM.code_version}: move the version of every reader "
        f"({', '.join(sorted(READERS))}) with a line naming it, and add its row to READS_AT"
    )


def test_every_reader_moved_each_time_the_adapter_did() -> None:
    rows = list(READS_AT.items())
    for (_, before), (version, after) in pairwise(rows):
        stayed = [r for r in READERS if _number(after[r]) <= _number(before[r])]
        assert stayed == [], f"{', '.join(stayed)} did not move with {version}"


def test_no_reader_is_older_than_its_row() -> None:
    row = READS_AT[resource.DEM.code_version]
    assert set(row) == set(READERS)
    behind = {r: v for r, v in READERS.items() if _number(v) < _number(row[r])}
    assert behind == {}


def _reads() -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for pkg in ("api", "core", "data"):
        for path in sorted((ROOT / "packages" / pkg / "src").rglob("*.py")):
            src = path.read_text(encoding="utf-8")
            hits = [n for n, line in enumerate(src.splitlines(), 1) if READ.search(line)]
            if not hits:
                continue
            fns = [
                (f.lineno, f.end_lineno or f.lineno, f.name)
                for f in ast.walk(ast.parse(src))
                if isinstance(f, ast.FunctionDef | ast.AsyncFunctionDef)
            ]
            rel = path.relative_to(ROOT).as_posix()
            for n in hits:
                inner = min(
                    (f for f in fns if f[0] <= n <= f[1]),
                    key=lambda f: f[1] - f[0],
                    default=None,
                )
                found.add((rel, inner[2] if inner else "<module>"))
    return found


def test_every_function_that_reads_the_dem_is_listed() -> None:
    # a new reader of the DEM must name the step version that carries it, or it is the
    # slip this file guards against
    assert _reads() == set(WHERE) | FETCHERS | SUPPLIED_GRIDS


def test_the_3d_ground_keys_on_the_adapter_s_version() -> None:
    src = (ROOT / "packages/api/src/gisele/api/model3d.py").read_text(encoding="utf-8")
    fn = next(
        f
        for f in ast.walk(ast.parse(src))
        if isinstance(f, ast.FunctionDef) and f.name == "terrain"
    )
    body = ast.get_source_segment(src, fn) or ""
    assert "resource.DEM.code_version" in body
