"""Block 9's grant per connection, its gap per connection and its subsidy per connection divide by
the connections without them; the grant's total and every cash flow do not move."""

from __future__ import annotations

import dataclasses

import numpy as np
import pytest

from gisele.core.block9 import cashflow as cf
from gisele.core.block9.model import CODE_VERSION, SERVED_OUTPUT_VERSION, run_business
from tests.core.test_block9 import TARIFF, H, _case, _demand, _inputs

POINTS = 12.0


def _with_points(d: cf.Demand) -> cf.Demand:
    return dataclasses.replace(d, uncounted=np.full(d.years, POINTS))


def test_counted_leaves_the_points_out_and_never_falls_below_the_households() -> None:
    d = _with_points(_demand())
    assert np.allclose(d.counted(), np.maximum(d.connections - POINTS, d.households))
    assert np.array_equal(_demand().counted(), _demand().connections)  # no points
    big = dataclasses.replace(d, uncounted=d.connections * 10)
    assert np.array_equal(big.counted(), big.households)
    assert np.array_equal(d.scaled(0.5).uncounted, d.uncounted)


@pytest.mark.parametrize("scale", [0.8, 1.2])
def test_the_grant_total_holds_and_its_denominator_leaves_the_points_out(scale: float) -> None:
    case, tariff = _case(), TARIFF.scaled(scale)
    d, dp = _demand(), _with_points(_demand())
    g, gp = cf.gap_split(tariff, d, case), cf.gap_split(tariff, dp, case)
    assert gp.grant_pv_usd == g.grant_pv_usd  # the cash flows keep every meter
    assert gp.status == g.status
    assert gp.connections_year5 == float(d.connections[4]) - POINTS
    if g.grant_pv_usd is not None:
        assert gp.grant_per_connection_usd == pytest.approx(
            g.grant_pv_usd / (d.connections[4] - POINTS)
        )
    a, _ = cf.evaluate(tariff, d, case)
    ap, _ = cf.evaluate(tariff, dp, case)
    for k in a.real:
        assert np.array_equal(a.real[k], ap.real[k]), k


def test_block9_prints_33_only_with_points_and_names_them_beside_the_connections() -> None:
    plain = run_business(_inputs())
    assert plain.code_version != CODE_VERSION
    assert "irrigation_points_year5" not in plain.gap
    inp = _inputs()
    pts = run_business(dataclasses.replace(inp, demand=_with_points(inp.demand)))
    assert pts.code_version == CODE_VERSION == "block9/37" and SERVED_OUTPUT_VERSION == "block9/32"
    assert pts.gap["irrigation_points_year5"] == POINTS
    assert pts.gap["connections_year5"] == pytest.approx(
        plain.gap["connections_year5"] - POINTS, abs=0.05
    )
    assert len(inp.demand.households) == H
