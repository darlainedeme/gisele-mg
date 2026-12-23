"""Section 4's line on lever 2: no preset share. The report names the default scenario where the
household-entrepreneur switch is on, and a share the user entered as theirs, with the note, wherever
the switch stands. A run stored before the decision says its bundle's preset as such."""

from __future__ import annotations

from typing import Any

from gisele.api.report import lever2_line
from gisele.core.block4.productive import LEVER2_NOTE, LEVER2_SCENARIO


def _b4(on: bool, value: float, tag: str) -> dict[str, Any]:
    return {
        "scenario": "central",
        "parameters": {
            "household_entrepreneurs": {"value": on, "tag": "user" if on else "default"},
            "central.lever2_share": {"value": value, "tag": tag},
        },
    }


def test_off_at_the_default_says_nothing() -> None:
    assert lever2_line(_b4(False, 0.0, "default")) is None
    assert lever2_line({}) is None


def test_on_at_the_default_names_the_scenario() -> None:
    assert lever2_line(_b4(True, 0.0, "default")) == (
        "Household entrepreneurs: No additional businesses: 0% of connected households start "
        "a small business by year 5."
    )
    assert LEVER2_SCENARIO.startswith("No additional businesses")


def test_a_share_the_user_entered_is_theirs_with_the_note() -> None:
    for on in (True, False):
        line = lever2_line(_b4(on, 0.05, "user"))
        assert line == (
            "Household entrepreneurs: 5% of connected households start a small business by "
            f"year 5, entered by the user (U). {LEVER2_NOTE}"
        )
    assert lever2_line(_b4(True, 0.12, "measured")) is not None


def test_a_run_stored_with_a_preset_says_it_was_the_preset() -> None:
    line = lever2_line(_b4(True, 0.15, "default"))
    assert line is not None
    assert line.startswith("Household entrepreneurs: 15% of connected households")
    assert "preset share this run was stored with" in line
    assert LEVER2_NOTE not in line
