"""The reach panel's credits (packages/web/src/content/licences.ts) are `sources.py`'s own text:
HydroSHEDS v1's Exhibit B statement and RiverATLAS v1.0's attribution and citation, carried wherever
a licensed reach shows. A change to either side fails here until the other follows."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from gisele.data import sources

TS = Path(__file__).resolve().parents[2] / "packages/web/src/content/licences.ts"


@pytest.mark.parametrize(
    "name", ["HYDROSHEDS_ATTRIBUTION", "RIVERATLAS_ATTRIBUTION", "RIVERATLAS_CITATION"]
)
def test_the_web_s_hydro_credits_are_sources_own_text(name: str) -> None:
    text = TS.read_text(encoding="utf-8")
    found = re.search(rf"export const {name} =\s*(\"(?:[^\"\\\\]|\\\\.)*\");", text)
    assert found is not None, f"{name} is not a single string literal in licences.ts"
    assert json.loads(found.group(1)) == getattr(sources, name)
