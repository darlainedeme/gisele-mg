"""While "Everyone connects from year N" is on, the report's demand and supply sections open with
the notice Demand and Supply show, and who would choose to connect at the offer beside it; off, they
say nothing of it."""

from __future__ import annotations

import copy
from typing import Any

from gisele.api import report as rp
from tests.api.test_report import body_of, outputs, run_data

NOTICE = (
    "This sizes the system for the whole community. It is unlikely that every household can pay "
    "from year 2."
)


def _central(on: bool) -> dict[str, Any]:
    c: dict[str, Any] = {
        "connected_households": {"value": 211.0, "unit": "households"},
        "connection_share": {"value": 1.0, "unit": "share"},
    }
    if on:
        c["everyone_connects"] = {
            "from_year": 2,
            "would_connect": {"value": 182.0, "unit": "households"},
            "would_connect_share": {"value": 0.5616, "unit": "share"},
            "notice": NOTICE,
        }
    return c


def _outs(on: bool) -> dict[str, dict[str, Any]]:
    outs = copy.deepcopy(outputs())
    outs["block3"] = {"bundles": {"central": _central(on)}}
    return outs


def test_the_line_names_the_notice_and_who_would_choose_to_connect() -> None:
    line = rp.everyone_line(_outs(True)["block3"])
    assert line == (
        f"{NOTICE} Left to choose at this offer, 182 households would connect (56%); the system "
        "is sized for every household from year 2."
    )
    assert rp.everyone_line(_outs(False)["block3"]) is None
    assert rp.everyone_line({}) is None


def test_connection_share_is_reported_as_an_assumption_beside_the_model() -> None:
    for everyone in (False, True):
        b3 = _outs(everyone)["block3"]
        b3["bundles"]["central"]["connection_override"] = {
            "share": {"value": 0.8},
            "would_connect_share": {"value": 0.5616},
            "notice": "User sizing assumption, not a forecast of who can pay.",
        }
        line = rp.everyone_line(b3)
        assert line and "chosen share is 80%" in line and "56%" in line
        assert line.count("Left to choose at this offer") == 1
        assert ("until year 2" in line) == everyone


def test_demand_and_supply_open_with_it_only_while_it_is_on() -> None:
    _, on = rp.build(run_data(_outs(True)))
    _, off = rp.build(run_data(_outs(False)))
    body = body_of(on)
    demand = body.split("<section id='community'")[1].split("<section id='productive'")[0]
    supply = body.split("<section id='supply'")[1].split("<section id='network'")[0]
    for section in (demand, supply):
        assert "This sizes the system for the whole community" in section
        assert "Left to choose at this offer, 182 households would connect" in section
    assert "This sizes the system for the whole community" not in body_of(off)
