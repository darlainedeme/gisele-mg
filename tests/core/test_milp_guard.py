"""With the integer formulation on (minimum load, whole units) the joint search does not run, and
its pruning would keep only the relaxed optimum."""

from __future__ import annotations

import dataclasses
import inspect

from gisele.core.block6 import biomass_supply as bs
from gisele.core.block6 import mgpy_bridge as mb
from gisele.core.block6 import mgpy_joint as mj
from tests.core.test_mgpy import SMALL, _village

RESIDUES = bs.BiomassFuel("residues", 30000.0, 39.0, "t dry", 1.3)


def test_with_the_integer_formulation_the_run_keeps_block_6s_choice() -> None:
    v = _village()
    inp = dataclasses.replace(
        v,
        assumptions={**SMALL, "mgpy.sources": "joint", "mgpy.milp": True},
        biomass=bs.BiomassInputs(fuels=(RESIDUES,)),
        biomass_held_kw={"residues": 0.0},
    )
    assert not mj.anything(inp, mj.JointSources())
    stages: list[str] = []

    def solver(pl: dict[str, object]) -> dict[str, object]:
        stages.append(str(pl.get("stage")))
        return mb.solve_payload(pl)

    result, _, used = mj.run_joint(inp, mj.JointSources(), solver)
    assert result.status == "computed", result.message
    assert result.joint == {} and used is inp
    # one ordinary solve: no relaxed search, no free-units solve, no held bounds
    assert stages == ["None"]


def test_the_pruning_keeps_only_the_relaxed_optimum_where_the_solves_are_not_plain_lps() -> None:
    src = inspect.getsource(mj._search)
    assert 'exact = not bool(p_all["milp"])' in src
    assert "if prune and exact and signed" in src
    assert "_slopes(out, one) if exact else None" in src
