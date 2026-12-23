"""No person, team role, issue or comment number in the text a reader sees.

Reader mode hides working notes on screen, but a step's stored notes, its Study options text, the
bill and the exports carry the text as the code writes it. The flip's test (test_reader_words.py)
holds the wind and biomass strings to that; this one holds every string literal of the modules whose
text reaches the hydro, generator and supply panels, the Assumptions, the bill and the portfolio
zip. The sources these notes cited are kept in the methods record. Docstrings and comments are the
code's own record and are not read.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CORE = ROOT / "packages/core/src/gisele/core"
API = ROOT / "packages/api/src/gisele/api"
MODULES = [
    *sorted((CORE / "block6").glob("*.py")),
    CORE / "block8/costing.py",
    CORE / "block5/hydro.py",
    CORE / "block5/hydro_reaches.py",
    CORE / "block5/siting.py",
    CORE / "block5/wind.py",
    API / "mgpy_run.py",
    API / "portfolio_zip.py",
]

NAMES = re.compile(r"(?<![\w#-])#\d{2,3}\b|\b\d{10}\b")


def _literals(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text())
    docs = set()
    inner = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docs.add(id(body[0].value))
        if isinstance(node, ast.JoinedStr):
            inner.update(id(v) for v in node.values)
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
            out.append((node.lineno, text))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in docs and id(node) not in inner:
                out.append((node.lineno, node.value))
    return out


@pytest.mark.parametrize("path", MODULES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_no_issue_or_comment_number_in_reader_text(path: Path) -> None:
    found = [
        f"{path.name}:{line}: {m.group(0)!r} in {text[:90]!r}"
        for line, text in _literals(path)
        if (m := NAMES.search(text))
    ]
    assert not found, "\n".join(found)


@pytest.mark.parametrize("text", ["as before #140", "see 1234567890"])
def test_the_rule_catches(text: str) -> None:
    assert NAMES.search(text)


@pytest.mark.parametrize(
    "text", ["#1b1f24", "#969696", "a fall cannot be ruled out", "Richter et al. 2012"]
)
def test_the_rule_leaves(text: str) -> None:
    assert not NAMES.search(text)
