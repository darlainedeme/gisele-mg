"""The wind and biomass strings a run stores, exports and shows in the Assumptions drawer are
written for a reader: no internal row, step or slice, and no issue or comment number.

The test reads every string literal that is not a docstring: all of them in the modules that
are wind's or biomass's alone, and in the shared modules those that name wind or biomass."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "packages/core/src/gisele/core"
API = ROOT / "packages/api/src/gisele/api"

# modules that are wind's or biomass's alone: every string literal
OWN = [
    CORE / "block5/wind.py",
    CORE / "block5/biomass.py",
    CORE / "block5/residue_season.py",
    CORE / "block6/wind_supply.py",
    CORE / "block6/biomass_supply.py",
    CORE / "block6/biomass_store.py",
    CORE / "block6/tie.py",
]
# shared modules: the literals that name wind or biomass
SHARED = [
    CORE / "block5/siting.py",
    CORE / "block6/supply.py",
    CORE / "block6/mgpy_bridge.py",
    API / "mgpy_run.py",
]
NAMES = re.compile(r"wind|biomass|gasifier|biogas|residue|turbine|machines|dung", re.I)
INTERNAL = re.compile(r"\brow \d+\b|\bslices? \d+\.\d+|\bstep \d\b|#\d{2,}|\b\d{10}\b")


def _literals(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text())
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docs.add(id(body[0].value))
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            out.append((node.lineno, node.value))
        elif isinstance(node, ast.JoinedStr):
            text = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
            out.append((node.lineno, text))
    return out


@pytest.mark.parametrize("path", OWN + SHARED, ids=lambda p: p.name)
def test_the_wind_and_biomass_strings_carry_no_internal_references(path: Path) -> None:
    own = path in OWN
    found = [
        f"{path.name}:{line}: {m.group(0)!r} in {text[:90]!r}"
        for line, text in _literals(path)
        if (own or NAMES.search(text)) and (m := INTERNAL.search(text))
    ]
    assert not found, "\n".join(found)
