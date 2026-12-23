"""Before, block 6 raised and the run failed."""

from __future__ import annotations

import dataclasses
from typing import Any

from gisele.core.block6 import lp, supply
from tests.core.test_second_step import NO_STEP, STEP, _size


def test_a_step_the_plant_cannot_serve_is_not_taken(monkeypatch: Any) -> None:
    real = lp.solve

    def no_first_step(*args: Any, **kwargs: Any) -> Any:
        sol = real(*args, **kwargs)
        if kwargs.get("size_caps") is not None:  # the first step's solve alone
            return dataclasses.replace(sol, status="Infeasible")
        return sol

    monkeypatch.setattr(supply.lp, "solve", no_first_step)
    out = _size(**STEP)
    assert out.status == "computed"
    step = out.second_step
    assert step["year"] == 10 and not step["applied"]
    assert "even the whole plant cannot serve year 10" in step["note"]
    # the plant and its yearly replay are the plant bought whole
    whole = _size(**NO_STEP)
    for k, v in whole.sizes.items():
        assert out.sizes[k].value == v.value
    assert out.fuel["asset_ageing"] == whole.fuel["asset_ageing"]
    assert out.fuel["litres_by_year"] == whole.fuel["litres_by_year"]
