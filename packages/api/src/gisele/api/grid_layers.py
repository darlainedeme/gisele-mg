"""Which line layer each grid distance measures to, in words.

The run's one grid distance runs from the outline's nearest edge to the nearest grid connection
point in OpenStreetMap's power layer (block 1's `grid.mapped.edge_km`). The DRE Atlas's own figure
measures to its own line layer, the World Bank's 2017 Africa grid. The two differ where one layer
holds a line the other lacks.

The words move no number: the grid comparison prices the mapped connection point.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

ATLAS_LAYER = "the World Bank's 2017 Africa grid"

# block 1's words for the connection point (`gisele.core.block1.context._describe`):
# "OSM-mapped 110 kV substation 'Name' (osm:...) at ..." or
# "OSM-mapped MV 33 kV line 'Name' (osm:...), nearest point ..."
_POINT = re.compile(
    r"OSM-mapped(?: (?P<cls>MV|HV|LV|unknown))?(?: (?P<kv>\d+(?:\.\d+)?) kV)? "
    r"(?P<kind>substation|line)(?: '(?P<name>[^']*)')? \("
)


def _value(ind: Mapping[Any, Any], key: str) -> Mapping[str, Any]:
    v = ind.get(key)
    return v if isinstance(v, Mapping) else {}


def _km(ind: Mapping[Any, Any], key: str) -> float | None:
    v = _value(ind, key).get("value")
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def connection_point(ind: Mapping[Any, Any]) -> str | None:
    """Block 1's grid connection point in words ("the 110 kV substation Name"), read from
    its indicator's note; None where the note names none."""
    m = _POINT.search(str(_value(ind, "grid.mapped.edge_km").get("note") or ""))
    if m is None:
        return None
    kv = f"{float(m['kv']):g} kV " if m["kv"] else ""
    cls = f"{m['cls']} " if m["kind"] == "line" and m["cls"] in ("MV", "HV") and not kv else ""
    what = f"the {kv}{cls}{m['kind']}"
    return f"{what} {m['name']}" if m["name"] else what


def mapped_layer(ind: Mapping[Any, Any]) -> str:
    """OpenStreetMap's power layer with its extract's version ("grid-lines v1-...")."""
    sources = [str(s) for s in _value(ind, "grid.mapped.edge_km").get("sources") or []]
    grid = [s.replace("@", " ") for s in sources if s.startswith("grid-lines@")]
    return f"OpenStreetMap's power layer ({grid[0]})" if grid else "OpenStreetMap's power layer"


def dre_why(ind: Mapping[Any, Any]) -> str:
    """The DRE panel's words after a flagged grid comparison: what each figure measures to."""
    point = connection_point(ind)
    return (
        ", from the outline's nearest edge to the nearest grid connection point in "
        f"{mapped_layer(ind)}{', ' + point if point else ''}, the figure the grid comparison "
        f"prices. The Atlas's figure measures to its own line layer, {ATLAS_LAYER}, "
        "which holds lines OpenStreetMap lacks"
    )
