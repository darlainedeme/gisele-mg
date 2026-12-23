"""A country's regional prices over the generic catalogue's (`catalogue.regional`)."""

from __future__ import annotations

import csv
import io
from collections.abc import Mapping
from dataclasses import replace

from gisele.core.costs import CostRow
from gisele.core.types import Tag

# The regional price tables, by name, and the country each serves; "generic" is none
REGIONAL_CATALOGUES = {"generic": None, "moz_2025": "MOZ"}
DEFAULT_REGIONAL = "generic"


def apply_regional(rows: Mapping[str, CostRow], text: str, name: str) -> dict[str, CostRow]:
    """A country's regional prices over the generic ones, line by line, each with its own low,
    central, high, source and tag ("regional"); a line the table does not carry keeps the generic
    value and its tag."""
    out = dict(rows)
    for r in csv.DictReader(io.StringIO(text)):
        rid = r["id"]
        if rid not in out:
            raise ValueError(f"the catalogue has no line {rid!r}")
        out[rid] = replace(
            out[rid],
            low=float(r["low"]),
            central=float(r["central"]),
            high=float(r["high"]),
            status="sourced",
            source=f"{name}: {r['source']}; {r['basis']}; {r['currency_year']}",
            tag=Tag.PROXY,
            edit_note=None,
        )
    return out
