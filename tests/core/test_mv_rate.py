"""One sourced MV rate for both of its uses: block 9's grid comparison and block 7's own MV
line take Uganda NES 2021's 33 kV printed total, USD2025 25,698.89 a route km, with the
regional figures as the band, 22,026.43 to 40,373.15. On the sourced lines:

- block 8 adds no design, development, spare-parts or contingency share on that installed
  printed total, as it already adds no installation or transport share;
- block 9's break-even band is the row's own low and high at terrain's central (1.00), terrain
  1.0 to 1.6 runs as its own one-factor sensitivity, and today's product of the two bands is
  kept only as a labelled combined adverse stress.

The named v5 mode is untouched: block 7's rows stay at v6's placeholders, terrain at 1.2 and
block 9's band the product of the two, as before.
"""

from __future__ import annotations

import dataclasses

import pytest

from gisele.core.block8.costing import run_costs
from gisele.core.costs import (
    DEFAULT_CATALOGUE_MODE,
    V5_CATALOGUE_MODE,
    apply_mode,
    parse_catalogue,
)
from gisele.data.adapters import COST_CATALOGUE, COST_CATALOGUE_06
from tests.core.test_block8 import QUANTITIES, RAW, _inputs, _line
from tests.core.test_block9 import _inputs as _business

# These tests are about the MV line's shares, not ageing, so block 8 runs with ageing off
NO_AGEING = {"ws05.asset_ageing_enabled": False}

BASE = parse_catalogue(COST_CATALOGUE.package_text())
REVISED_TEXT = COST_CATALOGUE_06.package_text()
FOUR = ("design_engineering", "project_development", "spare_parts", "contingency")
LABOUR = ("installation_labour", "transport_share")
LOW, CENTRAL, HIGH = 22026.43, 25698.89, 40373.15


def _costs(mode: str, km: float) -> object:
    cat = apply_mode(BASE, mode, REVISED_TEXT)
    q = dataclasses.replace(QUANTITIES, mv_line_row="minigrid_mv_line_33kv", mv_km=km)
    return run_costs(_inputs(quantities=q, catalogue=cat, assumptions=RAW, asset_ageing=NO_AGEING))


def test_the_versions() -> None:
    assert COST_CATALOGUE.version == "v9" and COST_CATALOGUE_06.version == "v4"


def test_a_sourced_mv_line_takes_none_of_the_four_shares() -> None:
    """06's Required 3: a printed total for a whole line already holds its design, development,
    spares and contingency, so adding route km adds none of them, nor the installation and transport
    shares (an installed price)."""
    without, with_line = _costs(DEFAULT_CATALOGUE_MODE, 0.0), _costs(DEFAULT_CATALOGUE_MODE, 2.0)
    assert _line(with_line, "minigrid_mv_line_33kv") == pytest.approx(2 * CENTRAL, abs=0.01)
    for rid in (*FOUR, *LABOUR):
        assert _line(with_line, rid) == pytest.approx(_line(without, rid), abs=0.01), rid


def test_the_named_v5_mode_keeps_the_four_shares_on_its_placeholder_line() -> None:
    """v5 named: block 7's own row is v6's placeholder, priced installed, so it still takes
    design, development, spares and contingency, and no labour or transport share."""
    without, with_line = _costs(V5_CATALOGUE_MODE, 0.0), _costs(V5_CATALOGUE_MODE, 2.0)
    line = _line(with_line, "minigrid_mv_line_33kv")
    assert line == pytest.approx(2 * 15000.0, abs=0.01)
    cat = apply_mode(BASE, V5_CATALOGUE_MODE, REVISED_TEXT)
    for rid in ("design_engineering", "project_development", "spare_parts"):
        share = cat[rid].central / 100.0
        assert _line(with_line, rid) - _line(without, rid) == pytest.approx(line * share, abs=0.02)
    assert _line(with_line, "contingency") > _line(without, "contingency")
    for rid in LABOUR:
        assert _line(with_line, rid) == pytest.approx(_line(without, rid), abs=0.01), rid


def _compare(separate: bool, terrain: float = 1.0) -> dict[str, object]:
    from gisele.core.block9 import grid as gm
    from gisele.core.block9.model import _setup

    base = _business(500.0)
    cat = {**base.catalogue, "grid_mv_line_33kv": CENTRAL, "grid_terrain_multiplier": terrain}  # type: ignore[attr-defined]
    grid = gm.GridInputs(**{**base.grid.__dict__, "terrain_separate": separate})  # type: ignore[attr-defined]
    inp = _business(
        500.0,
        catalogue=cat,
        grid=grid,
        # the mini-grid's capex band closed, so the break-even band is the line's alone
        capex_band=(300_000.0 * 500 / 150,) * 3,
        catalogue_bands={
            "grid_mv_line_33kv": (LOW, CENTRAL, HIGH),
            "grid_terrain_multiplier": (1.0, terrain, 1.6),
        },
    )
    return gm.compare(inp.grid, _setup(inp), inp)  # type: ignore[arg-type,attr-defined]


def test_the_band_is_the_rows_own_at_terrains_central() -> None:
    out = _compare(separate=True)
    d = out["breakeven_km"]
    lo, hi = out["breakeven_band_km"]  # type: ignore[misc]
    assert lo == pytest.approx(d * CENTRAL / HIGH, abs=2e-3)  # type: ignore[operator]
    assert hi == pytest.approx(d * CENTRAL / LOW, abs=2e-3)  # type: ignore[operator]
    assert "terrain's central" in str(out["breakeven_band_rule"])


def test_terrain_runs_alone_with_the_row_at_its_central() -> None:
    out = _compare(separate=True)
    d = out["breakeven_km"]
    t = out["terrain_sensitivity"]
    assert t["terrain"] == [1.0, 1.6]  # type: ignore[index]
    t_lo, t_hi = t["breakeven_km"]  # type: ignore[index]
    assert t_lo == pytest.approx(d, abs=1e-3)  # terrain's low is its central, 1.00
    assert t_hi == pytest.approx(d / 1.6, abs=2e-3)  # type: ignore[operator]


def test_the_two_bands_product_is_a_labelled_stress_not_a_band() -> None:
    out = _compare(separate=True)
    d = out["breakeven_km"]
    s = out["combined_adverse_stress"]
    assert s["per_km_usd"] == pytest.approx(HIGH * 1.6, abs=0.01)  # type: ignore[index]
    assert s["multiple_of_central"] == pytest.approx(HIGH * 1.6 / CENTRAL, abs=1e-4)  # type: ignore[index]
    assert s["breakeven_km"] == pytest.approx(d * CENTRAL / (HIGH * 1.6), abs=2e-3)  # type: ignore[index,operator]
    assert "not a band" in s["label"]  # type: ignore[index]
    # below the band's low end: the stress is outside the band
    assert s["breakeven_km"] < out["breakeven_band_km"][0]  # type: ignore[index,operator]


def test_the_legacy_band_is_the_product_and_carries_no_new_keys() -> None:
    """Off (the named v5 mode), the band multiplies the row's band by terrain's, as before,
    and the output has none of the three new entries."""
    out = _compare(separate=False)
    d = out["breakeven_km"]
    lo, hi = out["breakeven_band_km"]  # type: ignore[misc]
    assert lo == pytest.approx(d * CENTRAL / (HIGH * 1.6), abs=2e-3)  # type: ignore[operator]
    assert hi == pytest.approx(d * CENTRAL / (LOW * 1.0), abs=2e-3)  # type: ignore[operator]
    for key in ("breakeven_band_rule", "terrain_sensitivity", "combined_adverse_stress"):
        assert key not in out, key
    # the central break-even does not depend on the switch
    assert _compare(separate=True)["breakeven_km"] == d


def test_a_users_terrain_edit_still_moves_the_central() -> None:
    plain, steep = _compare(separate=True), _compare(separate=True, terrain=1.3)
    assert steep["breakeven_km"] == pytest.approx(plain["breakeven_km"] / 1.3, abs=2e-3)  # type: ignore[operator]
