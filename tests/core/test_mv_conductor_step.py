"""- A sourced MV line row is a printed total for a whole line, and Uganda NES 2021's 33 kV total
  already includes a named 100 mm2 AAAC conductor. So on such a row the generic step over
  ACSR 25 is not added: the package rate stands whether block 7 selects ACSR 25, 50 or 100,
  with no downgrade credit, in block 7's MV option and in block 8's lines alike.
- Above 100 mm2 only a matched incremental package price may be added; with none, the line's
  costing is marked incomplete ("engineering required"), never the generic step.
- A row that includes only ACSR 25 (the named v5 mode's placeholder lines) keeps the step.
- The conductor block 7 selects is its electrical choice and does not change.
"""

from __future__ import annotations

import dataclasses
from types import SimpleNamespace

import pytest

from gisele.core.block7 import pricing
from gisele.core.block7.network import CODE_VERSION as BLOCK7_VERSION
from gisele.core.block8.costing import CODE_VERSION as BLOCK8_VERSION
from gisele.core.block8.costing import run_costs
from gisele.core.costs import (
    DEFAULT_CATALOGUE_MODE,
    V5_CATALOGUE_MODE,
    apply_mode,
    parse_catalogue,
)
from gisele.data.adapters import COST_CATALOGUE, COST_CATALOGUE_06
from tests.core.test_block8 import QUANTITIES, RAW, _inputs, _line

# These tests are about the conductor step over a package row, not ageing, so block 8 runs with
# ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}

BASE = parse_catalogue(COST_CATALOGUE.package_text())
REVISED_TEXT = COST_CATALOGUE_06.package_text()
ROW = "minigrid_mv_line_33kv"
STEPS = {"mv_conductor_acsr_50": 1.2, "mv_conductor_acsr_100": 0.8}  # km, wire-km / 3


def _costs(mode: str, conductor_km: dict[str, float]) -> object:
    cat = apply_mode(BASE, mode, REVISED_TEXT)
    q = dataclasses.replace(
        QUANTITIES, mv_line_row=ROW, mv_km=2.0, mv_conductor_km=dict(conductor_km)
    )
    return run_costs(_inputs(quantities=q, catalogue=cat, assumptions=RAW, asset_ageing=NO_AGEING))


def _design(metres: dict[int, float]) -> SimpleNamespace:
    """A stand-in MV design: block 7's pricing reads only its conductor metres."""
    return SimpleNamespace(cable_m=lambda: dict(metres))


def test_the_versions_move() -> None:
    assert BLOCK7_VERSION == "block7/55" and BLOCK8_VERSION == "block8/37"


def test_block7_adds_no_step_on_a_package_row() -> None:
    costs = dict(pricing.FALLBACK)
    d = _design({0: 1000.0, 1: 500.0, 2: 500.0})  # ACSR 25, 50 and 100, 2 km in all
    per_km = costs[ROW]
    package = pricing.mv_line_cost(d, "three_phase", 33.0, costs, package_rows=frozenset({ROW}))
    assert package == pytest.approx(2.0 * per_km)
    # the same design on a row that includes ACSR 25 only keeps today's step
    step = pricing.mv_line_cost(d, "three_phase", 33.0, costs)
    base = costs["mv_conductor_acsr_25"]
    extra = 0.5 * (costs["mv_conductor_acsr_50"] - base) + 0.5 * (
        costs["mv_conductor_acsr_100"] - base
    )
    assert step == pytest.approx(2.0 * per_km + extra)
    # another system's row is not the package's
    other = pricing.mv_line_cost(d, "three_phase", 33.0, costs, package_rows=frozenset({"x"}))
    assert other == pytest.approx(step)


def test_block8_prices_no_step_over_a_sourced_line() -> None:
    plain = _costs(DEFAULT_CATALOGUE_MODE, {})
    with_steps = _costs(DEFAULT_CATALOGUE_MODE, STEPS)
    for rid in STEPS:
        assert _line(with_steps, rid) == pytest.approx(0.0, abs=1e-9), rid
        line = next(x for x in with_steps.capex_lines if x.line == rid)  # type: ignore[attr-defined]
        assert "included in the package rate" in str(line.item)
    total = with_steps.capex["total"].value  # type: ignore[attr-defined]
    assert total == pytest.approx(plain.capex["total"].value, abs=0.01)  # type: ignore[attr-defined]
    assert not any("engineering required" in n for n in with_steps.notes)  # type: ignore[attr-defined]


def test_the_named_v5_mode_keeps_the_step() -> None:
    cat = apply_mode(BASE, V5_CATALOGUE_MODE, REVISED_TEXT)
    r = _costs(V5_CATALOGUE_MODE, STEPS)
    base = cat["mv_conductor_acsr_25"].central
    for rid, km in STEPS.items():
        assert _line(r, rid) == pytest.approx(km * (cat[rid].central - base), abs=0.01), rid


def test_a_conductor_beyond_the_package_is_engineering_required() -> None:
    """No size above ACSR 100 exists in block 7's family today; a quantity naming one over a
    package row gets no generic step and marks the costing incomplete."""
    r = _costs(DEFAULT_CATALOGUE_MODE, {"mv_conductor_acsr_150": 1.0})
    line = next(x for x in r.capex_lines if x.line == "mv_conductor_acsr_150")  # type: ignore[attr-defined]
    assert float(line.amount_usd.value) == pytest.approx(0.0, abs=1e-9)
    assert "engineering required" in str(line.item)
    assert any("engineering required" in n for n in r.notes)  # type: ignore[attr-defined]
