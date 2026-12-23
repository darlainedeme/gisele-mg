"""The sourced development lines in block 8: SEforALL 2020's Table 17
shares for land rights and the environmental assessment on top of the project development line, and
warehousing at 2% of the transported hardware, tagged reference. Licences, the village relationship
and a customer system are not added: the first two are inside ESMAP 2022's management share, and
house wiring is already charged in block 3 or block 8."""

from __future__ import annotations

import json

import pytest

from gisele.core.block8.costing import (
    DEV_LINES,
    DEV_REST,
    CostResult,
    run_costs,
)
from tests.core.test_block8 import NO_AGEING, _inputs

ON = {"block8.development_lines": True}
OFF = {"block8.development_lines": False}


def cost(assumptions: dict[str, object]) -> CostResult:
    return run_costs(_inputs(asset_ageing=NO_AGEING, assumptions=assumptions))


def lines(r: CostResult) -> dict[str, float]:
    return {ln.line: float(ln.amount_usd.value) for ln in r.capex_lines}


def test_off_is_the_costing_before() -> None:
    a = cost(OFF)
    b = run_costs(_inputs(asset_ageing=NO_AGEING))
    assert json.dumps(a.model_dump(mode="json"), sort_keys=True) == json.dumps(
        b.model_dump(mode="json"), sort_keys=True
    )
    assert not {*DEV_LINES, "warehousing", "customer_system"} & set(lines(a))


def test_table_17_lines_sit_on_the_project_development_line() -> None:
    got = lines(cost(ON))
    dev = got["project_development"]
    for rid, (share, _item) in DEV_LINES.items():
        assert got[rid] == pytest.approx(dev * share / DEV_REST, abs=0.01)
    assert got["warehousing"] > 0


def test_only_land_the_assessment_and_warehousing_tagged_reference() -> None:
    r = cost(ON)
    added = set(lines(r)) - set(lines(cost(OFF)))
    assert added == {"dev_land", "dev_environmental", "warehousing"}
    assert set(DEV_LINES) == {"dev_land", "dev_environmental"}
    soft = [ln for ln in r.capex_lines if ln.line in added]
    assert all(ln.amount_usd.tag.value == "reference" for ln in soft)
    eia = next(ln for ln in soft if ln.line == "dev_environmental")
    assert "p.110" in eia.amount_usd.sources[0] and "sits below" in eia.amount_usd.sources[0]
    # the connections are as they were: no customer system a connection
    by = {ln.line: ln for ln in r.capex_lines if ln.group == "connections"}
    assert by == {ln.line: ln for ln in cost(OFF).capex_lines if ln.group == "connections"}


def test_the_lines_raise_the_capital_and_pay_vat() -> None:
    off, on = cost(OFF), cost(ON)
    total = lambda r: float(r.capex["total"].value)  # noqa: E731
    assert total(on) > total(off)
    assert lines(on)["vat"] > lines(off)["vat"]


def test_the_switches_are_reported_only_when_on() -> None:
    """Off, a run keeps its bytes: neither switch is among the parameters (15 Dec 2026)."""
    off = cost({**OFF, "block8.planner_tax_exempt": False})
    assert not {"development_lines", "planner_tax_exempt"} & set(off.parameters)
    on = cost(ON)
    assert on.parameters["development_lines"].value is True
