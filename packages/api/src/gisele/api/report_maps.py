"""The report's maps for the screen: each printed map carries what it draws as JSON on its figure,
and the screen draws it again as a map that pans and zooms (MapLibre GL, laid into the page by
`report_interactive`). Print never sees the JSON (`report.render_pdf` drops it), so the PDF is the
page it was.

A served page's printed image may still show every footprint, as it did; the map laid over it never
does.

A map is a list of layers, each drawn in the printed map's colours and words:

- `fill`: polygons, each a list of rings of [lon, lat];
- `line`: lines, each a list of [lon, lat];
- `point`: points, [lon, lat];
- `cells`: the households' 100 m cells, [i, j] on the grid (x0, y0, dx, dy) that
  `gisele.core.lattice.cell_grid` lays on a fixed lattice, its origin never a home's coordinates.

A layer's `tips` (one a feature) is what a click on it says; its `colors`, when given, are a
colour a feature. Coordinates are rounded to 6 decimals, about 0.1 m. The layers stack as
the printed map's do: water and roads, then the buildings and cells, then the lines and the
polygon's outline, then the points (`Z`, or a layer's own `z`).
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import shapely

DIGITS = 6
# each kind's place in the stack, the printed map's zorder in order
Z = {"fill": 1.0, "cells": 1.0, "line": 2.0, "point": 3.0}


def _xy(a: Any) -> list[list[float]]:
    return [[round(float(x), DIGITS), round(float(y), DIGITS)] for x, y, *_ in np.asarray(a)]


def _parts(g: Any) -> list[Any]:
    """A geometry's single parts: a multi-part or a collection opened up, empties dropped."""
    if g is None or g.is_empty:
        return []
    if hasattr(g, "geoms"):
        return [p for sub in g.geoms for p in _parts(sub)]
    return [g]


def polygons(geoms: Sequence[Any]) -> tuple[list[Any], list[int]]:
    """Each polygon as its rings, and for each the index of the geometry it came from (a
    multi-polygon gives several, and they share their geometry's tip)."""
    out: list[Any] = []
    src: list[int] = []
    for k, g in enumerate(geoms):
        for p in _parts(g):
            if p.geom_type == "Polygon":
                out.append([_xy(p.exterior.coords)] + [_xy(r.coords) for r in p.interiors])
                src.append(k)
    return out, src


def lines(geoms: Sequence[Any]) -> tuple[list[Any], list[int]]:
    """Each line's coordinates, a polygon giving its rings as lines, and for each the index
    of the geometry it came from."""
    out: list[Any] = []
    src: list[int] = []
    for k, g in enumerate(geoms):
        for p in _parts(g):
            if p.geom_type == "LineString":
                parts = [_xy(p.coords)]
            elif p.geom_type == "Polygon":
                parts = [_xy(p.exterior.coords)] + [_xy(r.coords) for r in p.interiors]
            else:
                continue
            out += parts
            src += [k] * len(parts)
    return out, src


def layer(
    kind: str,
    label: str,
    color: str,
    data: Sequence[Any],
    tips: Sequence[str] | None = None,
    colors: Sequence[str] | None = None,
    **style: Any,
) -> dict[str, Any] | None:
    """One layer, or None when it has nothing to draw. `style` carries `width`, `dash`,
    `opacity`, `ramp` (the legend's two ends for a layer coloured by a share), `legend`
    (False keeps a layer out of the legend) and `z` (its place in the stack, `Z`)."""
    if not data:
        return None
    out: dict[str, Any] = {"kind": kind, "label": label, "color": color, "data": list(data)}
    if tips is not None:
        out["tips"] = list(tips)
    if colors is not None:
        out["colors"] = list(colors)
    out.update({k: v for k, v in style.items() if v is not None})
    return out


def fill(
    label: str,
    color: str,
    geoms: Sequence[Any],
    tips: Sequence[str] | None = None,
    **style: Any,
) -> dict[str, Any] | None:
    polys, src = polygons(geoms)
    return layer(
        "fill", label, color, polys, [tips[k] for k in src] if tips is not None else None, **style
    )


def line(
    label: str,
    color: str,
    geoms: Sequence[Any],
    tips: Sequence[str] | None = None,
    **style: Any,
) -> dict[str, Any] | None:
    parts, src = lines(geoms)
    return layer(
        "line", label, color, parts, [tips[k] for k in src] if tips is not None else None, **style
    )


def points(
    label: str, color: str, xy: Sequence[tuple[float, float]], tips: Sequence[str] | None = None
) -> dict[str, Any] | None:
    return layer(
        "point",
        label,
        color,
        [[round(float(x), DIGITS), round(float(y), DIGITS)] for x, y in xy],
        tips,
    )


def cells(
    label: str,
    grid: tuple[float, float, float, float] | None,
    ij: Sequence[tuple[int, int]],
    colors: Sequence[str],
    tips: Sequence[str],
    ramp: tuple[str, str] | None = None,
    color: str = "#7a7a7a",
) -> dict[str, Any] | None:
    """The households' cells on their grid. The grid's numbers keep their full precision,
    so a cell's corners are the printed map's to the last digit."""
    out = layer("cells", label, color, [list(c) for c in ij], tips, colors, ramp=ramp)
    if out is not None and grid is not None:
        out["grid"] = list(grid)
    return out


def spec(
    bounds: Sequence[float],
    layers: Sequence[dict[str, Any] | None],
    attribution: str,
    note: str = "",
) -> dict[str, Any]:
    drawn = [x for x in layers if x is not None]
    drawn.sort(key=lambda x: x.get("z", Z[x["kind"]]))  # stable: equal places keep their order
    out: dict[str, Any] = {
        "bounds": [round(float(v), DIGITS) for v in bounds],
        "layers": [{k: v for k, v in x.items() if k != "z"} for x in drawn],
        "attribution": attribution,
    }
    if note:
        out["note"] = note
    return out


def attr(map_spec: Mapping[str, Any] | None) -> str:
    """The figure's attribute: the JSON in single quotes, escaped for them and for markup.
    `report.TAG_ATTR` takes it off before print."""
    if not map_spec:
        return ""
    text = json.dumps(map_spec, separators=(",", ":"), ensure_ascii=False)
    text = text.replace("&", "&amp;").replace("'", "&#x27;").replace("<", "&lt;")
    return f" data-map='{text.replace('>', '&gt;')}'"


def bounds_of(geoms: Sequence[Any]) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = shapely.total_bounds(np.asarray(list(geoms), dtype=object))
    return (float(x0), float(y0), float(x1), float(y1))
