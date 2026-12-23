"""Refuse out-of-range connection shares while importing, before starting a run."""

from typing import Any

import pytest

from gisele.api.assumptions import _row, apply_full, full_csv, import_set
from gisele.api.runner import RunParams

KEY = "block3.connection_share_override"


def row(value: Any) -> dict[str, Any]:
    return _row(
        "block3",
        "connection_share_override",
        value,
        -1,
        "share",
        "user",
        "user",
        "Sizing assumption",
        True,
    )


@pytest.mark.parametrize("value", [-0.1, 1.5, 60, True, "NaN", "nonsense"])
def test_invalid_share_has_a_line_error_in_both_csv_formats(value: Any) -> None:
    base = RunParams()
    new, _, errors = apply_full(full_csv([row(value)]), base, [row(-1)])
    assert len(errors) == 1 and "line 2" in errors[0] and "share from 0 to 1" in errors[0]
    assert KEY not in new.assumptions
    old = import_set(f"key,value\n{KEY},{str(value).lower()}\n")
    assert len(old["errors"]) == 1 and "line 2" in old["errors"][0]
    assert KEY not in old["assumptions"]


@pytest.mark.parametrize("value", [-1, 0, 0.6, 1])
def test_valid_share_round_trips_without_percentage_scaling(value: float) -> None:
    new, _, errors = apply_full(full_csv([row(value)]), RunParams(), [row(-1)])
    assert not errors and new.assumptions[KEY] == value
    old = import_set(f"key,value\n{KEY},{value}\n")
    assert not old["errors"] and old["assumptions"][KEY] == value


@pytest.mark.parametrize("bad", [60, 1.5, -0.2, "60%", True, None])
def test_a_run_with_a_share_out_of_range_is_refused_before_it_starts(bad: object) -> None:
    """The Assumptions table's own row and a direct POST /api/runs
    reach RunParams without the CSV's check, so RunParams refuses the share (a 422) rather
    than the run failing inside block 3."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        RunParams(assumptions={"block3.connection_share_override": bad})


@pytest.mark.parametrize("good", [-1, 0, 0.6, 1, {"value": 0.6}])
def test_a_share_in_range_or_off_starts(good: object) -> None:
    assert RunParams(assumptions={"block3.connection_share_override": good}).assumptions
