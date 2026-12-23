"""With the switch on, the generator is fixed at each expansion step's whole-unit capacity on the
Pyomo instance (a `gisele:` change in the ported `mgpy/resolution.py`, not in upstream's
constraints), PV and the battery sized again, and the bridge's existing solve of the final year on
its 8,760 hours does the re-dispatch. The capacities are block 6's frontier of whole-unit
combinations: "lower" puts every step at the largest frontier capacity at or below its continuous
value, "upper" at the smallest at or above, and the cheaper of the two expansion solves is kept. The
MILP's unit is block 6's chosen unit (its smallest, for a combination), and the bridge's "else 5 kW"
fallback is the table's smallest unit, 7.2 kW. The agreement test stays: NPC within 10%, PV 15%,
battery 20%.

One solve of the small village, the rest without a solve.
"""

from __future__ import annotations

import inspect
from dataclasses import replace
from typing import Any

import pytest

from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6 import supply as s6
from gisele.core.block6.supply import PARAMS as P6
from gisele.core.params import resolve, values
from tests.core.test_mgpy import PORT, SMALL, _village

NEW = ("genset_units", "genset_unit_price", "genset_min_load")
SMALLEST = 7.2


def _block6(**edits: Any) -> dict[str, Any]:
    return values(resolve(P6, {f"block6.{k}": v for k, v in edits.items()}, "block6"))


def _milp_unit_w(pl: dict[str, Any]) -> float:
    return float(pl["params"]["Generator_Nominal_Capacity_milp"][1])


def test_the_milp_unit_falls_back_to_the_tables_smallest_unit_not_5_kw() -> None:
    """Switch off: the MILP's unit is the preview's generator above 0.5 kW, as today, and
    below it the table's smallest unit, 7.2 kW (9 kVA), where it was 5 kW."""
    assert min(u.kw for u in s6.GENSET_UNITS) == SMALLEST
    inp = _village()
    inp.assumptions = {**SMALL, "mgpy.milp": True}
    for preview_kw, want_kw in ((0.0, SMALLEST), (0.2, SMALLEST), (0.5, SMALLEST), (3.0, 3.0)):
        inp.preview = {**(inp.preview or {}), "genset_kw": preview_kw}
        pl, *_ = mb.payload(inp)
        assert _milp_unit_w(pl) == 1000.0 * want_kw, preview_kw


def test_with_the_switch_on_micro_gridspy_takes_block_6s_unit_and_frontier() -> None:
    """Switch on: the MILP sizes in block 6's chosen unit (the preview's `genset_unit_kw`, the
    smallest of its combination), 7.2 kW where block 6 chose none, whatever kW the preview
    bought. MicroGridsPy's LP is handed block 6's frontier of whole-unit capacities for its
    peak, by 06's prices or the per-kW line as block 6's `genset_unit_price` says; a
    brownfield generator and the MILP (which sizes in whole units itself) get none."""
    inp = _village()  # the preview bought 3 kW
    inp.assumptions = {**SMALL, "mgpy.milp": True}
    inp.block6 = _block6(genset_units=True)
    inp.preview = {**(inp.preview or {}), "genset_unit_kw": 12.0}
    pl, *_ = mb.payload(inp)
    assert _milp_unit_w(pl) == 12000.0
    assert "genset_frontier_kw" not in pl
    inp.preview = {k: v for k, v in (inp.preview or {}).items() if k != "genset_unit_kw"}
    pl, *_ = mb.payload(inp)
    assert _milp_unit_w(pl) == 1000.0 * SMALLEST
    inp.assumptions = dict(SMALL)  # the LP, MicroGridsPy's default
    pl, *_ = mb.payload(inp)
    peak = max(float(v.max()) for v in mb.served_by_year(inp).values())
    assert pl["genset_frontier_kw"] == sorted(c.kw for c in s6.genset_frontier(peak))
    assert pl["genset_frontier_kw"][0] == 0.0 and pl["genset_frontier_kw"][-1] >= peak
    flat = replace(inp, block6=_block6(genset_units=True, genset_unit_price="per_kw"))
    pl, *_ = mb.payload(flat)
    per_kw = s6.prices(inp.catalogue, flat.block6).genset_kw
    assert pl["genset_frontier_kw"] == sorted(c.kw for c in s6.genset_frontier(peak, per_kw))
    brown = replace(
        inp,
        config=s6.SupplyConfig(
            configuration="brownfield", existing_genset_kw=2.0, existing_genset_remaining_years=5
        ),
    )
    pl, *_ = mb.payload(brown)
    assert "genset_frontier_kw" not in pl


def test_off_micro_gridspys_payload_is_todays() -> None:
    """Off (the default before block6/26, named off on the village): the payload, the
    prices and the notes are those of block 6's parameters without the switch, so the solve
    is today's."""
    inp = _village()
    assert set(NEW) <= set(inp.block6)
    assert inp.block6["genset_units"] is False
    pl, _, used, notes = mb.payload(inp)
    assert "genset_frontier_kw" not in pl
    today = replace(inp, block6={k: v for k, v in inp.block6.items() if k not in NEW})
    pl0, _, used0, notes0 = mb.payload(today)
    assert pl == pl0 and used == used0 and notes == notes0
    assert int(mb.CODE_VERSION.split("/")[1]) >= 15  # the bridge changed (mgpy/14 before)


@pytest.fixture(scope="module")
def units_on() -> mb.MgpyResult:
    """The two-year village with block 6's switch on: MicroGridsPy's continuous expansion
    buys about 2.1 and 2.8 kW, under the smallest unit at each step."""
    inp = _village()
    inp.block6 = _block6(genset_units=True)
    result, _ = mb.run_mgpy(inp)
    return result


def test_micro_gridspy_sizes_its_generator_on_the_frontier_at_every_step(
    units_on: mb.MgpyResult,
) -> None:
    """Each step's generator is a frontier capacity: "lower" every step at the largest at or
    below the continuous expansion's, "upper" at the smallest at or above, each an expansion
    solve with PV and the battery re-optimised, the cheaper kept by MicroGridsPy's net present
    cost, both reported."""
    r = units_on
    assert r.status == "computed", r.message
    units = r.generator["units"]
    assert units["on"] is True
    front = units["frontier_kw"]
    assert front[0] == 0.0 and SMALLEST in front
    for row in r.sizes_by_step:
        assert row["genset_kw"] in front, row
    cont = units["continuous_kw_by_step"]
    assert set(cont) == {str(row["step"]) for row in r.sizes_by_step}
    assert all(0.0 < kw < SMALLEST for kw in cont.values())  # sub-unit at every step
    cands = {c["rule"]: c for c in units["candidates"]}
    assert set(cands) == {"lower", "upper"}
    for step, kw in cont.items():
        assert cands["lower"]["kw_by_step"][step] == max(k for k in front if k <= kw)
        assert cands["upper"]["kw_by_step"][step] == min(k for k in front if k >= kw)
    chosen = [c for c in units["candidates"] if c["chosen"]]
    assert len(chosen) == 1
    assert chosen[0]["npc_usd"] == min(c["npc_usd"] for c in units["candidates"])
    assert [row["genset_kw"] for row in r.sizes_by_step] == [
        chosen[0]["kw_by_step"][str(row["step"])] for row in r.sizes_by_step
    ]
    # the final year's 8,760 hours, the existing check, re-dispatch at the fixed sizes
    assert r.final_year["check"].startswith("the final year's 8,760 hours")
    assert r.generator["capacity_kw"] == r.sizes_by_step[-1]["genset_kw"]
    for year in r.yearly:
        assert (year["unserved_share"] or 0.0) <= 0.02 + 1e-6, year
    # the agreement test is kept as it was; wind's row only with wind
    assert mb.AGREEMENT == {"npc_usd": 0.10, "pv_kwp": 0.15, "battery_kwh": 0.20, "wind_kw": 0.15}
    rows = {row["quantity"]: row["threshold"] for row in r.agreement["rows"]}
    assert rows["Net present cost, USD"] == 0.10 and rows["PV, kWp"] == 0.15
    assert rows["Battery, kWh usable"] == 0.20


def test_the_change_is_on_the_instance_not_in_upstreams_constraints() -> None:
    from gisele.core.block6.mgpy import resolution

    source = inspect.getsource(resolution.fix_generator)
    assert "gisele:" in source and "Generator_Nominal_Capacity" in source
    assert "fix_generator" in (resolution.__doc__ or "")  # listed among the port's changes
    assert "fix_generator" not in (PORT / "constraints.py").read_text()
    assert "fix_generator" not in (PORT / "model_creation.py").read_text()


def test_the_preview_hands_micro_gridspy_block_6s_smallest_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`affordability.supply_preview` passes the smallest unit of block 6's combination as
    `genset_unit_kw` with the switch on; off, or with no unit chosen, the preview's keys are
    today's."""
    from gisele.api import affordability, runner

    sizes = {k: {"value": 1.0} for k in ("pv_kwp", "battery_kwh_usable", "genset_kw")}
    base = {"sizes": sizes, "npc": {"total": {"value": 1.0}}}
    on = {**base, "genset_units": {"on": {"value": True}, "smallest_unit_kw": {"value": 12.0}}}
    off = {**base, "genset_units": {"on": {"value": False}}}
    monkeypatch.setattr(runner, "output_json", lambda state, name: on)
    assert affordability.supply_preview(object())["genset_unit_kw"] == 12.0
    monkeypatch.setattr(runner, "output_json", lambda state, name: off)
    keys_off = set(affordability.supply_preview(object()))
    monkeypatch.setattr(runner, "output_json", lambda state, name: base)
    assert keys_off == set(affordability.supply_preview(object()))
    assert "genset_unit_kw" not in keys_off
