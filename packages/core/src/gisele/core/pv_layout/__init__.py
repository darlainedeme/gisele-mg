"""Standalone PV layout planning with NumPy and Shapely."""

from .models import (
    EquipmentSpec,
    InputError,
    LayoutResult,
    ModuleSpec,
    PowerHouseSpec,
    SearchLimitError,
    SearchOptions,
    SiteAllowances,
    SpacingRules,
    row_spacing,
)
from .planner import plan_layout
from .profiles import CompactSpec, HouseSizing, MiniGridSpec, TableSpec

__all__ = [
    "CompactSpec",
    "EquipmentSpec",
    "HouseSizing",
    "InputError",
    "LayoutResult",
    "MiniGridSpec",
    "ModuleSpec",
    "PowerHouseSpec",
    "SearchLimitError",
    "SearchOptions",
    "SiteAllowances",
    "SpacingRules",
    "TableSpec",
    "plan_layout",
    "row_spacing",
]
