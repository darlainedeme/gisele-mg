"""An uploaded energy input follows the same slots, decisions, shapes and yearly factors."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import numpy as np
import pytest

from gisele.api import households
from gisele.core import draws
from gisele.core.block3 import household_edits as edits
from gisele.core.block3 import model
from gisele.core.block3.demand import DemandInputs, run_demand
from gisele.core.canonical import canonical_json
from tests.core.test_block3 import OFFER, _archetypes, _village


@pytest.fixture(scope="module")
def inputs() -> DemandInputs:
    village = _village(10, public=0)
    return DemandInputs(
        site_id="s",
        aoi_hash="h",
        buildings=village,
        offer=OFFER,
        archetypes=_archetypes(),
        draws=4,
        pinned={str(k): True for k in village.column("id")},
    )


def test_empty_overrides_leave_all_outputs_and_sidecars_equal(inputs: DemandInputs) -> None:
    from gisele.api.runner import _draws, _profile_8760

    before = run_demand(inputs)
    after = run_demand(replace(inputs, assumptions={edits.KEY: {"value": {}}}))
    assert canonical_json(before) == canonical_json(after)
    assert _draws(before) == _draws(after)
    assert _profile_8760(before) == _profile_8760(after)
    assert households.write(before.households) == households.write(after.households)


@pytest.mark.parametrize("everyone", [0, 3])
def test_energy_edit_reaches_each_draw_profile_and_year(
    inputs: DemandInputs, everyone: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    base = run_demand(inputs)
    data = households.write(base.households)
    selected = households.read(data, "central", None, 1)[0][0]
    hid = selected["id"]
    monkeypatch.setattr(model, "CODE_VERSION", "block3/future-cache-version")
    changed = run_demand(
        replace(
            inputs,
            assumptions={
                edits.KEY: {"value": {hid: 37.25}},
                "block3.everyone_connects_from_year": everyone,
            },
        )
    )
    record = changed.households["central"]
    assert changed.code_version == "block3/50"
    for draw in range(inputs.draws):
        rows, _ = households.read(households.write(changed.households), "central", draw, 1)
        matched = [r for r in rows if r["id"] == hid]
        if matched:
            assert matched[0]["demand_kwh_month"] == pytest.approx(
                37.25 * record["metadata"]["adoption"][0]
            )
        for year in (1, 5, 20):
            rows, _ = households.read(households.write(changed.households), "central", draw, year)
            assert 12 * sum(r["demand_kwh_month"] for r in rows) == pytest.approx(
                changed.draws["central"]["residential_kwh"][draw, year - 1]
            )
    b = base.bundles["central"]
    c = changed.bundles["central"]
    assert [r.connection_probability for r in c.buildings] == [
        r.connection_probability for r in b.buildings
    ]
    assert [r.modal_level_w for r in c.buildings] == [r.modal_level_w for r in b.buildings]
    assert c.by_year[0].residential_kwh.p50 != b.by_year[0].residential_kwh.p50
    assert sum(c.daily_profile_kw["year1_p50"]) * 365 == pytest.approx(
        changed.draws["central"]["residential_kwh"][record["metadata"]["median_draw"], 0],
        abs=0.01,
    )


def test_energy_edit_holds_under_item_9s_connection_share(inputs: DemandInputs) -> None:
    """The share connects households the model left out: an edited one takes its
    input energy, from the everyone-connects decision, in every draw it is active."""
    unpinned = replace(inputs, pinned={})
    base = run_demand(unpinned)
    hid = households.read(households.write(base.households), "central", None, 1)[0][0]["id"]
    changed = run_demand(
        replace(
            unpinned,
            assumptions={
                edits.KEY: {"value": {hid: 37.25}},
                f"block3.{model.CONNECTION_SHARE_KEY}": 1.0,
            },
        )
    )
    assert changed.code_version == model.HOUSEHOLD_EDIT_OUTPUT_VERSION
    data = households.write(changed.households)
    adoption = changed.households["central"]["metadata"]["adoption"][0]
    seen = 0
    for draw in range(inputs.draws):
        rows, _ = households.read(data, "central", draw, 1)
        for row in (r for r in rows if r["id"] == hid):
            seen += 1
            assert row["connected"] == pytest.approx(adoption)
            assert row["demand_kwh_month"] == pytest.approx(37.25 * adoption)
    assert seen


def test_zero_override_is_real(inputs: DemandInputs) -> None:
    baseline = run_demand(inputs)
    ids = {
        r["id"]
        for draw in range(inputs.draws)
        for r in households.read(households.write(baseline.households), "central", draw, 1)[0]
    }
    changed = run_demand(replace(inputs, assumptions={edits.KEY: dict.fromkeys(ids, 0)}))
    assert np.count_nonzero(changed.draws["central"]["residential_kwh"]) == 0
    assert np.array_equal(
        changed.draws["central"]["connected"], baseline.draws["central"]["connected"]
    )


@pytest.mark.parametrize(
    "change",
    [
        "removed",
        "reclassified",
        "fewer",
        "survey",
        "served",
        "fixed_fewer",
        "survey_last",
        "no_jitter",
    ],
)
def test_later_building_and_survey_changes_skip_only_stale_edits(
    inputs: DemandInputs, change: str
) -> None:
    village = inputs.buildings.take(np.arange(len(inputs.buildings)))
    village.columns["households"][0] = 3
    bids = village.column("id").astype(str)
    rank = 1 if change in {"fixed_fewer", "survey_last", "no_jitter"} else 2
    keys = draws.sub_keys(draws.keys(bids[:2]), np.array([rank, 0]))
    stale, kept = [f"hh_{int(key):016x}" for key in keys]
    original = replace(inputs, buildings=village, assumptions={edits.KEY: {stale: 37.25, kept: 20}})
    # Both inputs match the original three-household building and its neighbour.
    assert not any("Skipped" in warning for warning in run_demand(original).warnings)
    surveyed = {}
    if change == "removed":
        village = village.take(np.arange(1, len(village)))
    elif change == "reclassified":
        village.columns["class"][0] = "commercial"
    elif change in {"fewer", "fixed_fewer", "no_jitter"}:
        village.columns["households"][0] = 1
        if change == "fixed_fewer":
            village.columns["households_fixed"] = np.ones(len(village), bool)
    elif change in {"survey", "survey_last"}:
        surveyed = {bids[0]: True}
    else:
        village.columns["served"][0] = True
    next_inputs = replace(original, buildings=village, surveyed=surveyed)
    if change == "no_jitter":
        next_inputs = replace(
            next_inputs, assumptions={**original.assumptions, "block3.households_jitter": 0}
        )
    result = run_demand(next_inputs)
    expected = run_demand(
        replace(next_inputs, assumptions={**next_inputs.assumptions, edits.KEY: {kept: 20}})
    )
    assert any("Skipped 1 household demand edits" in warning for warning in result.warnings)
    assert canonical_json(
        result.model_copy(update={"warnings": expected.warnings})
    ) == canonical_json(expected)
    assert original.assumptions == {edits.KEY: {stale: 37.25, kept: 20}}


def test_energy_validation_ceiling_is_explicit() -> None:
    hid = "hh_0000000000000000"
    assert edits.read({edits.KEY: {hid: edits.MAX_KWH_MONTH}})[hid] == edits.MAX_KWH_MONTH
    for value in (edits.MAX_KWH_MONTH + 1, 1e300):
        with pytest.raises(ValueError, match="must not exceed"):
            edits.read({edits.KEY: {hid: value}})


@pytest.mark.parametrize("value", [True, -1, float("nan"), float("inf"), "12", None])
def test_non_numeric_or_invalid_energy_refused(value: Any) -> None:
    with pytest.raises(ValueError, match="finite non-negative"):
        edits.read({edits.KEY: {"hh_0000000000000000": value}})
