"""B1's printed version: the affordability steps key affordability/24 (22 on its branch)
and print it only on a run where block 6 sized a hydro scheme (its hydro record has
candidates), where the curve's cost reaches the loop's passes; every other run prints
affordability/23 and keeps its bytes."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from gisele.api import affordability as aff
from gisele.api import runner
from gisele.core.block9 import loop as lp


def _with_block6(monkeypatch: pytest.MonkeyPatch, block6: Any) -> None:
    def output_json(state: Any, block: str) -> Any:
        if isinstance(block6, Exception):
            raise block6
        return block6

    monkeypatch.setattr(runner, "output_json", output_json)


@pytest.mark.parametrize(
    ("block6", "printed"),
    [
        ({"hydro": {"candidates": [{"rating_kw": 84.61}]}}, "affordability/24"),
        ({"hydro": {"candidates": []}}, "affordability/23"),
        ({"hydro": None}, "affordability/23"),
        ({}, "affordability/23"),
        (KeyError("block6"), "affordability/23"),
    ],
)
def test_affordability_prints_24_only_where_a_hydro_scheme_was_sized(
    monkeypatch: pytest.MonkeyPatch, block6: Any, printed: str
) -> None:
    _with_block6(monkeypatch, block6)
    for model in (aff.AffordabilityResult, aff.RangeResult):
        out = model(site_id="s", mode="cost_reflective", status="none")
        assert out.code_version == lp.OUTPUT_VERSION == "affordability/23"
        res = aff._printed(SimpleNamespace(), SimpleNamespace(output=out))
        assert res.output.code_version == printed
    # since 25 (the no-feasible-network label), 27 (the cost-covering design, a file of its own) and
    # 28 (the irrigation points) the step keys 28; the population plan keys 29. A hydro run still
    # prints 24, a labelled run 25 and a run with irrigation points 28
    assert lp.AFFORDABILITY_VERSION == aff.CODE_VERSION == "affordability/37"
    assert lp.IRRIGATION_OUTPUT_VERSION == "affordability/28"
    assert lp.NO_NETWORK_OUTPUT_VERSION == "affordability/25"
    assert lp.HYDRO_OUTPUT_VERSION == "affordability/24"
