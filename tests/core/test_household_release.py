"""The household library's 100 m release, the equal-service adapter and C isolation (sections 2 and
4, release and equal-service cases; sections 2.4 and 5). Known answers on synthetic fixtures (C,
test only)."""

from __future__ import annotations

import json

import pytest

from gisele.core.block3 import library as lib
from gisele.core.block3 import library_release as rel

GRID = rel.Grid(x0=0.0, y0=0.0, dx=1.0, dy=1.0, crs="synthetic metric", version="test-1")


def _units() -> list[rel.Unit]:
    # three internal units: two in cell (0, 0), one in (1, 0); ids are internal only
    return [
        rel.Unit(id="h1", x=0.2, y=0.3, households=1.0, load_kwh=2.0),
        rel.Unit(id="h2", x=0.7, y=0.9, households=0.5, load_kwh=1.0),
        rel.Unit(id="h3", x=1.5, y=0.5, households=2.0, load_kwh=3.0),
    ]


# ------------------------------------------------------------------ projection


def test_units_are_summed_into_their_one_cell() -> None:
    """Each unit goes to one cell by its anchor; mass and load are summed, never rounded."""
    r = rel.project(_units(), GRID, run="run-1")
    assert {c.cell: (c.households, c.load_kwh) for c in r.cells} == {
        (0, 0): (1.5, 3.0),
        (1, 0): (2.0, 3.0),
    }
    assert r.total_households == 3.5 and r.complete is True


def test_a_unit_on_a_boundary_goes_to_one_cell_whatever_the_order() -> None:
    """A unit exactly on x = 1 goes to the cell east of the line, once; the same total under
    any order of the units."""
    edge = rel.Unit(id="e", x=1.0, y=0.0, households=1.0, load_kwh=1.0)
    a = rel.project([*_units(), edge], GRID, run="r")
    b = rel.project([edge, *reversed(_units())], GRID, run="r")
    assert a.cells == b.cells
    assert {c.cell: c.households for c in a.cells}[(1, 0)] == 3.0
    assert a.total_households == 4.5


def test_the_shared_payload_holds_only_cells_and_provenance() -> None:
    """No unit id, coordinate, type, person, wealth or appliance field survives, in any
    serialisation; a cell is its grid index, count and load, with the grid and run."""
    r = rel.project(_units(), GRID, run="run-1")
    payload = rel.payload(r)
    assert set(payload) == {"grid", "run", "unit", "cells", "complete", "suppression"}
    assert set(payload["grid"]) == {"x0", "y0", "dx", "dy", "crs", "version"}
    for c in payload["cells"]:
        assert set(c) == {"i", "j", "households", "load_kwh", "withheld"}
    text = json.dumps(payload)
    for leak in ("h1", "h2", "h3", "0.2", "0.7", "type", "person", "wealth", "owner"):
        assert leak not in text, leak
    assert lib.shared(r) == payload  # the one door now lets a projection through


def test_the_door_still_refuses_anything_but_a_projection() -> None:
    with pytest.raises(lib.NotShareable):
        lib.shared({"shareable": True, "cells": []})
    rec = lib.internal_record(
        {"a": 1.0},
        1.0,
        4.0,
        source=lib.combine(
            [
                lib.AggregateItem(
                    key=lib.SourceKey("X", "s", "1", "2020", "d", "r", "u", "f", "m"),
                    partition="p",
                    numerator=1.0,
                    denominator=4.0,
                    tag="C",
                    basis="synthetic",
                )
            ]
        ),
        stock=lib.target(1.0),
        stock_provenance={"tag": "C"},
        size_record=object(),
    )
    with pytest.raises(lib.NotShareable):
        lib.shared(rec)


def test_invalid_units_and_grids_are_refused() -> None:
    with pytest.raises(lib.InvalidInput):
        rel.project([rel.Unit(id="x", x=0.1, y=0.1, households=-1.0, load_kwh=1.0)], GRID, "r")
    with pytest.raises(lib.InvalidInput):
        rel.project(
            [rel.Unit(id="x", x=float("nan"), y=0.1, households=1.0, load_kwh=1.0)], GRID, "r"
        )
    with pytest.raises(lib.InvalidInput):
        rel.Grid(x0=0.0, y0=0.0, dx=0.0, dy=1.0, crs="c", version="v")
    with pytest.raises(lib.InvalidInput):
        rel.project([*_units(), _units()[0]], GRID, "r")  # one unit twice


# ------------------------------------------------------------------ suppression


def test_a_suppressed_cell_is_withheld_never_zero_and_nothing_rescales() -> None:
    """With a declared support rule (D, here a fixture of 1 household), the 0.5-household
    cell is withheld: no count, no load, marked so. Visible cells keep their values, and
    the release says it is partial; no total lets the withheld cell be recovered."""
    units = [*_units(), rel.Unit(id="h4", x=3.2, y=0.1, households=0.5, load_kwh=0.4)]
    rule = rel.Suppression(min_households=1.0, tag="C", basis="synthetic fixture")
    r = rel.project(units, GRID, run="r", suppression=rule)
    by = {c.cell: c for c in r.cells}
    assert by[(3, 0)].withheld is True
    assert by[(3, 0)].households is None and by[(3, 0)].load_kwh is None
    assert (by[(0, 0)].households, by[(1, 0)].households) == (1.5, 2.0)
    assert r.complete is False and r.total_households is None
    p = rel.payload(r)
    assert p["complete"] is False and "total" not in json.dumps(p)
    assert p["suppression"] == {"min_households": 1.0, "tag": "C", "basis": "synthetic fixture"}


def test_no_suppression_rule_is_invented() -> None:
    """No rule given: none applied, and the payload says so; the rule needs its basis."""
    r = rel.project(_units(), GRID, run="r")
    assert rel.payload(r)["suppression"] is None
    with pytest.raises(lib.InvalidInput):
        rel.Suppression(min_households=1.0, tag="D", basis="")


# ------------------------------------------------------------------ equal service


def test_two_plans_get_the_same_requested_load() -> None:
    requested = {(0, 0): 60.0, (1, 0): 40.0}
    out = rel.equal_service(
        requested, {"grid": {(0, 0): 60.0, (1, 0): 40.0}, "minigrid": {(0, 0): 54.0, (1, 0): 36.0}}
    )
    assert out["grid"].requested == out["minigrid"].requested == requested
    assert sum(out["grid"].requested.values()) == 100.0
    assert out["grid"].unmet == {(0, 0): 0.0, (1, 0): 0.0}
    assert out["minigrid"].unmet == pytest.approx({(0, 0): 6.0, (1, 0): 4.0})
    with pytest.raises(lib.InvalidInput):  # a plan may not supply more than is requested
        rel.equal_service(requested, {"x": {(0, 0): 70.0, (1, 0): 40.0}})
    with pytest.raises(lib.InvalidInput):  # nor change which cells are served
        rel.equal_service(requested, {"x": {(0, 0): 60.0}})


# ------------------------------------------------------------------ C isolation


def test_c_items_never_reach_an_operative_input() -> None:
    """Changing a C comparison changes no operative output: `operative` keeps P and D items
    only, so the combined share is the same whatever the C item says."""
    key = lib.SourceKey("X", "s", "1", "2020", "d", "r", "u", "f", "m")

    def item(part: str, num: float, tag: str) -> lib.AggregateItem:
        return lib.AggregateItem(
            key=key,
            partition=part,
            numerator=num,
            denominator=4.0,
            tag=tag,
            basis="synthetic fixture",
        )

    base = [item("a", 1.0, "D"), item("b", 2.0, "D")]
    one = lib.combine(rel.operative([*base, item("c", 0.0, "C")]))
    two = lib.combine(rel.operative([*base, item("c", 4.0, "C")]))
    assert one == two and one.value == pytest.approx(3 / 8)
    with pytest.raises(lib.InvalidInput):
        rel.operative([item("c", 1.0, "C")])  # nothing operative left: never C in its place
