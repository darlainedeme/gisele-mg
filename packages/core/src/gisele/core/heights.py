"""Building heights for the 3D village view.

A footprint's measured height is the maximum of a building-height raster over the pixels whose
centre lies within `buffer_m` of it, kept when it is at least `min_m`. Otherwise the building is
drawn at `storey_m` a storey: the footprint's `num_floors` where it carries one, one storey
otherwise, and the view labels it.

Why the maximum within a short buffer and not the median inside: Open Buildings 2.5D
Temporal's effective resolution is about 4 m, so a hut's height is smeared over its edges.
At 19 rural settlements the median of the positive pixels inside a footprint gives site medians of
0.5 to 3.0 m, mostly below a storey; the maximum within 2 m gives 2.5 to 4.5 m.

The rule reads rasters it is handed (`RasterWindow`, north-up, in the footprints' metric
CRS), so it holds no I/O: the API reads the windows, chunk by chunk, and folds each in.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
import shapely

from gisele.core.params import Param, param
from gisele.core.types import RasterWindow, Tag

PARAMS: dict[str, Param] = {
    "buffer_m": param(
        2.0,
        "m",
        "pixels within this distance of a footprint count as its own: the product's ~4 m "
        "effective resolution smears a small building over its edges",
    ),
    "min_m": param(
        2.0,
        "m",
        "a measured maximum below this is the product's blur, not a building, and the "
        "building is drawn at the storey convention",
    ),
    "storey_m": param(
        3.0,
        "m",
        "the drawing convention where no measured height passes: 3 m a storey, one storey "
        "unless the footprint carries num_floors",
    ),
}

MEASURED_TAG = Tag.PROXY
FALLBACK_TAG = Tag.DEFAULT


def accumulate_max(
    footprints: Sequence[Any] | np.ndarray,
    window: RasterWindow,
    buffer_m: float,
    out: np.ndarray,
) -> None:
    """Fold one raster window into `out`, the running maximum per footprint (NaN where no
    pixel has been seen yet). Footprints and window share one metric CRS. Missing pixels
    (the window's nodata) and non-finite ones are skipped; a footprint whose buffer crosses
    window edges gets each window's share, so the windows can come in any order."""
    geoms = np.asarray(footprints, dtype=object)
    if geoms.size == 0:
        return
    a, _, c, _, e, f = window.transform
    data = window.data
    h, w = data.shape
    grown = shapely.buffer(geoms, buffer_m)
    frame = shapely.box(c, f + h * e, c + w * a, f)
    nodata = window.nodata
    for i in np.flatnonzero(shapely.intersects(grown, frame)):
        x0, y0, x1, y1 = shapely.bounds(grown[i])
        c0 = max(0, int(np.floor((x0 - c) / a)))
        c1 = min(w, int(np.ceil((x1 - c) / a)))
        r0 = max(0, int(np.floor((y1 - f) / e)))
        r1 = min(h, int(np.ceil((y0 - f) / e)))
        if c1 <= c0 or r1 <= r0:
            continue
        xs = c + (np.arange(c0, c1) + 0.5) * a
        ys = f + (np.arange(r0, r1) + 0.5) * e
        gx, gy = np.meshgrid(xs, ys)
        values = data[r0:r1, c0:c1][shapely.contains_xy(grown[i], gx, gy)]
        if nodata is not None:
            values = values[values != nodata]
        values = values[np.isfinite(values)]
        if values.size:
            top = float(values.max())
            if not out[i] >= top:  # NaN, or a lower maximum from an earlier window
                out[i] = top


def heights(
    measured_max: np.ndarray,
    num_floors: np.ndarray | None,
    params: Mapping[str, Param] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Each footprint's drawn height (m) and whether it is measured. `measured_max` is
    `accumulate_max`'s result; `num_floors` holds a footprint's storeys where known (NaN or
    below 1 where not)."""
    p = dict(params or PARAMS)
    measured = np.asarray(measured_max, dtype=float)
    keep = np.isfinite(measured) & (measured >= float(p["min_m"].value))
    floors = np.ones(len(measured))
    if num_floors is not None:
        n = np.asarray(num_floors, dtype=float)
        floors = np.where(np.isfinite(n) & (n >= 1), np.floor(n), 1.0)
    drawn = np.where(keep, measured, floors * float(p["storey_m"].value))
    return drawn, keep
