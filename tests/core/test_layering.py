"""`packages/core` never imports cloud SDKs, I/O engines or adapters."""

from __future__ import annotations

import ast
from pathlib import Path

CORE = Path(__file__).resolve().parents[2] / "packages" / "core" / "src" / "gisele" / "core"

FORBIDDEN = {
    "boto3",
    "botocore",
    "modal",
    "psycopg",
    "httpx",
    "requests",
    "urllib.request",
    "rasterio",
    "duckdb",
    "gisele.data",
    "gisele.api",
}


def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_core_has_no_forbidden_imports() -> None:
    offenders = []
    for path in sorted(CORE.rglob("*.py")):
        for name in _imports(path):
            if any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN):
                offenders.append(f"{path.relative_to(CORE)} imports {name}")
    assert not offenders, "\n".join(offenders)
