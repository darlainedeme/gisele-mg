"""The report compares stored named cases, not invented system results or quantiles."""

from copy import deepcopy

import pytest

from gisele.api import report_scenarios as scenarios


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"bundles": ["low", "central", "high"]}, "central"),
        ({"bundles": ["high", "low"]}, "high"),
        ({"bundles": ["low"]}, "low"),
        ('{"bundles": ["high"]}', "high"),
        ({}, None),
        ({"bundles": []}, None),
        ("invalid", None),
    ],
)
def test_selected_case_follows_the_saved_run(params, expected) -> None:
    assert scenarios.selected(params) == expected


def test_values_and_provenance_are_preserved_and_inputs_do_not_change() -> None:
    value = {"value": 0, "unit": "households", "tag": "proxy", "sources": ["census"]}
    block = {"bundles": {"low": {"connected_households": value}}}
    before = deepcopy(block)
    rows = scenarios.demand(block)
    assert [r["name"] for r in rows] == ["low", "central", "high"]
    assert rows[0]["values"]["connected_households"] == value
    assert rows[1]["values"]["connected_households"] is None
    assert rows[2]["values"]["connection_share"] is None
    assert block == before


@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), True, "12"])
def test_missing_or_invalid_values_are_never_coerced_to_zero(value) -> None:
    block = {"bundles": {"central": {"connected_households": {"value": value}}}}
    assert scenarios.demand(block)[1]["values"]["connected_households"] is None
