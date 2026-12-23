"""Written before the code."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from gisele.api import mgpy_run, runner


def test_the_engine_gives_block_6s_answer_where_there_is_no_load(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    years = np.repeat([1, 2], 8760)
    monkeypatch.setattr(runner, "served_load", lambda state: (years, np.zeros(len(years))))
    calls: list[tuple[Any, ...]] = []

    def preview(*args: Any, **kwargs: Any) -> str:
        calls.append(args)
        return "block 6's no-load answer"

    def no_solve(*args: Any, **kwargs: Any) -> Any:
        raise AssertionError("MicroGridsPy must not run without load")

    monkeypatch.setattr(runner, "_block6", preview)
    monkeypatch.setattr(mgpy_run, "mgpy_inputs", no_solve)
    state = SimpleNamespace()
    out = mgpy_run.mgpy_supply(state, "representative", True, 12.0, False)
    assert out == "block 6's no-load answer"
    assert calls == [(state, "representative", True, 12.0, False)]
