"""Explicit engineering inputs for the mini-grid and utility planning profiles."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from .models import InputError, ModuleSpec, PowerHouseSpec, SiteAllowances, number


@dataclass(frozen=True)
class TableSpec:
    portrait_rows: int = 2
    columns: int = 20
    table_gap_m: float = 0.4

    def __post_init__(self):
        for name in ("portrait_rows", "columns"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 100:
                raise InputError(f"{name} must be an integer in 1..100.")
        number("table_gap_m", self.table_gap_m)

    @property
    def modules(self):
        return self.portrait_rows * self.columns

    def envelope_module(self, module: ModuleSpec, module_gap_m: float):
        return ModuleSpec(
            self.columns * module.width_m + (self.columns - 1) * module_gap_m,
            self.portrait_rows * module.length_m + (self.portrait_rows - 1) * module_gap_m,
            self.modules * module.power_kwp,
        )


@dataclass(frozen=True)
class MiniGridSpec:
    fence_setback_m: float = 2.0
    gate_width_m: float = 4.0
    track_width_m: float = 3.0
    walkway_width_m: float = 1.0
    tables_per_block: int = 2
    rows_per_block: int = 4
    slope_pct: float | None = None
    drainage_trigger_slope_pct: float = 2.0
    drainage_width_m: float = 1.0
    downhill_bearing_deg: float | None = None
    max_house_gate_distance_m: float = 15.0
    cable_clearance_m: float = 0.15

    def __post_init__(self):
        for name, value in asdict(self).items():
            if name in ("slope_pct", "downhill_bearing_deg") and value is None:
                continue
            number(name, value, strict=name in ("gate_width_m", "track_width_m"))
        for name in ("tables_per_block", "rows_per_block"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise InputError(f"{name} must be a positive integer.")
        if self.downhill_bearing_deg is not None and self.downhill_bearing_deg >= 360:
            raise InputError("downhill_bearing_deg must be in [0, 360).")
        if self.gate_width_m < self.track_width_m:
            raise InputError("gate_width_m must be at least track_width_m.")


@dataclass(frozen=True)
class CompactSpec:
    """Owner-requested compact layout rules, pending the separate design rulebook."""

    fence_margin_m: float = 3.0
    house_array_gap_m: float = 1.0
    adaptive_waste_fraction: float = 0.20
    minimum_corner_angle_deg: float = 60.0
    expansion_reserve_tables: int = 0
    expansion_gap_m: float = 1.0
    placement_samples: int = 28
    positions_per_template: int = 24
    max_azimuth_deviation_deg: float = 15.0
    allow_stepped: bool = True
    adapt_table_width: bool = True
    orientation_mode: str = "auto"
    shape_mode: str = "auto"
    enclose_plot_holes: bool = True

    def __post_init__(self):
        for name, value in asdict(self).items():
            if name in ("orientation_mode", "shape_mode"):
                choices = (
                    ("auto", "north", "road_north", "road_rotated")
                    if name == "orientation_mode"
                    else ("auto", "rectangle", "stepped", "two_blocks")
                )
                if value not in choices:
                    raise InputError(f"{name} must be one of {choices}.")
                continue
            if name in ("allow_stepped", "adapt_table_width", "enclose_plot_holes"):
                if not isinstance(value, bool):
                    raise InputError(f"{name} must be boolean.")
                continue
            number(name, value, strict=name in ("fence_margin_m", "house_array_gap_m"))
        if self.fence_margin_m < 1:
            raise InputError("fence_margin_m must leave at least 1 m for the fence-line trench.")
        if not 0 <= self.adaptive_waste_fraction < 1:
            raise InputError("adaptive_waste_fraction must be in [0, 1).")
        if not 60 <= self.minimum_corner_angle_deg <= 90:
            raise InputError("minimum_corner_angle_deg must be in [60, 90].")
        for name in ("expansion_reserve_tables", "placement_samples", "positions_per_template"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise InputError(f"{name} must be an integer.")
        if not 8 <= self.placement_samples <= 100:
            raise InputError("placement_samples must be 8..100.")
        if not 1 <= self.positions_per_template <= 200:
            raise InputError("positions_per_template must be 1..200.")
        if not 0 <= self.max_azimuth_deviation_deg <= 15:
            raise InputError("max_azimuth_deviation_deg must be in 0..15.")


@dataclass(frozen=True)
class HouseSizing:
    """Indoor equipment allowances; capacity/dimensions are replaceable inputs.

    Battery cabinet geometry follows BYD LVS 24.0. Inverter geometry is a
    conservative 50 kW enclosure proxy. Clearances are planning placeholders.
    The electrical compatibility of a collection of cabinets is not implied.
    """

    battery_cabinet_usable_kwh: float = 24.0
    battery_cabinet_width_m: float = 0.65
    battery_cabinet_depth_m: float = 0.298
    inverter_unit_kw: float = 50.0
    inverter_width_m: float = 0.569
    inverter_depth_m: float = 0.621
    inverter_ac_dc_ratio: float = 1.0
    battery_ac_kw_per_pv_kwp: float = 1.0
    cabinet_gap_m: float = 0.20
    service_aisle_m: float = 1.0
    wall_margin_m: float = 0.30
    minimum_width_m: float = 4.0
    minimum_depth_m: float = 3.0
    outside_clearance_m: float = 1.0

    def __post_init__(self):
        for name, value in asdict(self).items():
            number(
                name,
                value,
                strict=name
                not in (
                    "cabinet_gap_m",
                    "wall_margin_m",
                    "outside_clearance_m",
                    "battery_ac_kw_per_pv_kwp",
                ),
            )

    def size(self, target_kwp, battery_usable_kwh):
        battery_count = math.ceil(battery_usable_kwh / self.battery_cabinet_usable_kwh)
        inverter_count = math.ceil(target_kwp * self.inverter_ac_dc_ratio / self.inverter_unit_kw)
        if battery_count:
            inverter_count += math.ceil(
                target_kwp * self.battery_ac_kw_per_pv_kwp / self.inverter_unit_kw
            )
        # Two battery banks share the rear wall; inverters occupy the front wall.
        bank_count = math.ceil(battery_count / 2)
        bank_width = max(
            0, bank_count * (self.battery_cabinet_width_m + self.cabinet_gap_m) - self.cabinet_gap_m
        )
        inv_width = (
            inverter_count * (self.inverter_width_m + self.cabinet_gap_m) - self.cabinet_gap_m
        )
        width = max(self.minimum_width_m, bank_width, inv_width) + 2 * self.wall_margin_m
        depth = max(
            self.minimum_depth_m,
            2 * self.battery_cabinet_depth_m
            + self.inverter_depth_m
            + 2 * self.service_aisle_m
            + 2 * self.wall_margin_m,
        )
        return PowerHouseSpec(width, depth, self.outside_clearance_m), battery_count, inverter_count


def profile_allowances(profile: str, mini: MiniGridSpec):
    if profile == "utility":
        return SiteAllowances()
    return SiteAllowances(
        fence_setback_m=mini.fence_setback_m,
        perimeter_road_width_m=0,
        drainage_width_m=0,
        block_walkway_width_m=mini.walkway_width_m,
    )
