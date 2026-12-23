"""The defect: a case works out its machine's energy over the days it runs (a hammer mill 300, a
sheller 50) and its day is that energy over those days; the load then repeated that working day on
all 365, so a mill's year was 22% too high and a sheller's seven times."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from gisele.api import productive_v2, productive_wiring, runner
from gisele.core.block4.productive import PARAMS
from gisele.core.types import Tag, Value

ON = {"machine_working_days": Value(value=True, tag=Tag.DEFAULT)}


def _case(act: str, year: float, days: float, inputs: bool = True) -> dict[str, Any]:
    return {
        "activity_id": act,
        "kwh_year": year,
        "daily_kwh": year / days,
        "peak_kw": 7.5,
        "count_supported": 1,
        "inputs": [{"name": "days_year", "value": {"value": days}}] if inputs else [],
    }


def _preview() -> dict[str, Any]:
    # a brooder (a service): its case already spreads its 180 days over the year
    brooder = {**_case("poultry_brooder", 73.0, 365.0), "peak_kw": 0.2}
    brooder["inputs"] = [{"name": "days_year", "value": {"value": 180.0}}]
    cases = [
        _case("hammer_mill", 2250.0, 300.0),
        _case("thresher_sheller", 27.5, 50.0, inputs=False),
        brooder,
        _case("cold_room", 12410.0, 365.0),
    ]
    return {
        "loads": [
            {
                "activity_id": c["activity_id"],
                "daily_kwh": c["daily_kwh"],
                "kw": list(np.full(24, c["daily_kwh"] / 24.0)),
            }
            for c in cases
        ],
        "business_cases": cases,
        "candidates": [
            {
                "activity_id": c["activity_id"],
                "name": c["activity_id"],
                "gates_passed": True,
                "score": 0.9,
                "placement": {"building_id": "b1", "lon": 0.0, "lat": 0.0},
            }
            for c in cases
        ],
    }


def _days(monkeypatch: pytest.MonkeyPatch, params: dict[str, Any]) -> tuple[dict, dict]:
    monkeypatch.setattr(productive_v2, "compute", lambda *a, **k: _preview())
    cat = SimpleNamespace(text=lambda act, key: "no", params={})
    monkeypatch.setattr(productive_v2, "tables", lambda ctx: (cat, None, None))
    monkeypatch.setattr(productive_wiring, "_province", lambda state: None)
    monkeypatch.setattr(runner, "household_size_of", lambda state: 4.0)
    state = SimpleNamespace(
        data=SimpleNamespace(ctx=None),
        aoi=None,
        card=SimpleNamespace(site_id="s"),
        params=SimpleNamespace(assumptions={}, pins=(), seed=1),
        results={"block2": SimpleNamespace(files={"buildings.parquet": b""})},
    )
    result = SimpleNamespace(parameters=params, model_dump_json=lambda: "{}")
    loads, info, out = productive_wiring.v2_candidates(state, result)
    year = {a: float(v.sum()) * 365.0 for a, v in info["by_activity"].items()}
    assert float(info["day_kw"].sum()) * 365.0 == pytest.approx(sum(year.values()))
    return year, {ld.type_id: ld for ld in loads} | {"cases": out["business_cases"]}


def test_the_switch_is_declared_on_by_default_since_the_release() -> None:
    # on by default (tests/fixtures/release_defaults.py holds it off)
    p = PARAMS["machine_working_days"]
    assert p.value is True


def test_each_machines_year_is_its_cases_year(monkeypatch: pytest.MonkeyPatch) -> None:
    year, loads = _days(monkeypatch, ON)
    for case in loads["cases"]:
        assert year[case["activity_id"]] == pytest.approx(case["kwh_year"])
    # the rating and the working day stay the machine's own
    assert loads["hammer_mill"].rated_kw == 7.5
    assert loads["hammer_mill"].daily_kwh_year1 == pytest.approx(2250.0 / 300.0)


def test_off_the_working_day_is_repeated_all_year(monkeypatch: pytest.MonkeyPatch) -> None:
    year, _ = _days(monkeypatch, {})
    assert year["hammer_mill"] == pytest.approx(2250.0 * 365.0 / 300.0)
    assert year["cold_room"] == pytest.approx(12410.0)
