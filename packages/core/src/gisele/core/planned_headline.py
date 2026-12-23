"""The planned grid's headline distance: the nearest line a plan commits to, from the site's edge,
with what it is. Read by the run's `/grid-planned` route only, beside block 1's rows by status and
voltage (`gisele.core.grid_planned.distances`); no step of a run reads it."""

from __future__ import annotations

from typing import Any

import numpy as np
import shapely

from gisele.core.geometry import WGS84, project
from gisele.core.types import AOI, Artefact, FeatureSet

# lines a plan commits to, built or being built; a least-cost study's candidates (Kenya's)
# are reported apart, as under study
HEADLINE_STATUSES = ("planned", "under_construction")


def nearest_line(
    aoi: AOI, lines: Artefact[FeatureSet], statuses: tuple[str, ...]
) -> dict[str, Any] | None:
    """The nearest line of any of `statuses` and any voltage from the site's edge, ties
    broken by id: its distance in km and what it is (status, voltage, name, source and its
    date, end year where the source gives one); None where the layer holds no such line."""
    fs = lines.payload
    if not lines.available or not len(fs):
        return None
    cols = fs.columns
    pick = [
        i
        for i in range(len(fs))
        if cols["feature"][i] == "line"
        and cols["status"][i] in statuses
        and shapely.get_type_id(fs.geometry[i]) in (1, 5)
    ]
    if not pick:
        return None
    polygon = project(aoi.shape(), WGS84, aoi.crs)
    geoms = project(fs.geometry[pick], WGS84, aoi.crs)
    km = shapely.distance(polygon, geoms) / 1000.0
    best = min(range(len(pick)), key=lambda k: (float(km[k]), str(cols["id"][pick[k]])))
    i = pick[best]

    def plain(name: str) -> Any:
        col = cols.get(name)
        v = None if col is None else col[i]
        if isinstance(v, np.generic):
            v = v.item()
        return None if isinstance(v, float) and not np.isfinite(v) else v

    year_end = plain("year_end")
    return {
        "km": round(float(km[best]), 3),
        "from": "edge",
        "id": plain("id"),
        "status": plain("status"),
        "voltage_kv": plain("voltage_kv"),
        "voltage_class": plain("voltage_class"),
        "name": plain("name"),
        "source": plain("source"),
        "source_date": plain("source_date"),
        "year_end": None if year_end is None else int(year_end),
    }
