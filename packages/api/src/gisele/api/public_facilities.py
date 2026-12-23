"""The shared inventory, read from the stored twin before demand or routing."""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from gisele.core.block3 import facilities as fac
from gisele.core.geojson import Layer

if TYPE_CHECKING:
    from gisele.api.runner import RunState


def enabled(state: RunState) -> bool:
    return switch_value(state.params.assumptions)


def switch_value(assumptions: Mapping[str, Any]) -> bool:
    from gisele.core.block3.model import PARAMS

    return fac.switch_value(assumptions.get(fac.SWITCH, PARAMS[fac.KEY].value))


def points(state: RunState) -> tuple[fac.FacilityPoint, ...]:
    if not enabled(state):
        return ()
    from gisele.api.runner import twin_table

    features: list[dict[str, Any]] = []
    for name in ("facilities", "water_points"):
        layer = state.results["block2"].layers.get(name)
        if layer is not None:
            data = layer.as_dict() if isinstance(layer, Layer) else layer
            features.extend(data["features"])
    return fac.unplaced(twin_table(state), features, state.params.pins)
