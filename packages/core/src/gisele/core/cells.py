"""Per-cell attributes on H3 resolution 8.

For each cell: distance from its centre to the nearest MV and HV line (and to
lines of unknown voltage, reported apart), population from WorldPop summed over
the pixels whose centres fall in the cell, and the served share of its
buildings (HREA lightscore at or above the threshold).

Like the building attributes, a cell's values depend only on the cell, so the
nationwide precompute and a live computation for one polygon agree exactly.
Population sums run over pixels sorted by cell and then by position in the
raster, so the float additions happen in the same order whatever window the
pixels were read from.
"""

from __future__ import annotations

import threading
from collections.abc import Iterable, Sequence

import h3
import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from gisele.core.geometry import WGS84, project, utm_epsg
from gisele.core.types import FeatureSet, RasterWindow

CODE_VERSION = "cells/1"
RESOLUTION = 8


def cell_polygon(cell: str) -> shapely.Polygon:
    ring = [(lng, lat) for lat, lng in h3.cell_to_boundary(cell)]
    return shapely.Polygon(ring)


def cells_covering(geom: BaseGeometry, res: int = RESOLUTION) -> list[str]:
    """Every cell that overlaps `geom` (not only those whose centre lies inside)."""
    cells: set[str] = set()
    for part in shapely.get_parts(geom):
        if part.is_empty:
            continue
        shape = h3.LatLngPoly(
            [(y, x) for x, y in part.exterior.coords],
            *[[(y, x) for x, y in ring.coords] for ring in part.interiors],
        )
        cells.update(h3.h3shape_to_cells_experimental(shape, res, contain="overlap"))
    return sorted(cells)


def pixel_cells(
    pop: RasterWindow, res: int = RESOLUTION
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Cell id, value and centre (x, y) of every populated pixel of a window."""
    data = pop.data
    valid = np.isfinite(data) & (data > 0)
    if pop.nodata is not None:
        valid &= data != pop.nodata
    rows, cols = np.nonzero(valid)
    a, _, c, _, e, f = pop.transform
    x = c + (cols + 0.5) * a
    y = f + (rows + 0.5) * e
    ids = np.array(
        [h3.latlng_to_cell(yy, xx, res) for xx, yy in zip(x, y, strict=True)], dtype=object
    )
    return ids, data[rows, cols].astype(np.float64), x, y


def population_by_cell(pop: RasterWindow | None, cells: Iterable[str]) -> dict[str, float]:
    wanted = set(cells)
    out = dict.fromkeys(wanted, 0.0)
    if pop is None or pop.data.size == 0:
        return out
    ids, vals, x, y = pixel_cells(pop)
    keep = np.isin(ids, list(wanted))
    ids, vals, x, y = ids[keep], vals[keep], x[keep], y[keep]
    if len(ids) == 0:
        return out
    # rounding the centres to 1e-9 degrees makes the order independent of the window origin
    order = np.lexsort((np.round(x, 9), -np.round(y, 9), ids.astype(str)))
    ids, vals = ids[order], vals[order]
    starts = np.flatnonzero(np.r_[True, ids[1:] != ids[:-1]])
    sums = np.add.reduceat(vals, starts)
    for cid, total in zip(ids[starts], sums, strict=True):
        out[str(cid)] = float(total)
    return out


def _line_sets(grid: FeatureSet) -> dict[str, np.ndarray]:
    if len(grid) == 0:
        return {
            "mv": grid.geometry,
            "hv": grid.geometry,
            "unknown": grid.geometry,
            "mv_osm": grid.geometry,
        }
    vclass = grid.column("voltage_class")
    source = grid.column("source")
    feature = grid.columns.get("feature")
    line = np.ones(len(grid), dtype=bool) if feature is None else feature == "line"
    return {
        "mv": grid.geometry[line & (vclass == "MV")],
        "hv": grid.geometry[line & (vclass == "HV")],
        "unknown": grid.geometry[line & (vclass == "unknown")],
        "mv_osm": grid.geometry[line & (vclass == "MV") & (source == "osm")],
    }


class LineIndex:
    """Grid lines projected once per UTM zone, with an STRtree per line set."""

    def __init__(self, grid: FeatureSet) -> None:
        self.sets = _line_sets(grid)
        self._trees: dict[tuple[int, str], tuple[shapely.STRtree, np.ndarray] | None] = {}
        self._lock = threading.Lock()

    def tree(self, epsg: int, name: str) -> tuple[shapely.STRtree, np.ndarray] | None:
        """The tree for a zone and line set, built once under a lock (the index is
        shared by concurrent runs in the API process)."""
        key = (epsg, name)
        with self._lock:
            if key not in self._trees:
                geoms = self.sets[name]
                if len(geoms) == 0:
                    self._trees[key] = None
                else:
                    proj = project(geoms, WGS84, f"EPSG:{epsg}")
                    tree = shapely.STRtree(proj)
                    tree.query(proj[:1])  # force construction before any concurrent use
                    self._trees[key] = (tree, proj)
            return self._trees[key]

    def distances(self, lon: np.ndarray, lat: np.ndarray, name: str) -> np.ndarray:
        out = np.full(len(lon), np.nan)
        if len(lon) == 0:
            return out
        epsg = np.array([utm_epsg(x, y) for x, y in zip(lon, lat, strict=True)])
        for zone in np.unique(epsg):
            sel = epsg == zone
            found = self.tree(int(zone), name)
            if found is None:
                continue
            tree, _ = found
            pts = project(shapely.points(lon[sel], lat[sel]), WGS84, f"EPSG:{int(zone)}")
            idx, dist = tree.query_nearest(pts, return_distance=True, all_matches=False)
            vals = np.full(int(sel.sum()), np.nan)
            vals[idx[0]] = dist
            out[sel] = vals
        return out


def cell_attributes(
    cells: Sequence[str],
    lines: LineIndex,
    pop: RasterWindow | None,
    buildings: FeatureSet,
    hrea_threshold: float = 0.5,
) -> FeatureSet:
    """Attributes of `cells` (sorted by id). `buildings` must hold every building of these cells."""
    ids = np.array(sorted(cells), dtype=object)
    centres = [h3.cell_to_latlng(c) for c in ids]
    lat = np.array([c[0] for c in centres], dtype=np.float64)
    lon = np.array([c[1] for c in centres], dtype=np.float64)
    pop_by = population_by_cell(pop, ids)

    b_cell = buildings.column("h3_r8")
    light = (
        buildings.column("hrea_lightscore").astype(np.float64) if len(buildings) else np.empty(0)
    )
    n_b = np.zeros(len(ids), dtype=np.int64)
    n_known = np.zeros(len(ids), dtype=np.int64)
    n_served = np.zeros(len(ids), dtype=np.int64)
    light_sum = np.zeros(len(ids))
    pos = {c: i for i, c in enumerate(ids)}
    for c, v in zip(b_cell, light, strict=True):
        i = pos.get(c)
        if i is None:
            continue
        n_b[i] += 1
        if not np.isnan(v):
            n_known[i] += 1
            light_sum[i] += v
            n_served[i] += v >= hrea_threshold
    with np.errstate(divide="ignore", invalid="ignore"):
        share = np.where(n_known > 0, n_served / np.maximum(n_known, 1), np.nan)
        mean_light = np.where(n_known > 0, light_sum / np.maximum(n_known, 1), np.nan)

    geoms = np.array([cell_polygon(c) for c in ids], dtype=object)
    columns = {
        "cell_id": ids,
        "lon": np.round(lon, 7),
        "lat": np.round(lat, 7),
        "dist_mv_m": np.round(lines.distances(lon, lat, "mv"), 1),
        "dist_mv_osm_m": np.round(lines.distances(lon, lat, "mv_osm"), 1),
        "dist_hv_m": np.round(lines.distances(lon, lat, "hv"), 1),
        "dist_line_unknown_kv_m": np.round(lines.distances(lon, lat, "unknown"), 1),
        "population": np.round(np.array([pop_by[c] for c in ids], dtype=np.float64), 3),
        "n_buildings": n_b,
        "n_buildings_hrea": n_known,
        "served_share": np.round(share, 4),
        "hrea_mean": np.round(mean_light, 4),
        "h3_r5": np.array([h3.cell_to_parent(c, 5) for c in ids], dtype=object),
    }
    return FeatureSet(geometry=geoms, columns=columns)
