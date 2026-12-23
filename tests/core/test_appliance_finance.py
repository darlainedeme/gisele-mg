"""Tests of appliance finance."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest

from gisele.api.graph_inputs import key_inputs
from gisele.api.productive_wiring import apply_v2
from gisele.api.runner import Orchestrator, RunParams
from gisele.core.block4.appliance_finance import SWITCH, apply_finance
from gisele.core.block4.productive import run_productive
from gisele.core.block4.v2.tables import Catalogue, load_catalogue
from gisele.core.pins import Pin
from gisele.data import adapters
from tests.core.test_block4 import _inputs
from tests.fixtures.sources import SOURCES_OFF


@pytest.fixture(scope="module")
def cat() -> Catalogue:
    def text(name: str) -> str:
        return next(a for a in adapters.PRODUCTIVE_V2_TABLES if a.filename == name).package_text()

    return load_catalogue(
        text("productive_activities_v2.csv"),
        text("productive_catalogue_v2.csv"),
        text("productive_shapes_v2.csv"),
    )


def test_operator_owned_finances_cold_room_and_feed_mill_but_not_hammer_mill(
    cat: Catalogue,
) -> None:
    base = run_productive(_inputs(assumptions={SWITCH: "operator-owned"}))
    template = base.loads[0]
    loads = [
        template.model_copy(
            update={"id": act, "type_id": act, "status": "candidate_v2", "daily_kwh_year1": kwh}
        )
        for act, kwh in [("cold_room", 24.0), ("feed_mill", 12.0), ("hammer_mill", 6.0)]
    ]
    days = {ld.id: {y: np.full(24, ld.daily_kwh_year1 / 24) for y in base.hourly} for ld in loads}
    hourly = {y: sum((d[y] for d in days.values()), np.zeros(24)) for y in base.hourly}
    base = base.model_copy(update={"loads": loads, "hourly_loads": days, "hourly": hourly})
    on = apply_finance(base, cat, {SWITCH: "operator-owned"})
    assert on.parameters["appliance_finance_users"].value == 2
    for before, after in zip(base.loads, on.loads, strict=True):
        eligible = before.type_id != "hammer_mill"
        assert after.daily_kwh_year1 == before.daily_kwh_year1 * (1.35 if eligible else 1)
        for y, factor in [("1", 1.35), ("2", 1.175), ("5", 1.0875)]:
            assert on.hourly_loads[before.id][y] == pytest.approx(
                days[before.id][y] * (factor if eligible else 1)
            )
    assert apply_finance(base, cat, {}) is base
    assert apply_finance(base, cat, {SWITCH: "off"}) is base


def test_found_loads_keep_their_shapes_and_entrepreneurs_keep_their_day(cat: Catalogue) -> None:
    assumptions = {
        SWITCH: "paygo",
        "block4.household_entrepreneurs": True,
        "block4.productive_seasonality": False,
    }
    own = run_productive(
        _inputs(
            assumptions=assumptions,
            pins=(Pin(kind="cold_storage", kwh_day=24, source="synthetic field visit"),),
        )
    )
    state = SimpleNamespace(params=SimpleNamespace(assumptions=assumptions))
    base, _ = apply_v2(state, own, "found_only")
    on = apply_finance(base, cat, assumptions)
    financed = {ld.id for ld in base.loads if ld.type_id != "cold_storage"}
    # The found cold room names MFI and operator-owned; lever 2 is outside hourly_loads.
    for y, day in base.hourly.items():
        factor = 0.35 * (1 if y == "1" else 0.5 if y == "2" else 0.25)
        found = sum((base.hourly_loads[lid][y] for lid in financed), np.zeros(24))
        assert on.hourly[y] == pytest.approx(day + found * factor)
        assert np.array_equal(on.hourly_new_entrepreneurs[y], base.hourly_new_entrepreneurs[y])
        assert (
            on.by_year[int(y) - 1].new_entrepreneurs == base.by_year[int(y) - 1].new_entrepreneurs
        )
    for before, after in zip(base.loads, on.loads, strict=True):
        if before.id in financed:
            assert after.daily_kwh_year1 == pytest.approx(before.daily_kwh_year1 * 1.35)
        else:
            assert after == before
    before_features = base.layers["loads"]["features"]
    after_features = on.layers["loads"]["features"]
    assert [f["properties"]["id"] for f in after_features] == [
        f["properties"]["id"] for f in before_features
    ]
    for before, after in zip(before_features, after_features, strict=True):
        if before["properties"]["id"] in financed:
            assert after["properties"]["daily_kwh"] == before["properties"]["daily_kwh"] * 1.35
            assert after["geometry"] == before["geometry"]
        else:
            assert after == before


def test_tokens_are_case_insensitive_but_never_substrings(cat: Catalogue) -> None:
    base = run_productive(_inputs(assumptions={SWITCH: "paygo"}))
    mill = next(ld for ld in base.loads if ld.type_id == "milling")
    base = base.model_copy(update={"loads": [mill]})
    params = dict(cat.params)
    row = params[("hammer_mill", "payment_models")]
    for text, count in [("  pAyGo ; MFI ", 1), ("notpaygo; MFI", 0)]:
        params[("hammer_mill", "payment_models")] = replace(row, text=text)
        custom = replace(cat, params=params)
        assert (
            apply_finance(base, custom, {SWITCH: "paygo"})
            .parameters["appliance_finance_users"]
            .value
            == count
        )


def test_harvest_parts_take_the_same_finance_decay(cat: Catalogue) -> None:
    base = run_productive(_inputs(assumptions={SWITCH: "paygo"}))
    mill = next(ld for ld in base.loads if ld.type_id == "milling")
    days = base.hourly_loads[mill.id]
    part = {"id": "found:milling", "activity": "hammer_mill", "day": days, "factors": [1.0] * 12}
    other = {"id": "v2:cold_room", "activity": "cold_room", "day": days, "factors": [1.0] * 12}
    base = base.model_copy(update={"loads": [mill], "seasonal": [part, other]})
    on = apply_finance(base, cat, {SWITCH: "paygo"})
    assert on.seasonal[0]["day"]["2"] == pytest.approx(days["2"] * 1.175)
    assert on.seasonal[1] is other


def test_finance_choice_is_in_block4s_cache_inputs() -> None:
    from gisele.core import graph

    before = SimpleNamespace(params=RunParams())
    after = SimpleNamespace(params=RunParams(assumptions={SWITCH: "mfi"}))
    assert key_inputs(before, ("edits.block4",)) != key_inputs(after, ("edits.block4",))
    assert "block4" in graph.readers(SWITCH)
    assert "block3" not in graph.readers(SWITCH)


def test_finance_reads_catalogue_versions_even_when_v2_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from gisele.api import productive_wiring

    version = ["catalogue-a"]
    monkeypatch.setattr(productive_wiring, "v2_digest", lambda ctx, aoi: version[0])
    aoi = SimpleNamespace(hash="synthetic")
    # run_key reads the run's own specs, here none
    orch = SimpleNamespace(
        specs={}, specs_for=lambda params: {}, productive_v2_digest=lambda aoi: version[0]
    )
    # the sources named off: their catalogue digests read the data context, which this fake
    # orchestrator has none of
    plain = RunParams(productive_v2="off", assumptions=dict(SOURCES_OFF))
    financed = RunParams(productive_v2="off", assumptions={**SOURCES_OFF, SWITCH: "mfi"})

    def keys(params: RunParams) -> tuple[str, dict]:
        state = SimpleNamespace(params=params, aoi=aoi, data=SimpleNamespace(ctx=None))
        return Orchestrator.run_key(orch, aoi, params, "shared"), key_inputs(
            state, ("run.productive_v2",)
        )

    off_before, on_before = keys(plain), keys(financed)
    version[0] = "catalogue-b"
    assert keys(plain) == off_before
    assert keys(financed) != on_before
