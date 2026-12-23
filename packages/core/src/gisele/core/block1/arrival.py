"""Block 1's grid-arrival evidence: the inputs the arrival class will read.
No class, year or chance is computed here; that is the step behind `block1.arrival_timing`.

From the grid-planned layer: the end year of the nearest under-construction and planned line of each
voltage class, where its source gives one; the nearest substation, planned, under construction or
existing in the grid layer; and whether the nearest planned transmission line counts toward arrival,
which it does only with a substation within `arrival_substation_km` of the site. A village beside a
planned 400 kV line with no substation is not a village the distribution grid is planned to reach.
"""

from __future__ import annotations

import numpy as np
import shapely

from gisele.core.geometry import WGS84, project
from gisele.core.types import AOI, Artefact, FeatureSet, Tag, Value

S34 = "3.4 Grid-arrival risk"
STATUSES = ("under_construction", "planned")
CLASSES = ("MV", "HV")


def _words(status: str) -> str:
    return status.replace("_", " ")


def _voltage(kv: object) -> str:
    try:
        v = float(kv)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "unknown voltage"
    return f"{v:g} kV" if np.isfinite(v) else "unknown voltage"


def _nearest(aoi: AOI, fs: FeatureSet, mask: np.ndarray) -> tuple[int, float] | None:
    """The nearest feature under `mask` to the site's edge, ties broken by id: its index and
    its distance in km."""
    idx = np.flatnonzero(mask)
    if not len(idx):
        return None
    poly = project(aoi.shape(), WGS84, aoi.crs)
    geoms = project(fs.geometry[idx], WGS84, aoi.crs)
    ids = fs.column("id", "")
    best = min(
        range(len(idx)),
        key=lambda k: (float(shapely.distance(poly, geoms[k])), str(ids[idx[k]])),
    )
    return int(idx[best]), float(shapely.distance(poly, geoms[best])) / 1000.0


def rows(
    aoi: AOI,
    planned: Artefact[FeatureSet],
    grid: Artefact[FeatureSet],
    substation_km: float,
) -> list[tuple[str, str, str, Value]]:
    """The arrival evidence as (key, section, label, value), or none when the site's country
    has no grid-planned layer, or one with no feature (Kenya's is published empty until its
    geodatabase is read), so that block 1's sheet there is the default's row for row."""
    if not planned.available or not len(planned.payload):
        return []
    fs = planned.payload
    feature = fs.column("feature", "line")
    status = fs.column("status")
    vclass = fs.column("voltage_class")
    year_end = fs.column("year_end")
    src = planned.sources
    out: list[tuple[str, str, str, Value]] = []

    def where(i: int, km: float) -> str:
        name = fs.column("name")[i]
        note = f"{_words(str(status[i]))} {_voltage(fs.column('voltage_kv')[i])} line"
        note += f" {name}" if name else ""
        note += f", {km:.1f} km from the site's edge, {fs.column('source')[i]}"
        return note + f", {fs.column('source_date')[i]}"

    # the end year of the nearest line of each status and class
    for st in STATUSES:
        for cls in CLASSES:
            label = f"End year of the nearest {_words(st)} {cls} line"
            found = _nearest(aoi, fs, (feature == "line") & (status == st) & (vclass == cls))
            if found is None:
                value = Value.unavailable(
                    f"no {_words(st)} {cls} line in the grid-planned layer", unit="year"
                )
            else:
                i, km = found
                y = year_end[i]
                ok = y is not None and np.isfinite(float(y))
                value = (
                    Value(value=int(y), unit="year", tag=Tag.PROXY, sources=src, note=where(i, km))
                    if ok
                    else Value.unavailable(
                        f"{where(i, km)}; its source gives no end year", unit="year"
                    )
                )
            out.append((f"grid_arrival.{st}.{cls.lower()}.year_end", S34, label, value))

    # the nearest substation: the plan's (any status) or an existing one in the grid layer
    best: tuple[float, str, tuple[str, ...]] | None = None
    near = _nearest(aoi, fs, feature == "substation")
    if near is not None:
        i, km = near
        best = (km, f"{_words(str(status[i]))} substation, {fs.column('source')[i]}", src)
    g = grid.payload
    if grid.available and len(g):
        gnear = _nearest(aoi, g, g.column("feature", "line") == "substation")
        if gnear is not None and (best is None or gnear[1] < best[0]):
            best = (gnear[1], f"existing substation, {g.column('source')[gnear[0]]}", grid.sources)
    sub = (
        Value(value=round(best[0], 3), unit="km", tag=Tag.PROXY, sources=best[2], note=best[1])
        if best is not None
        else Value.unavailable(
            "no substation in the grid-planned layer or the grid layer", unit="km"
        )
    )
    out.append(
        (
            "grid_arrival.substation_km",
            S34,
            "Distance to the nearest substation, from the edge",
            sub,
        )
    )

    # a planned transmission line counts toward arrival only with a substation in reach
    hv = _nearest(aoi, fs, (feature == "line") & np.isin(status, STATUSES) & (vclass == "HV"))
    label = "Nearest planned transmission line, for the arrival class"
    if hv is None:
        rule = Value.unavailable(
            "no planned or under-construction HV line in the grid-planned layer", unit=None
        )
    else:
        i, km = hv
        reach = best is not None and best[0] <= substation_km
        text = "counts" if reach else "context only"
        why = (
            f"a substation lies {best[0]:.1f} km from the site, within {substation_km:g} km"
            if reach and best is not None
            else f"no substation within {substation_km:g} km of the site"
            + (f" (the nearest is {best[0]:.1f} km)" if best is not None else "")
        )
        rule = Value(
            value=text, unit=None, tag=Tag.DEFAULT, sources=src, note=f"{where(i, km)}; {why}"
        )
    out.append(("grid_arrival.transmission_rule", S34, label, rule))
    return out
