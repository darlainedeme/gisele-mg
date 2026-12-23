"""Rules of the costs.

1. Import duty on labour at replacement (block8.replacement_duty_hardware_only). The first build
   charges duty on an imported line's hardware and VAT on everything; a replacement charged duty on
   the hardware and its installation labour.
2. The grid comparison on two bases (block9.grid_comparison_same_basis). Under the investor lens the
   mini-grid was discounted at the WACC and the grid at the utility's rate, and lost energy was
   charged to the grid alone."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.core.block8.costing import PARAMS as PARAMS_8
from gisele.core.block8.costing import run_costs
from gisele.core.block9 import cashflow as cf
from gisele.core.block9 import grid as gm
from gisele.core.block9.model import PARAMS as PARAMS_9
from gisele.core.block9.model import _setup
from tests.core.test_block8 import RAW
from tests.core.test_block8 import _inputs as inputs_8
from tests.core.test_block9 import _inputs as inputs_9

ON_8 = {"block8.replacement_duty_hardware_only": True}
ON_9 = {"block9.grid_comparison_same_basis": True}
OFF_8 = {"block8.replacement_duty_hardware_only": False}
OFF_9 = {"block9.grid_comparison_same_basis": False}
# These tests are about the duty on a replacement, not ageing, so block 8 runs with ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}


@pytest.mark.parametrize(
    ("params", "key"),
    [(PARAMS_8, "replacement_duty_hardware_only"), (PARAMS_9, "grid_comparison_same_basis")],
)
def test_each_switch_is_declared_off_by_default(params: dict[str, Any], key: str) -> None:
    assert params[key].value is True


def test_a_replacement_pays_duty_on_its_hardware_only() -> None:
    r = run_costs(inputs_8(assumptions={**RAW, **ON_8}, asset_ageing=NO_AGEING))
    reps = {(x.component, x.year): x.amount_usd for x in r.replacements}
    # the generator: 1,500 of hardware and 10% labour, 1,650; duty 5% of the 1,500, 75; VAT 10%
    # of 1,725: 1,897.50, where duty on the 1,650 gave 1,905.75
    assert reps[("generator", 8)] == 1897.5
    # the PV inverter 800: 880 + 40, with VAT 1,012; battery and BMS 4,400: 4,840 + 220, 5,566
    assert reps[("PV inverter", 10)] == 1012.0
    assert reps[("battery", 10)] == 5566.0


def test_off_a_replacement_costs_what_it_did() -> None:
    base = run_costs(inputs_8(assumptions={**RAW, **OFF_8}, asset_ageing=NO_AGEING))
    off = run_costs(
        inputs_8(
            assumptions={**RAW, "block8.replacement_duty_hardware_only": False},
            asset_ageing=NO_AGEING,
        )
    )
    assert base.model_dump_json() == off.model_dump_json()
    assert "replacement_duty_hardware_only" not in base.parameters


def _compare(lens: str, unserved: float, **assumptions: Any) -> tuple[dict[str, Any], Any]:
    inp: Any = inputs_9(500.0)
    inp.lens = lens
    inp.assumptions = {**(inp.assumptions or {}), **assumptions}
    s = _setup(inp)
    g = gm.GridInputs(**{**inp.grid.__dict__, "minigrid_unserved_share": unserved})
    return gm.compare(g, s, inp), (g, s, inp)


def test_the_investor_discounts_both_options_at_its_own_rate() -> None:
    out, (_, s, _i) = _compare("investor", 0.0, **ON_9)
    assert out["rates"]["grid"] == out["rates"]["minigrid"] == s.case.finance.wacc_real
    off, _ = _compare("investor", 0.0, **OFF_9)
    assert off["rates"]["grid"] != off["rates"]["minigrid"]


@pytest.mark.parametrize("lens", ["planner", "investor"])
def test_lost_energy_is_charged_to_both_options(lens: str) -> None:
    out, (g, s, inp) = _compare(lens, 0.02, **ON_9)
    c = s.case.costs
    r = out["rates"]["minigrid"]
    costs = cf.npv(c.capex + c.opex + c.replacement, r)
    kwh = np.asarray(g.kwh_by_year, dtype=float)[: inp.demand.years]
    lost = kwh * 0.02 / 0.98 * g.voll_usd_kwh
    pv = float(np.sum(lost / (1.0 + r) ** np.arange(1, len(kwh) + 1)))
    mg = out["options"]["minigrid"]
    assert mg["reliability_pv_usd"] == pytest.approx(pv, abs=0.01)
    assert mg["npc_usd"] == pytest.approx(costs + pv, abs=0.01)
    off, _ = _compare(lens, 0.02, **OFF_9)
    assert off["options"]["minigrid"]["npc_usd"] == pytest.approx(costs, abs=0.01)
    assert "reliability_pv_usd" not in off["options"]["minigrid"]
