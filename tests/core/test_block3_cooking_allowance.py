"""A participant keeps the level the baseline chose, its power limit becomes max(level, device kW),
and the cooking energy is billed at the energy charge only."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from gisele.core.block3 import cooking
from gisele.core.block3 import model as m
from gisele.core.canonical import canonical_json
from gisele.core.types import Tag
from tests.core.test_block3_cooking import ON, _dump, _run

ALLOW = {**ON, "block3.ecooking_power_allowance": True}
LEVELS = (25.0, 50.0, 100.0, 200.0, 500.0)


def _record(allowance: bool, device_kw: float = 1.0, levels: tuple[float, ...] = LEVELS) -> Any:
    case = cooking.Case("epc_stacking", 0.60853, Tag.PROXY, "H x 0.155")
    p = {"ecooking_device_kw": device_kw, "ecooking_eligible_share": 1.0}
    return cooking.record(
        case,
        p,
        0.25,
        Tag.DEFAULT,
        "preset",
        top_level_w=max(levels),
        allowance=allowance,
        levels_w=levels,
    )


@pytest.fixture(scope="module")
def cook() -> Any:
    return _run(ON)


@pytest.fixture(scope="module")
def allow() -> Any:
    return _run(ALLOW)


def test_the_switch_ships_off_under_the_cooking_switch() -> None:
    prm = m.PARAMS["ecooking_power_allowance"]
    assert prm.value is False
    assert "max(that level, the device's input power)" in prm.basis
    assert "energy charge only" in prm.basis and "(D)" in prm.basis
    assert cooking.ALLOWANCE_KEYS == ("ecooking_power_allowance",)
    assert not set(cooking.ALLOWANCE_KEYS) & set(cooking.PARAM_KEYS)


def test_off_keeps_the_earlier_bytes(cook: Any) -> None:
    assert canonical_json(cook) == canonical_json(
        _run({**ON, "block3.ecooking_power_allowance": False})
    )
    dumped = _dump(cook)
    assert "allowance" not in dumped["ecooking"]
    assert "ecooking_power_allowance" not in dumped["parameters"]
    assert dumped["ecooking"]["device"]["capability"].startswith("not assessed")
    # cooking off, the allowance on alone: the default's bytes
    assert canonical_json(_run()) == canonical_json(_run({"block3.ecooking_power_allowance": True}))


def test_the_allowance_moves_no_load_cohort_or_bill(cook: Any, allow: Any) -> None:
    a, b = _dump(cook), _dump(allow)
    assert a["bundles"] == b["bundles"]
    for name in cook.series:
        for k, v in cook.series[name].items():
            if isinstance(v, dict):
                for q, arr in v.items():
                    assert np.array_equal(arr, allow.series[name][k][q]), (name, k, q)
            else:
                assert np.array_equal(v, allow.series[name][k]), (name, k)
    assert {k: v for k, v in b["parameters"].items() if k != "ecooking_power_allowance"} == (
        a["parameters"]
    )
    assert b["parameters"]["ecooking_power_allowance"]["value"] is True


def test_the_capability_reads_assessed_by_allowance(allow: Any) -> None:
    rec = _dump(allow)["ecooking"]
    cap = rec["device"]["capability"]
    assert cap.startswith("assessed: by allowance")
    assert "max(that level, the device's 1000 W)" in cap
    assert "the feeder and the circuit are not assessed" in cap
    assert rec["network"] == cooking.NETWORK_ALLOWANCE
    al = rec["allowance"]
    assert al["status"] == "granted"
    assert "not a level households chose" in al["terms"]
    assert "energy charge only" in al["billing"] and "no fixed fee (D)" in al["billing"]
    assert al["feeder"].startswith("not assessed")
    # the default menu's five levels each take the device's 1,000 W, tagged as the device is
    assert [x["level_w"] for x in al["limits"]] == list(LEVELS)
    assert all(x["limit"]["value"] == 1000.0 for x in al["limits"])
    assert all(x["limit"]["tag"] == "proxy" for x in al["limits"])


def test_a_level_at_or_above_the_device_keeps_its_own_limit() -> None:
    rec = _record(True, levels=(100.0, 1000.0, 1500.0))
    limits = [(x["level_w"], x["limit"].value, x["limit"].tag) for x in rec["allowance"]["limits"]]
    assert limits == [
        (100.0, 1000.0, Tag.PROXY),
        (1000.0, 1000.0, Tag.DEFAULT),
        (1500.0, 1500.0, Tag.DEFAULT),
    ]


def test_a_device_without_a_positive_power_grants_nothing() -> None:
    for kw in (0.0, -1.0, float("nan")):
        rec = _record(True, device_kw=kw)
        assert rec["allowance"]["status"] == "not_granted"
        assert "limits" not in rec["allowance"]
        assert rec["device"]["capability"].startswith("not assessed")
        assert rec["network"] == cooking.NETWORK


def test_without_the_allowance_the_record_is_the_earlier() -> None:
    plain = cooking.record(
        cooking.Case("epc_stacking", 0.60853, Tag.PROXY, "H x 0.155"),
        {"ecooking_device_kw": 1.0, "ecooking_eligible_share": 1.0},
        0.25,
        Tag.DEFAULT,
        "preset",
        top_level_w=500.0,
    )
    assert _record(False) == plain and "allowance" not in plain
