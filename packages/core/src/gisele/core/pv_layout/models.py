"""Public inputs and serializable outputs; all distances are metres."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any


class InputError(ValueError):
    """The request is invalid or outside the documented model domain."""


class SearchLimitError(ValueError):
    """The requested search exceeds an explicit computational limit."""


def number(name: str, value: float, *, minimum: float = 0, strict: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise InputError(f"{name} must be a finite number.")
    if value < minimum or (strict and value == minimum):
        relation = "greater than" if strict else "at least"
        raise InputError(f"{name} must be {relation} {minimum}.")


@dataclass(frozen=True)
class ModuleSpec:
    width_m: float = 1.134  # Along the row.
    length_m: float = 2.278  # Along the tilted slope, one module deep.
    power_kwp: float = 0.55

    def __post_init__(self) -> None:
        for key, value in asdict(self).items():
            number(key, value, strict=True)


@dataclass(frozen=True)
class SpacingRules:
    edge_setback_m: float = 2.0
    exclusion_setback_m: float = 2.0
    module_gap_m: float = 0.02
    min_row_gap_m: float = 0.5
    tilt_deg: float | None = None
    min_tilt_deg: float = 10.0
    design_solar_elevation_deg: float | None = None
    solar_window_half_hours: float = 3.0
    max_shading_profile_angle_deg: float | None = 20.0
    shadow_multiplier: float = 1.0
    track_width_m: float = 4.0
    track_clearance_m: float = 0.5
    max_offsite_track_m: float = 30.0

    def __post_init__(self) -> None:
        for key, value in asdict(self).items():
            if key in ("tilt_deg", "design_solar_elevation_deg", "max_shading_profile_angle_deg"):
                continue
            number(key, value, strict=key == "track_width_m")
        if self.shadow_multiplier < 1:
            raise InputError("shadow_multiplier must be at least 1.")
        if self.solar_window_half_hours >= 6:
            raise InputError("solar_window_half_hours must be less than 6.")
        if self.min_tilt_deg > 60:
            raise InputError("min_tilt_deg must not exceed 60.")
        if self.max_shading_profile_angle_deg is not None:
            number("max_shading_profile_angle_deg", self.max_shading_profile_angle_deg, strict=True)
            if self.max_shading_profile_angle_deg >= 90:
                raise InputError("max_shading_profile_angle_deg must be less than 90.")
        if self.tilt_deg is not None:
            number("tilt_deg", self.tilt_deg)
            if self.tilt_deg >= 90:
                raise InputError("tilt_deg must be less than 90.")
        if self.design_solar_elevation_deg is not None:
            number("design_solar_elevation_deg", self.design_solar_elevation_deg, strict=True)
            if self.design_solar_elevation_deg > 90:
                raise InputError("design_solar_elevation_deg must be at most 90.")

    @classmethod
    def legacy(cls, **overrides) -> SpacingRules:
        """Reproduce the original noon-only geometry for explicit comparisons."""
        return cls(
            **{
                "solar_window_half_hours": 0.0,
                "max_shading_profile_angle_deg": None,
                "track_width_m": 3.0,
                "min_tilt_deg": 0.0,
                **overrides,
            }
        )


@dataclass(frozen=True)
class PowerHouseSpec:
    width_m: float = 10.0
    length_m: float = 6.0
    clearance_m: float = 1.0

    def __post_init__(self) -> None:
        for key, value in asdict(self).items():
            number(key, value, strict=key != "clearance_m")


@dataclass(frozen=True)
class EquipmentSpec:
    """Physical footprint plus uniform planning clearance, not electrical sizing."""

    width_m: float
    length_m: float
    clearance_m: float
    count: int = 1

    def __post_init__(self) -> None:
        for key in ("width_m", "length_m", "clearance_m"):
            number(key, getattr(self, key), strict=key != "clearance_m")
        if (
            isinstance(self.count, bool)
            or not isinstance(self.count, int)
            or not 0 <= self.count <= 100
        ):
            raise InputError("Equipment count must be an integer between 0 and 100.")


@dataclass(frozen=True)
class SiteAllowances:
    """Explicit site reservations. Source/proxy distinctions are in provenance.py."""

    enabled: bool = True
    fence_setback_m: float = 1.8
    perimeter_road_width_m: float = 4.0
    drainage_width_m: float = 2.0
    block_walkway_width_m: float = 1.2
    block_span_m: float = 40.0
    inverter: EquipmentSpec = field(default_factory=lambda: EquipmentSpec(2.562, 0.956, 1.0))
    battery: EquipmentSpec = field(default_factory=lambda: EquipmentSpec(6.058, 2.438, 3.048))

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise InputError("SiteAllowances.enabled must be boolean.")
        for key in (
            "fence_setback_m",
            "perimeter_road_width_m",
            "drainage_width_m",
            "block_walkway_width_m",
            "block_span_m",
        ):
            number(key, getattr(self, key), strict=key == "block_span_m")
        for key in ("inverter", "battery"):
            value = getattr(self, key)
            if isinstance(value, dict):
                object.__setattr__(self, key, EquipmentSpec(**value))
            elif not isinstance(value, EquipmentSpec):
                raise InputError(f"{key} must be an EquipmentSpec or its field dictionary.")

    @classmethod
    def disabled(cls) -> SiteAllowances:
        return cls(enabled=False)


@dataclass(frozen=True)
class SearchOptions:
    azimuth_step_deg: float = 10.0
    phase_samples: int = 3
    house_grid_samples: int = 7
    max_house_candidates: int = 48
    max_cells_per_grid: int = 250_000
    max_visibility_vertices: int = 600
    enclosure_grid_cells: int = 80
    cable_house_candidates: int = 6

    def __post_init__(self) -> None:
        number("azimuth_step_deg", self.azimuth_step_deg, strict=True)
        if not 1 <= self.azimuth_step_deg <= 90:
            raise InputError("azimuth_step_deg must be between 1 and 90.")
        for key, value in asdict(self).items():
            if key == "azimuth_step_deg":
                continue
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise InputError(f"{key} must be a positive integer.")
        if self.phase_samples > 10 or not 2 <= self.house_grid_samples <= 30:
            raise InputError("phase_samples must be <= 10; house_grid_samples must be 2..30.")
        if not 20 <= self.enclosure_grid_cells <= 300 or self.cable_house_candidates > 24:
            raise InputError(
                "enclosure_grid_cells must be 20..300 and cable_house_candidates <= 24."
            )


@dataclass(frozen=True)
class RowSpacing:
    tilt_deg: float
    design_solar_elevation_deg: float
    module_ground_depth_m: float
    module_height_m: float
    shadow_gap_m: float
    row_gap_m: float
    row_pitch_m: float
    winter_noon_elevation_deg: float
    solar_window_half_hours: float
    profile_limit_gap_m: float
    resulting_profile_angle_deg: float
    nominal_collector_gcr: float
    nominal_horizontal_gcr: float


def row_spacing(latitude: float, module: ModuleSpec, rules: SpacingRules) -> RowSpacing:
    number("latitude", latitude, minimum=-90)
    if latitude > 90:
        raise InputError("latitude must be between -90 and 90.")
    tilt = (
        min(max(abs(latitude), rules.min_tilt_deg), 60.0)
        if rules.tilt_deg is None
        else rules.tilt_deg
    )
    noon_elevation = 90.0 - abs(latitude) - 23.44
    phi, declination, hour_angle = map(
        math.radians, (abs(latitude), -23.44, 15 * rules.solar_window_half_hours)
    )
    sine_elevation = math.sin(phi) * math.sin(declination) + math.cos(phi) * math.cos(
        declination
    ) * math.cos(hour_angle)
    elevation = (
        math.degrees(math.asin(max(-1, min(1, sine_elevation))))
        if rules.design_solar_elevation_deg is None
        else rules.design_solar_elevation_deg
    )
    if elevation <= 0:
        raise InputError(
            "The winter-solstice design window reaches the horizon at this latitude; "
            "supply a positive design_solar_elevation_deg for a different design condition."
        )
    depth = module.length_m * math.cos(math.radians(tilt))
    height = module.length_m * math.sin(math.radians(tilt))
    shadow = height / math.tan(math.radians(elevation)) * rules.shadow_multiplier
    profile_gap = (
        height
        / math.tan(math.radians(rules.max_shading_profile_angle_deg))
        * rules.shadow_multiplier
        if rules.max_shading_profile_angle_deg is not None
        else 0.0
    )
    gap = max(rules.min_row_gap_m, shadow, profile_gap)
    pitch = depth + gap
    return RowSpacing(
        tilt,
        elevation,
        depth,
        height,
        shadow,
        gap,
        pitch,
        noon_elevation,
        rules.solar_window_half_hours,
        profile_gap,
        math.degrees(math.atan2(height, gap)),
        module.length_m / pitch,
        depth / pitch,
    )


@dataclass
class LayoutResult:
    status: str
    target_kwp: float
    fitted_kwp: float
    module_count: int
    required_modules: int
    searched_capacity_kwp: float
    searched_capacity_modules: int
    best_azimuth_deg: float | None
    row_bearing_deg: float | None
    spacing: dict[str, float]
    areas_m2: dict[str, float]
    reasons: list[dict[str, Any]]
    warnings: list[str]
    search: dict[str, Any]
    geojson: dict[str, Any]
    projection: dict[str, Any] = field(default_factory=dict)
    density: dict[str, Any] = field(default_factory=dict)
    provenance: dict[str, Any] = field(default_factory=dict)
    design: dict[str, Any] = field(default_factory=dict)

    @property
    def fits_target(self) -> bool:
        return self.status == "fits"

    @property
    def area_used_m2(self) -> float:
        return self.areas_m2["used"]

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["fits_target"] = self.fits_target
        result["area_used_m2"] = self.area_used_m2
        return result
