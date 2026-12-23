"""A step's code, or anything it reads, changed while its cache key did not, fails here: a run would
be served answers the old code computed. It happened once: block 6's LP went to one HiGHS thread
without its version moving. `code_versions.lock.json` holds each step's code as of its last version;
`uv run python scripts/code_versions.py` writes it again."""

from __future__ import annotations

import ast
import copy
import importlib.util
import sys
from typing import Any

import pytest

SCRIPT = "code_versions"


def _script() -> Any:
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / f"{SCRIPT}.py"
    spec = importlib.util.spec_from_file_location(SCRIPT, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[SCRIPT] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def cv() -> Any:
    return _script()


@pytest.fixture(scope="module")
def now(cv: Any) -> dict[str, Any]:
    return cv.build()


def test_every_step_whose_code_changed_has_a_new_cache_key(cv: Any, now: dict[str, Any]) -> None:
    import json

    lock = json.loads(cv.LOCK.read_text())
    unbumped, stale = cv.problems(lock, now)
    assert not unbumped, (
        "bump these steps' versions, a helper's in `uses`, or the code version:\n  "
        + "\n  ".join(unbumped)
    )
    assert not stale, (
        "the lock is out of date (`uv run python scripts/code_versions.py`):\n  "
        + "\n  ".join(stale)
    )


def test_block_6_reads_its_lp(now: dict[str, Any]) -> None:
    """The case that started it: lp.py is block 6's code, so a change to it asks for a bump
    of block 6's version."""
    assert "gisele.core.block6.lp" in now["steps"]["block6"]["reads"]
    assert "gisele.core.block6.lp" in now["steps"]["block6_preview"]["reads"]


def test_a_change_without_a_bump_fails_and_with_one_asks_for_the_lock(
    cv: Any, now: dict[str, Any]
) -> None:
    lock = copy.deepcopy(now)
    lock["code"]["gisele.core.block6.lp"] = "0" * 16
    for s in lock["steps"].values():
        if "gisele.core.block6.lp" in s["reads"]:
            s["code"] = "an older code"
    unbumped, stale = cv.problems(lock, now)
    names = {u.split(" ")[0] for u in unbumped}
    assert "block6" in names and "block6_preview" in names
    assert all("gisele.core.block6.lp" in u for u in unbumped)
    assert not stale
    # the same change under a bumped version: no step left unbumped, the lock is stale
    for nid in names:
        lock["steps"][nid]["key"] = "an older key"
    unbumped, stale = cv.problems(lock, now)
    assert not unbumped and stale


def test_a_step_reading_a_layer_reads_its_fetcher_only(now: dict[str, Any]) -> None:
    """The run's data are read layer by layer: block 5 reads the solar year's fetcher, block 2
    does not, so a change to the solar fetch asks block 5 for a bump and block 2 for none."""
    b5, b2 = now["steps"]["block5"]["reads"], now["steps"]["block2"]["reads"]
    assert "gisele.api.sitedata:SiteData[solar]" in b5
    assert "gisele.api.sitedata:SiteData[solar]" not in b2
    assert "gisele.api.sitedata:SiteData[roads]" in b2


def test_comments_and_docstrings_are_not_code(cv: Any) -> None:
    a = 'def f(x):\n    """Twice x."""\n    return 2 * x\n'
    b = "def f(x):\n    # twice x, as the spec says\n    return 2 * x  # not 3\n"
    c = "def f(x):\n    return 3 * x\n"
    assert cv._digest(ast.parse(a)) == cv._digest(ast.parse(b))
    assert cv._digest(ast.parse(a)) != cv._digest(ast.parse(c))
