"""The web app's graph fixture is the graph the server declares today, with the server's own re-run
sets for the Study options page's keys: the page's mirror of the rule is tested against these, so a
change to the graph that the fixture misses fails here. Refresh it with `uv run python
scripts/graph_fixture.py`."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _script():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "graph_fixture", ROOT / "scripts" / "graph_fixture.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_web_apps_graph_fixture_is_the_server_graph_of_today() -> None:
    mod = _script()
    assert mod.OUT.read_text() == mod.text(), "run `uv run python scripts/graph_fixture.py`"
