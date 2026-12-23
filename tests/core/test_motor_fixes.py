"""Behind block7.motor_start_fixes, off by default."""

from __future__ import annotations

import json
import math
from dataclasses import replace
from typing import Any

import pytest

from gisele.api.fieldplan import _motor_checks
from gisele.core.block7 import checks, starters
from gisele.core.block7.catalogue import ABC
from gisele.core.block7.network import PARAMS, run_network
from gisele.core.block8.costing import run_costs
from gisele.core.params import values
from gisele.data import motor_equipment
from tests.core.test_block7_checks import MILL, _line
from tests.core.test_block8 import _inputs as cost_inputs
from tests.core.test_design_load import LV, _mill_village
from tests.fixtures import network as vf

P = values(PARAMS)
ON = {**P, "motor_start_fixes": True}
UNITS = motor_equipment.load()
COSTS = {"drop_cable": 1.8}
# These tests are about the motors' equipment in the costs, not ageing, so block 8 runs with ageing
# off
NO_AGEING = {"ws05.asset_ageing_enabled": False}
THRESHER = {**MILL, "id": "t", "type": "Thresher", "type_id": "thresher_sheller",
            "motor_kw": 1.8, "three_phase": False, "mill": False}  # fmt: skip


def _record(length_m: float, *machines: dict[str, Any], surge: float | None = 60.0) -> Any:
    rec = checks.motor_starting(
        list(machines), _line(length_m), {0: ABC}, {1: 0.96}, {}, ON, 10.0, 0, 4.0, UNITS, COSTS
    )
    return starters.with_fixes(rec, surge, ON, "by hand")


# ------------------------------------------------------------------ which machines have a motor


def test_the_switch_is_declared_off_by_default() -> None:
    p = PARAMS["motor_start_fixes"]
    assert p.value is True


def test_every_version_2_activity_has_a_motor_or_is_listed_with_none() -> None:
    import csv
    from pathlib import Path

    from gisele.core.block4.v2.engine import V0_TO_V2

    tables = Path(motor_equipment.__file__).parent / "tables"
    with (tables / "productive_activities_v2.csv").open(encoding="utf-8") as f:
        ids = {r["activity_id"] for r in csv.DictReader(f)}
    with_one, without = set(starters.V2_MOTORS), set(starters.V2_NO_MOTOR)
    assert with_one | without == ids and not with_one & without
    # the first table's types keep their own motor
    for old in V0_TO_V2:
        assert starters.motor_kw(old, old, 4.0) == checks.motor_kw(old, old, 4.0)


def test_the_machines_the_check_never_saw() -> None:
    for act, kw in (
        ("cassava_grater", 5.0),
        ("oil_expeller", 6.0),
        ("rice_huller", 2.2),
        ("cold_room", 3.0),
        ("ice_maker", 4.5),
        ("water_kiosk", 1.5),
    ):
        assert checks.motor_kw(act, act.replace("_", " "), kw) is None
        assert starters.motor_kw(act, act.replace("_", " "), kw) == kw
    assert starters.motor_kw("shop", "Shop (fridge, lighting)", 0.15) is None


# ------------------------------------------------------------------------------ the list prices


def test_the_meters_step_is_the_catalogues() -> None:
    import csv
    from pathlib import Path

    table = Path(motor_equipment.__file__).parent / "tables" / "cost_catalogue_v9.csv"
    with table.open(encoding="utf-8") as f:
        usd = {r["id"]: r["central"] for r in csv.DictReader(f)}
    step = float(usd["meter_3ph"]) - float(usd["meter_1ph"])
    assert step == pytest.approx(starters.METER_STEP_USD)


def test_the_listed_units() -> None:
    by = {(e.kind, e.kw): e for e in UNITS}
    gbp, zar = 1.0855 / 0.83418, 1.0855 / 18.9099
    # the cheaper of the two is central, the dearer the sensitivity
    assert by["soft_starter_3ph", 7.5].usd == pytest.approx(242.61 * gbp, abs=0.01)
    assert by["soft_starter_3ph", 7.5].usd_high == pytest.approx(314.52 * gbp, abs=0.01)
    assert by["soft_starter_3ph", 11.0].usd == pytest.approx(293.78 * gbp, abs=0.01)
    assert by["drive_1ph_in", 2.2].usd == pytest.approx(7113.50 * zar, abs=0.01)
    assert by["drive_1ph_in", 2.2].usd_high == pytest.approx(342.38 * gbp, abs=0.01)
    assert by["motor_3ph", 1.5].usd == pytest.approx(222.06 * gbp, abs=0.01)
    for e in UNITS:
        assert e.tag.startswith("reference") and "RS Components" in e.note and "2026" in e.note
    found = [e for e in UNITS if "search price" in e.tag]
    assert len(found) == 5
    assert all("not confirmed on the page" in e.tag and "https://" in e.note for e in found)


def test_between_sizes_the_next_listed_one_up() -> None:
    assert starters.next_up(UNITS, "soft_starter_3ph", 5.0).kw == 7.5  # type: ignore[union-attr]
    assert starters.next_up(UNITS, "motor_3ph", 1.8).kw == 2.2  # type: ignore[union-attr]
    assert starters.next_up(UNITS, "motor_3ph", 3.0) is None


# --------------------------------------------------------------------------------- the options


def test_a_starts_dip_is_the_checks_own() -> None:
    rec = checks.motor_starting(
        [MILL, THRESHER], _line(400.0), {0: ABC}, {1: 0.96}, {}, ON, 10.0, 0, 4.0, UNITS, COSTS
    )
    mill, thresher = rec["rows"]
    soft = {m["method"]: m for m in mill["methods"]}["soft starter"]
    opt = {o["option"]: o for o in mill["options"]}
    assert (opt["soft_starter"]["dip"], opt["soft_starter"]["start_kva"]) == (
        soft["dip"],
        soft["start_kva"],
    )
    # (b) is the single-phase machine's own soft start
    soft = {m["method"]: m for m in thresher["methods"]}["soft starter"]
    assert {o["option"]: o for o in thresher["options"]}["b"]["dip"] == soft["dip"]


def test_the_three_ways_of_a_single_phase_machine_by_hand() -> None:
    (row,) = _record(900.0, THRESHER)["rows"]
    o = {x["option"]: x for x in row["options"]}
    assert set(o) == {"a", "b", "c"}
    # the motor bought is the 2.2 kW unit, and its own start is checked
    assert o["a"]["motor_kw"] == o["c"]["motor_kw"] == 2.2 and o["b"]["motor_kw"] == 1.8
    r, x = row["r_ohm"], row["x_ohm"]
    sin = lambda pf: math.sin(math.acos(pf))  # noqa: E731
    kva = lambda mult, kw: mult * kw / (0.85 * P["power_factor_productive"])  # noqa: E731
    for name, k, mult, kw, pf in (("a", 6, 1.2, 2.2, 0.95), ("b", 6, 3.0, 1.8, 0.35),
                                  ("c", 1, 6.0, 2.2, 0.35)):  # fmt: skip
        hand = k * kva(mult, kw) * 1000 * (r * pf + x * sin(pf)) / 400.0**2
        assert o[name]["dip"] == pytest.approx(hand, abs=2e-5)
    # what each costs: the motor and the drive; the starter; the motor, the meter's difference
    # and two more wires on the drop
    motor = next(e.usd for e in UNITS if (e.kind, e.kw) == ("motor_3ph", 2.2))
    drive = next(e.usd for e in UNITS if (e.kind, e.kw) == ("drive_1ph_in", 2.2))
    assert o["a"]["usd"] == pytest.approx(motor + drive, abs=0.01)
    assert o["b"]["usd"] == pytest.approx(3629.51 * 1.0855 / 18.9099, abs=0.01)
    drop = next(p_ for p_ in o["c"]["parts"] if p_["line"] == "motor_connection")["usd"]
    assert o["c"]["usd"] == pytest.approx(motor + drop, abs=0.02) and drop >= 170.0


def test_the_engine_takes_the_cheapest_that_passes() -> None:
    # near: the soft starter passes and is the cheapest; far: only the three-phase connection
    near = _record(330.0, THRESHER)
    far = _record(900.0, THRESHER)
    for rec, want in ((near, "b"), (far, "c")):
        (row,) = rec["rows"]
        ok = [o for o in row["options"] if o["network"] == "passes"]
        assert row["verdict"] == "flagged, fixed"
        assert row["fix"]["option"] == want == min(ok, key=lambda o: o["usd"])["option"]
        assert f"({want})" in row["text"] and "in the costs" in row["text"]
    items = {x["line"]: x for x in far["costed"]["items"]}
    assert set(items) == {"motor_three_phase", "motor_connection"}
    assert far["costed"]["usd"] == pytest.approx(far["rows"][0]["fix"]["cost_usd"], abs=0.01)
    assert "cheapest option" in far["costed"]["rule"]


def test_a_start_that_barely_passes_is_marked() -> None:
    rows = [_record(float(m), THRESHER)["rows"][0] for m in range(300, 2400, 50)]
    for row in rows:
        fix = row.get("fix") or {}
        if fix.get("option"):
            assert bool(fix.get("tight")) == (fix["dip"] > 0.08)
            assert ("less than 2 points" in row["text"]) == bool(fix.get("tight"))
    assert any((r.get("fix") or {}).get("tight") for r in rows)


def test_a_starters_current_and_the_listed_sizes_limit_the_choice() -> None:
    huller = {**THRESHER, "id": "h", "type": "Rice huller", "type_id": "rice_huller",
              "motor_kw": 2.2}  # fmt: skip
    (row,) = _record(330.0, huller)["rows"]
    o = {x["option"]: x for x in row["options"]}
    assert o["b"]["usd"] is None  # 14 A, above the 12 A it carries
    cold = {**THRESHER, "id": "c", "type": "Cold room", "type_id": "cold_room", "motor_kw": 3.0}
    (row,) = _record(900.0, cold)["rows"]
    assert all(x["usd"] is None for x in row["options"])  # no 3 kW motor is listed
    assert row["verdict"] == "flagged, no fix on the network"
    assert "no listed price" in row["text"] or "nothing starts it" in row["text"]


def test_behind_a_single_phase_transformer_there_is_no_three_phase_connection() -> None:
    rec = checks.motor_starting(
        [THRESHER], _line(900.0), {0: ABC}, {1: 0.96}, {0: {"kva": 10, "single_phase": True}},
        ON, 10.0, 99, 4.0, UNITS, COSTS,
    )  # fmt: skip
    out = starters.with_fixes(rec, 60.0, ON, "by hand")
    (row,) = out["rows"]
    assert row["status"] == "checked" and "c" not in {o["option"] for o in row["options"]}


def test_off_the_record_is_as_before() -> None:
    p_off = {**P, "motor_start_fixes": False}
    rec = checks.motor_starting([MILL, THRESHER], _line(400.0), {0: ABC}, {1: 0.96}, {}, p_off,
                                10.0, 0, 4.0, UNITS, COSTS)  # fmt: skip
    assert not any("options" in r for r in rec["rows"])
    off = checks.with_surge(rec, 60.0, p_off, "by hand")
    assert "costed" not in off and not any("machine_fix" in r for r in off["rows"])


# --------------------------------------------------------------------- the bill and the costs


def test_bought_in_the_year_before_its_machine_runs() -> None:
    late = {**THRESHER, "from_year": 4, "units": 1.5}
    rec = _record(900.0, late)
    assert {x["year"] for x in rec["costed"]["items"]} == {3}
    assert {x["units"] for x in rec["costed"]["items"]} == {1.5}
    base = cost_inputs(asset_ageing=NO_AGEING)
    q = replace(base.quantities, motor_equipment=tuple(rec["costed"]["items"]))
    off, on = run_costs(base), run_costs(replace(base, quantities=q))
    lines = {x.line: x for x in on.capex_lines}
    assert not any(x.line.startswith("motor_") for x in off.capex_lines)
    motor = lines["motor_three_phase"]
    assert motor.phasing == {3: 1.0} and motor.quantity == 1.5
    each = rec["costed"]["items"][0]["usd_each"]
    assert motor.amount_usd.value == pytest.approx(each * 1.5, abs=0.01)
    assert motor.bought == "imported" and motor.unit_cost.tag == "reference"
    # equipment only, so installation, freight, duty and VAT come on top, in that year alone
    a, b = off.capex["by_year"], on.capex["by_year"]
    equipment = sum(x["units"] * x["usd_each"] for x in rec["costed"]["items"])
    assert 1.3 * equipment < b[3] - a[3] < 2.2 * equipment
    assert b[0] == a[0]
    # the reference tag shows where the price is from; the line is in the sum all the same
    assert sum(b) - sum(a) == pytest.approx(b[3] - a[3], abs=0.02)


def test_two_years_of_one_line_are_bought_apart() -> None:
    rec = _record(900.0, THRESHER, {**THRESHER, "id": "u", "from_year": 3})
    base = cost_inputs(asset_ageing=NO_AGEING)
    q = replace(base.quantities, motor_equipment=tuple(rec["costed"]["items"]))
    lines = {x.line: x for x in run_costs(replace(base, quantities=q)).capex_lines}
    assert lines["motor_three_phase"].phasing == pytest.approx({0: 0.5, 2: 0.5})


# ------------------------------------------------------------------------------- the field plan


def test_the_field_plan_names_every_flagged_machine() -> None:
    cold = {**THRESHER, "id": "c", "type": "Cold room", "type_id": "cold_room", "motor_kw": 3.0}
    rec = _record(900.0, THRESHER, cold)
    off = {"electrical": {"motor_starting": {"rows": [{"type": "x", "status": "checked"}]}}}
    assert _motor_checks(off) == [] and _motor_checks({}) == []
    items = _motor_checks({"electrical": {"motor_starting": rec}})
    assert len(items) == 2 and len({i["id"] for i in items}) == 2
    assert "three-phase connection" in items[0]["item"]
    assert "(a)" in items[0]["why"] and "(b)" in items[0]["why"] and "(c)" in items[0]["why"]
    assert "all three phases" in items[0]["field_check"]
    assert "cannot be served" in items[1]["item"]
    assert all("cheapest option" in i["sets"] for i in items)


# ---------------------------------------------------------------------------------- the design


def test_a_machine_on_its_transformers_own_pole_is_checked() -> None:
    r, cu = _mill_village(0.0)
    params = {"block7.mv_option": "mv_lv", "block7.lv_max_reach_m": 300.0,
              "block7.transformer_colocation_m": 0.0,
              "block7.single_phase_transformers": False}  # fmt: skip
    inp = vf.village_inputs(r, cu, {**params, "block7.motor_start_fixes": True})
    out = run_network(replace(inp, motor_equipment=UNITS))
    rows = out.electrical["motor_starting"]["rows"]
    assert rows and all(x["status"] == "checked" and x["options"] for x in rows)


def test_the_network_design_itself_does_not_move() -> None:
    r, cu = _mill_village(0.0)
    a, b = (
        json.loads(
            run_network(vf.village_inputs(r, cu, {**LV, **x})).model_dump_json(
                exclude={"serial", "timings", "layers"}
            )
        )
        for x in ({}, {"block7.motor_start_fixes": True})
    )
    for z in (a, b):
        z["parameters"].pop("motor_start_fixes")
        for row in z["electrical"]["motor_starting"]["rows"]:
            row.pop("options", None)
    assert a == b
