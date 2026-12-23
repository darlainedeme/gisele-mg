"""Block 5's pick: the plot the power house goes on, or the point the user placed it at. A light
step after the plot analysis (`siting`): the analysis finds and checks the plots and fetches the sun
once per site, cached on the site; the pick reads its plots and chooses among them, so moving the
power house re-runs the pick and block 7 onward, never the analysis.

The power house goes, in this order:

- where the user placed it on the map (`root_point`): a point, not one of the plots,
  so it has no land checks of its own;
- on the plot the run pins (`plot_rank`), picked by the user or recommended by block 7
  and pinned by the orchestrator's rerun, with the reason;
- on the plot finder's first plot, as the analysis proposes; with no plot, at the load
  centre.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import shapely
from pydantic import BaseModel, Field

from gisele.core.block5.siting import LandStatus, Plot
from gisele.core.geojson import Layer, feature_collection

CODE_VERSION = "block5_pick/1"

POINT_NOTE = (
    "a point the user placed, not one of the plot finder's plots: block 5's land checks "
    "are for its plots, so the field plan checks this one"
)


@dataclass
class PickInputs:
    site_id: str
    candidates: list[Plot]
    proposed_root: dict[str, Any]  # the analysis's root: its first plot, or the load centre
    load_centre: dict[str, float]
    plot_rank: int | None = None
    root_point: tuple[float, float] | None = None
    # why the run pins its plot when block 7 recommended it (the orchestrator's text)
    pinned_source: str | None = None
    warnings: list[str] = field(default_factory=list)


class PlotPick(BaseModel):
    site_id: str
    how: str  # plot_finder, picked_by_user, recommended_by_block7, placed_by_user, load_centre
    chosen: Plot | None
    root: dict[str, Any]
    land_status: LandStatus | None
    note: str | None = None
    code_version: str = CODE_VERSION
    layers: dict[str, Any] = Field(default_factory=dict, exclude=True)


def _points(root: dict[str, Any], centre: dict[str, float]) -> dict[str, Layer]:
    """The power house where the pick puts it, and the load centre beside it."""
    return {
        "points": feature_collection(
            [shapely.Point(root["lon"], root["lat"]), shapely.Point(centre["lon"], centre["lat"])],
            {"kind": ["root", "load_centre"], "source": [root["source"], "weighted by households"]},
        )
    }


def pick_plot(inp: PickInputs) -> PlotPick:
    if inp.root_point is not None:
        lon, lat = (float(x) for x in inp.root_point)
        root = {"lon": lon, "lat": lat, "source": "moved by the user", "tag": "user"}
        return PlotPick(
            site_id=inp.site_id,
            how="placed_by_user",
            chosen=None,
            root=root,
            land_status=None,
            note=POINT_NOTE,
            layers=_points(root, inp.load_centre),
        )
    pinned = (
        next((p for p in inp.candidates if p.rank == inp.plot_rank), None)
        if inp.plot_rank is not None
        else None
    )
    plot = pinned or (inp.candidates[0] if inp.candidates else None)
    if plot is None:
        root = dict(inp.proposed_root)
        return PlotPick(
            site_id=inp.site_id,
            how="load_centre",
            chosen=None,
            root=root,
            land_status=None,
            note="no suitable plot: the network's root is the load centre",
            layers=_points(root, inp.load_centre),
        )
    if pinned is None:
        how, source = "plot_finder", f"proposed plot, rank {plot.rank}"
        note = (
            f"plot {inp.plot_rank} is not one of the plot finder's: its first plot instead"
            if inp.plot_rank is not None
            else None
        )
    elif inp.pinned_source:
        how, source, note = "recommended_by_block7", inp.pinned_source, None
    else:
        how, source, note = "picked_by_user", f"plot {plot.rank}, picked by the user", None
    root = {"lon": plot.lon, "lat": plot.lat, "source": source, "tag": "proxy"}
    return PlotPick(
        site_id=inp.site_id,
        how=how,
        chosen=plot,
        root=root,
        land_status=plot.land_status,
        note=note,
        layers=_points(root, inp.load_centre),
    )
