"""Block 10, the risk register and the environmental and social screen.

What could stop or damage the project that the numbers do not show, where it sits, how
serious it looks from the desk, and what someone has to check on the ground. Every row is
desk-based and says so, every row names its field check (block 11 turns them into the
plan), and every level comes from a threshold in `PARAMS`, placeholders all, which the
user edits as `block10.<name>`. Nothing is drawn: the block is deterministic.

The API measures the layers (flood depth, conflict events, cyclone tracks, WorldCover
along the network, Overture's protected areas and places) and hands the measures in; this
module turns measures into levels, levels into the register, and the register into the
screen under four frameworks (IFC, World Bank ESF, AfDB ISS, the national EIA law). The
screen never suggests a framework's top category, and says it is an indicative desk
screening, not a determination.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from gisele.core.params import Param, param, resolve, values

CODE_VERSION = "block10/8"

Level = Literal["none", "low", "medium", "high", "field", "review", "not_assessed"]
ORDER: dict[str, int] = {
    "high": 0,
    "field": 1,
    "review": 2,
    "medium": 3,
    "low": 4,
    "not_assessed": 5,
    "none": 6,
}

PARAMS: dict[str, Param] = {
    "minigrid_near_km": param(
        10.0,
        "km",
        "placeholder screening distance for mini-grids, read by the Context page's count and "
        "the verdict's sentence; the risk row is the overlap review instead",
    ),
    "protected_near_km": param(
        1.0,
        "km",
        "within 1 km of a protected area is flagged",
    ),
    "protected_far_km": param(5.0, "km", "the graded band, within 5 km"),
    "wetland_near_m": param(
        2000.0,
        "m",
        "Ramsar within 2 km; applied to WorldCover's wetland and mangrove classes, placeholder",
    ),
    "flood_depth_high_m": param(
        0.5, "m", "placeholder: a 100-year flood depth at the plot above this is high"
    ),
    "flood_share_medium": param(
        0.10,
        "share",
        "placeholder: a tenth of the network or the site's roads in the 100-year extent is medium",
    ),
    "tree_share_medium": param(
        0.10, "share", "placeholder: a tenth of the network in tree cover is medium"
    ),
    "cyclone_radius_km": param(100.0, "km", "IBTrACS history within 100 km"),
    "cyclone_since": param(1980, "year", "placeholder: the satellite era of the best tracks"),
    "cyclone_hurricane_kt": param(
        64.0,
        "kt",
        "a 10-minute mean wind (the WMO agency's, else La Réunion's): hurricane force, force 12 "
        "on WMO's Beaufort scale, and RSMC La Réunion's tropical cyclone stage (WMO RA I "
        "Tropical Cyclone Operational Plan)",
    ),
    "cyclone_storm_kt": param(
        34.0,
        "kt",
        "a 10-minute mean wind: gale force, force 8 on the Beaufort scale, and RSMC La "
        "Réunion's moderate tropical storm stage",
    ),
    "cyclone_high_storms": param(
        3,
        "storms",
        "placeholder: three or more hurricane-force passages within the radius "
        "since the start year is high",
    ),
    "cyclone_medium_storms": param(
        1, "storms", "placeholder: one hurricane-force passage, or five tropical storms, is medium"
    ),
    "cyclone_medium_ts": param(5, "storms", "placeholder: see cyclone_medium_storms"),
    "conflict_window_months": param(
        24,
        "months",
        "events over 24 months, whole months back from the latest event's day",
    ),
    "conflict_high_events_25km": param(
        5, "events", "placeholder: five or more UCDP events within 25 km is high"
    ),
    "conflict_medium_events_50km": param(
        1, "events", "placeholder: one UCDP event within 50 km is medium"
    ),
    "slope_high_pct": param(10.0, "%", "placeholder: a plot steeper than 10% is high"),
    "slope_medium_pct": param(5.0, "%", "placeholder: steeper than 5% is medium"),
    "road_far_m": param(
        1000.0, "m", "placeholder: a plot more than 1 km from a road is a medium access risk"
    ),
    "heritage_near_m": param(50.0, "m", "within 50 m of the plot or the network"),
    "grid_near_km": param(
        30.0,
        "km",
        "placeholder: a screening distance with no legal basis; block 1's mapped grid "
        "connection point nearer than this is a medium grid-arrival risk",
    ),
    "payment_low": param(0.90, "share", "placeholder: a payment rate under 90% is medium"),
    "payment_very_low": param(0.80, "share", "placeholder: under 80% is high"),
    "diesel_share_medium": param(
        0.20, "share", "placeholder: a fifth of the energy from diesel is a medium fuel exposure"
    ),
    "diesel_share_high": param(0.50, "share", "placeholder: half is high"),
    "imported_share_medium": param(
        0.50, "share", "placeholder: half the capital cost imported is a medium currency risk"
    ),
    "imported_share_high": param(0.75, "share", "placeholder: three quarters is high"),
    "clearing_usd_per_m": param(
        2.0, "USD/m", "placeholder: vegetation clearing along a line through tree cover"
    ),
    "pole_uplift_share": param(
        0.25,
        "share",
        "placeholder: the pole and mounting uplift for a cyclone zone, as a "
        "share of the pole and PV mounting lines",
    ),
    "guard_usd_month": param(
        150.0,
        "USD/month",
        "placeholder: a night guard at the power house where security is medium or high",
    ),
    "drainage_usd": param(
        3000.0, "USD", "placeholder: raising and draining a plot in the 100-year flood extent"
    ),
}


class RiskRow(BaseModel):
    id: str
    category: Literal["spatial", "non_technical"]
    item: str
    level: Level
    evidence: str
    sources: list[str] = Field(default_factory=list)
    affects: list[str] = Field(default_factory=list)
    standards: list[str] = Field(default_factory=list)  # IFC PS the row touches when flagged
    field_check: str
    tag: str = "desk-based"
    value_tag: str | None = None  # the tag of the number behind the level
    measure: dict[str, Any] = Field(default_factory=dict)
    threshold: str | None = None
    send_to_field: bool = True


class Framework(BaseModel):
    framework: str
    category: str
    top_category: str  # the one the screen never suggests
    scale: list[str]
    reasons: list[str]
    documents: list[str]


class Screen(BaseModel):
    level: Literal["low", "medium", "high"]
    standards: list[dict[str, Any]]
    frameworks: dict[str, Framework]
    mitigations: dict[str, str]
    disclaimer: str


class RiskRegister(BaseModel):
    site_id: str
    code_version: str = CODE_VERSION
    status: str = "computed"
    rows: list[RiskRow]
    screen: Screen
    block8_lines: list[dict[str, Any]]
    block9_params: dict[str, Any]
    notes: list[str] = Field(default_factory=list)
    parameters: dict[str, Any] = Field(default_factory=dict)


@dataclass
class RiskInputs:
    site_id: str
    country: str | None = None
    # protected areas from Overture's land use (OSM tags): name, distance to the site
    # (km, 0 inside), and whether the plot or the network is inside
    protected: Sequence[Mapping[str, Any]] = ()
    protected_sources: Sequence[str] = ()
    # WorldCover along the network and at the plot (class codes)
    plot_class: int | None = None
    network_m: float = 0.0
    network_tree_m: float = 0.0
    network_wetland_m: float = 0.0
    wetland_near_m: float | None = None  # distance from the plot to the nearest wetland cell
    worldcover_sources: Sequence[str] = ()
    # the tiles over the window that could not be read, and the tiles ESA publishes none of
    # (open sea), each by name
    worldcover_unread: Sequence[str] = ()
    worldcover_sea: Sequence[str] = ()
    # the JRC 100-year flood
    flood_available: bool = False
    plot_flood_m: float | None = None
    network_flood_share: float | None = None
    road_flood_share: float | None = None  # None where no road is mapped around the site
    roads_read: bool = True  # False where block 2's roads layer could not be read
    flood_sources: Sequence[str] = ()
    # IBTrACS
    cyclone_available: bool = False
    storms_hurricane: int = 0
    storms_tropical: int = 0
    cyclone_max_kt: float | None = None  # on the 10-minute basis
    cyclone_names: Sequence[str] = ()
    cyclone_sources: Sequence[str] = ()
    # "10-minute" (WMO when reunion, else La Réunion's), or "mixed" from a mirror that merged the
    # agencies' winds into one; None reads as 10-minute
    cyclone_basis: str | None = None
    cyclone_max_1min_kt: float | None = None  # the USA agencies' 1-minute peak, not counted
    cyclone_only_1min: int = 0  # storms with only a 1-minute wind at storm force, not counted
    cyclone_incomplete: int = 0  # storms with no usable 10-minute wind in the radius
    cyclone_provisional: int = 0  # included storms with provisional track points
    # UCDP GED
    conflict_available: bool = False
    events: Mapping[int, int] = field(default_factory=dict)  # radius km -> events in window
    # radius km -> UCDP location precision band (point, district, province, coarser, unrecorded) ->
    # events in window
    events_by_precision: Mapping[int, Mapping[str, int]] = field(default_factory=dict)
    deaths_50km: int = 0
    conflict_window: tuple[str, str] | None = None
    conflict_sources: Sequence[str] = ()
    security_class: str | None = None  # legacy country context, never a local UCDP substitute
    # the plot (block 5)
    plot_slope_pct: float | None = None
    # the plot's edge to the nearest mapped road within 5 km, None beyond, and why
    plot_road_m: float | None = None
    plot_access_note: str | None = None
    plot_landcover: str | None = None
    # heritage and worship within the radius: name, kind, distance m
    heritage: Sequence[Mapping[str, Any]] = ()
    heritage_sources: Sequence[str] = ()
    # grid arrival (block 1 and 9)
    grid_km: float | None = None
    grid_note: str | None = None
    grid_sources: Sequence[str] = ()  # the grid layer block 1's distance comes from
    # mini-grid context, assembled on request
    minigrid_km: float | None = None
    minigrid_name: str | None = None
    minigrid_operator: str | None = None
    minigrid_status: str | None = None
    minigrid_overlap: bool | None = None
    # a listed system's mapped point inside the site, the overlap where a list has no areas
    minigrid_inside: bool = False
    # what the list allows: "areas" (service areas drawn), "points" (points only), "failed" (the
    # list exists and could not be read), None (no list for the country)
    minigrid_coverage: str | None = None
    minigrid_sources: Sequence[str] = ()
    minigrid_source_note: str | None = None
    minigrid_note: str | None = None
    # non-technical (blocks 6, 8, 9 and the country register)
    underground: bool = False
    operating_model: str | None = None
    payment_rate: float | None = None
    cap_breach: bool | None = None
    diesel_share: float | None = None
    imported_share: float | None = None
    regulation: str | None = None  # yes, no, or None when the register has no row
    regulation_source: str | None = None
    eia: Mapping[str, Any] = field(default_factory=dict)  # the country's EIA law
    # costs for the lines passed to block 8
    pole_mount_usd: float = 0.0
    assumptions: Mapping[str, Any] | None = None
    closed: Sequence[str] = ()  # rows the user has closed (not sent to the field plan)


def _lvl(cond_high: bool, cond_medium: bool, cond_low: bool = True) -> Level:
    if cond_high:
        return "high"
    if cond_medium:
        return "medium"
    return "low" if cond_low else "none"


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0%}"


TEN_MINUTE = "10-minute"
MIXED = "mixed"
# UCDP's location precision bands an event is known only to (where_prec 3 and above)
COARSE = ("district", "province", "coarser")


def _precision_text(bands: Mapping[str, int], total: int) -> str:
    """The location precision of the events within 50 km (UCDP's where_prec)."""
    if not total:
        return ""
    coarse = sum(bands.get(k, 0) for k in COARSE)
    parts = [
        f"{bands[k]} {label}"
        for k, label in (
            ("point", "at a point or within 25 km of one"),
            ("district", "known only to a district"),
            ("province", "known only to a province"),
            ("coarser", "coarser"),
            ("unrecorded", "with no precision recorded"),
        )
        if bands.get(k)
    ]
    return (
        f". Of the {total} within 50 km, {', '.join(parts)} (UCDP's location precision): "
        f"{coarse / total:.0%} are known only to a district, a province or coarser, and are "
        "counted at that unit's point"
    )


def _tiles(names: Sequence[str]) -> str:
    return ("tiles " if len(names) > 1 else "tile ") + ", ".join(names)


def worldcover_unread(inp: RiskInputs) -> str | None:
    """What WorldCover could not give the register, or None when every tile was read or is
    open sea."""
    if not inp.worldcover_unread:
        return None
    return f"WorldCover {_tiles(inp.worldcover_unread)} could not be read"


def worldcover_sea(inp: RiskInputs) -> str:
    """The tiles of the window that are open sea, said apart from a tile that could not be
    read: ESA publishes no WorldCover tile where there is no land."""
    if not inp.worldcover_sea:
        return ""
    return f"; {_tiles(inp.worldcover_sea)} open sea (ESA publishes no WorldCover tile there)"


def spatial_rows(inp: RiskInputs, p: Mapping[str, Any]) -> list[RiskRow]:
    rows: list[RiskRow] = []
    near, far = float(p["protected_near_km"]), float(p["protected_far_km"])
    pa = sorted(inp.protected, key=lambda r: float(r.get("distance_km", 1e9)))
    first = pa[0] if pa else None
    d = float(first["distance_km"]) if first else None
    inside = bool(first and (first.get("plot_inside") or first.get("network_inside") or d == 0.0))
    if d is None:
        band, level = "none within 5 km", "low"
    elif inside:
        band, level = "inside", "high"
    elif d <= near:
        band, level = f"within {near:g} km", "medium"
    elif d <= far:
        band, level = f"within {far:g} km", "low"
    else:
        band, level = "beyond", "low"
    name = str(first.get("name") or "unnamed") if first else None
    rows.append(
        RiskRow(
            id="protected_area",
            category="spatial",
            item="Protected area or key biodiversity area",
            level=level,
            evidence=(
                f"{name}: {band} ({d:.2f} km from the site)"
                if first and d is not None
                else "no protected area within 5 km"
            )
            + ". Checked against OpenStreetMap only, which misses some reserves and all Key "
            "Biodiversity Areas (WDPA and KBAs are keyed paths).",
            sources=list(inp.protected_sources),
            affects=["block5 siting", "block7 routing", "PS6"],
            standards=["PS6"] if level in ("high", "medium") else [],
            field_check="Ask the district environment office whether the site or the route "
            "touches a protected area, a community forest or a key biodiversity area",
            value_tag="proxy",
            measure={"distance_km": d, "band": band, "name": name},
            threshold=f"inside high, within {near:g} km medium, within {far:g} km low",
        )
    )
    wet_m = float(inp.network_wetland_m)
    wet_plot = inp.plot_class in (90, 95)
    near_w = inp.wetland_near_m
    lim = float(p["wetland_near_m"])
    # a tile that could not be read leaves WorldCover's readings unknown, never safe
    unread = worldcover_unread(inp)
    level = (
        "not_assessed"
        if unread
        else _lvl(wet_plot or wet_m > 0, near_w is not None and near_w <= lim)
    )
    plot_in = (
        f"plot in WorldCover class {inp.plot_class}"
        if inp.plot_class is not None
        else "plot outside WorldCover's tiles"
    )
    rows.append(
        RiskRow(
            id="wetland",
            category="spatial",
            item="Wetland or mangrove",
            level=level,
            evidence=f"{unread}: wetland and mangrove not assessed"
            if unread
            else f"{plot_in}; {wet_m:,.0f} m of the network in herbaceous wetland or mangrove"
            + (
                f"; nearest wetland cell {near_w:,.0f} m from the plot"
                if near_w is not None
                else ""
            )
            + worldcover_sea(inp),
            sources=list(inp.worldcover_sources),
            affects=["block5", "block7", "PS6"],
            standards=["PS6"] if level in ("high", "medium") else [],
            field_check="Walk the plot and the route in the rainy season: standing water, "
            "reeds or mangrove",
            value_tag=None if unread else "proxy",
            measure={"network_wetland_m": wet_m, "plot_class": inp.plot_class, "nearest_m": near_w},
            threshold=f"crossing high, within {lim:,.0f} m medium",
        )
    )
    if inp.flood_available:
        depth = float(inp.plot_flood_m or 0.0)
        share = max(float(inp.network_flood_share or 0.0), 0.0)
        level = _lvl(
            depth > float(p["flood_depth_high_m"]),
            depth > 0 or share >= float(p["flood_share_medium"]),
        )
        rows.append(
            RiskRow(
                id="flood",
                category="spatial",
                item="Flood",
                level=level,
                evidence=f"100-year flood depth at the plot {depth:.2f} m; {_pct(share)} of the "
                "network in the 100-year extent (JRC, about 1 km cells)",
                sources=list(inp.flood_sources),
                affects=[
                    "block5 (move the plot)",
                    "block8 (elevation and drainage)",
                    "block9 (insurance)",
                ],
                standards=["PS4"] if level != "low" else [],
                field_check="Ask the chief and the elders where the water reached in the worst "
                "flood they remember; look for flood marks at the plot",
                value_tag="proxy",
                measure={"plot_depth_m": depth, "network_share": share},
                threshold=f"depth above {float(p['flood_depth_high_m']):g} m high, any depth "
                f"or {float(p['flood_share_medium']):.0%} of the network medium",
            )
        )
        road = inp.road_flood_share
        # no road to read is no reading, never a safe one
        no_roads = (
            None
            if road is not None
            else "block 2's roads layer could not be read"
            if not inp.roads_read
            else "no road is mapped around the site in OpenStreetMap"
        )
        rows.append(
            RiskRow(
                id="access",
                category="spatial",
                item="Access in the rainy season",
                level="not_assessed"
                if no_roads
                else _lvl(False, road is not None and road >= float(p["flood_share_medium"])),
                evidence=f"{no_roads}: the access in the rainy season is not assessed"
                if no_roads
                else f"{_pct(road)} of the site's road length in the 100-year flood extent",
                sources=list(inp.flood_sources),
                affects=["block8 (spares, transport contingency)", "block9 (O&M)", "block11"],
                field_check="Ask whether the road is cut in the rainy season, for how long, and "
                "how a technician would reach the site",
                value_tag=None if no_roads else "proxy",
                measure={"road_flood_share": road},
                threshold=f"{float(p['flood_share_medium']):.0%} of roads flooded medium",
            )
        )
    else:
        for rid, item in (("flood", "Flood"), ("access", "Access in the rainy season")):
            rows.append(
                RiskRow(
                    id=rid,
                    category="spatial",
                    item=item,
                    level="not_assessed",
                    evidence="the JRC flood mirror is not available for this country",
                    field_check="Ask where the water reached in the worst flood remembered, "
                    "and whether the road is cut in the rainy season",
                )
            )
    share = inp.network_tree_m / inp.network_m if inp.network_m > 0 else 0.0
    rows.append(
        RiskRow(
            id="tree_cover",
            category="spatial",
            item="Tree cover along the network",
            level="not_assessed"
            if unread
            else _lvl(False, share >= float(p["tree_share_medium"]), inp.network_tree_m > 0),
            evidence=f"{unread}: tree cover along the network not assessed"
            if unread
            else f"{inp.network_tree_m:,.0f} m of {inp.network_m:,.0f} m of network in "
            f"WorldCover tree cover ({share:.0%})" + worldcover_sea(inp),
            sources=list(inp.worldcover_sources),
            affects=["block8 (clearing line)", "block7 (routing penalty, if turned on)"],
            field_check="Walk the route: trees to clear, whose they are, and whether the "
            "owners agree",
            value_tag=None if unread else "proxy",
            measure={"tree_m": inp.network_tree_m, "network_m": inp.network_m, "share": share},
            threshold=f"{float(p['tree_share_medium']):.0%} of the network medium",
        )
    )
    if inp.cyclone_available and inp.cyclone_basis == MIXED:
        rows.append(
            RiskRow(
                id="cyclone",
                category="spatial",
                item="Cyclone",
                level="not_assessed",
                evidence="the IBTrACS mirror predates the winds kept by agency: each track point "
                "has one wind, the WMO agency's where reported, else the USA agencies' 1-minute "
                "wind, else La Réunion's, so a count would mix 1-minute and 10-minute means. "
                "It needs mirroring again (risks-ibtracs).",
                sources=list(inp.cyclone_sources),
                affects=["block8 (pole class, PV mounting)", "block9 (insurance)"],
                field_check="Ask which cyclones damaged the village, what fell, and how long "
                "the roads were cut",
                measure={"basis": MIXED},
            )
        )
    elif inp.cyclone_available:
        h, ts = int(inp.storms_hurricane), int(inp.storms_tropical)
        level = _lvl(
            h >= int(p["cyclone_high_storms"]),
            h >= int(p["cyclone_medium_storms"]) or ts >= int(p["cyclone_medium_ts"]),
        )
        if inp.cyclone_incomplete and inp.cyclone_max_kt is None:
            level = "not_assessed"
        one = inp.cyclone_max_1min_kt
        rows.append(
            RiskRow(
                id="cyclone",
                category="spatial",
                item="Cyclone",
                level=level,
                evidence=f"since {int(p['cyclone_since'])}, {h} storms at hurricane force "
                f"({float(p['cyclone_hurricane_kt']):g} kt) and {ts} at tropical-storm force "
                f"({float(p['cyclone_storm_kt']):g} kt) passed within "
                f"{float(p['cyclone_radius_km']):g} km, on a 10-minute mean wind (the WMO "
                "agency's when reunion, else La Réunion's); spur tracks excluded"
                + (f", the strongest {inp.cyclone_max_kt:.0f} kt" if inp.cyclone_max_kt else "")
                + (f" ({', '.join(list(inp.cyclone_names)[:4])})" if inp.cyclone_names else "")
                + (
                    f". The USA agencies' wind, a 1-minute mean, peaks at {one:.0f} kt and is "
                    "not counted"
                    if one is not None
                    else ""
                )
                + (
                    f"; {inp.cyclone_only_1min} storms at tropical-storm force with only a "
                    "1-minute wind are not counted"
                    if inp.cyclone_only_1min
                    else ""
                )
                + (
                    f"; incomplete: {inp.cyclone_incomplete} storms have no 10-minute wind"
                    if inp.cyclone_incomplete
                    else ""
                )
                + (
                    f"; {inp.cyclone_provisional} storms include provisional tracks"
                    if inp.cyclone_provisional
                    else ""
                )
                + ". STORM's return-period winds are blocked here.",
                sources=list(inp.cyclone_sources),
                affects=["block8 (pole class, PV mounting)", "block9 (insurance)"],
                standards=["PS4"] if level == "high" else [],
                field_check="Ask which cyclones damaged the village, what fell, and how long "
                "the roads were cut",
                value_tag="proxy",
                measure={
                    "hurricane": h,
                    "tropical": ts,
                    "max_kt": inp.cyclone_max_kt,
                    "basis": TEN_MINUTE,
                    "max_1min_kt": one,
                    "only_1min": inp.cyclone_only_1min,
                    "incomplete": inp.cyclone_incomplete,
                    "provisional": inp.cyclone_provisional,
                },
                threshold=f"{int(p['cyclone_high_storms'])} hurricane-force high, "
                f"{int(p['cyclone_medium_storms'])} or {int(p['cyclone_medium_ts'])} tropical "
                "storms medium, on the 10-minute mean wind",
            )
        )
    else:
        rows.append(
            RiskRow(
                id="cyclone",
                category="spatial",
                item="Cyclone",
                level="not_assessed",
                evidence="the IBTrACS mirror is not available for this country",
                field_check="Ask which cyclones damaged the village and what fell",
            )
        )
    rows.append(
        RiskRow(
            id="drought",
            category="spatial",
            item="Drought",
            level="not_assessed",
            evidence="SPEI's data host (digital.csic.es) is blocked from the build environment "
            "and the JRC Global Drought Observatory has no per-site download path wired yet",
            affects=["block4 (irrigation candidates)"],
            field_check="Ask about the last drought: which years, which crops failed, whether "
            "wells dried",
        )
    )
    rows.append(
        RiskRow(
            id="seismic",
            category="spatial",
            item="Seismic",
            level="not_assessed",
            evidence="GSHAP's host (gmo.gfz-potsdam.de) is blocked from the build environment",
            affects=["block8 (power-house civil line)"],
            field_check="Ask the district whether earthquakes are felt here (the Rift's "
            "southern arm runs through central Mozambique)",
        )
    )
    if inp.conflict_available:
        e10, e25, e50 = (int(inp.events.get(k, 0)) for k in (10, 25, 50))
        level = _lvl(
            e25 >= int(p["conflict_high_events_25km"]),
            e50 >= int(p["conflict_medium_events_50km"]),
        )
        win = inp.conflict_window
        prec = {r: dict(inp.events_by_precision.get(r) or {}) for r in (25, 50)}
        coarse = {r: sum(prec[r].get(k, 0) for k in COARSE) for r in (25, 50)}
        rows.append(
            RiskRow(
                id="security",
                category="spatial",
                item="Security",
                level=level,
                evidence=f"UCDP GED events within 10, 25 and 50 km: {e10}, {e25}, {e50}, "
                f"{inp.deaths_50km} deaths within 50 km"
                + (f", {win[0]} to {win[1]}" if win else "")
                + (_precision_text(prec[50], e50) if inp.events_by_precision else "")
                + ". ACLED would add protests and riots with a key.",
                sources=list(inp.conflict_sources),
                affects=[
                    "block8 (guard line)",
                    "block9 (payment rate, risk premium)",
                    "block11 (travel plan)",
                ],
                standards=["PS4"] if level != "low" else [],
                field_check="Ask the district administrator and the police about incidents, "
                "and plan the visit with them",
                value_tag="proxy",
                measure={
                    "events_10": e10,
                    "events_25": e25,
                    "events_50": e50,
                    "deaths_50": inp.deaths_50km,
                    "precision_25": prec[25],
                    "precision_50": prec[50],
                    "coarse_share_25": coarse[25] / e25 if e25 else None,
                    "coarse_share_50": coarse[50] / e50 if e50 else None,
                },
                threshold=f"{int(p['conflict_high_events_25km'])} events within 25 km high, "
                f"{int(p['conflict_medium_events_50km'])} within 50 km medium",
            )
        )
    else:
        rows.append(
            RiskRow(
                id="security",
                category="spatial",
                item="Security",
                level="not_assessed",
                evidence="UCDP event data are unavailable; local conflict risk is not assessed",
                sources=list(inp.conflict_sources),
                affects=["block8 (guard line)", "block9"],
                field_check="Ask the district administrator and the police about incidents",
            )
        )
    slope = inp.plot_slope_pct
    road = inp.plot_road_m
    # no mapped road within the 5 km search: the access is not priced, a high risk
    no_road = road is None and bool(inp.plot_access_note)
    level = _lvl(
        (slope is not None and slope > float(p["slope_high_pct"])) or no_road,
        (slope is not None and slope > float(p["slope_medium_pct"]))
        or (road is not None and road > float(p["road_far_m"])),
    )
    rows.append(
        RiskRow(
            id="slope_access",
            category="spatial",
            item="Slope and access to the plot",
            level=level,
            evidence=(f"plot slope {slope:.1f}%" if slope is not None else "plot slope n/a")
            + (
                f", {road:,.0f} m to the nearest mapped road (block 5)"
                if road is not None
                else f", {inp.plot_access_note}"
                if no_road
                else ", road distance n/a"
            ),
            affects=["block5", "block8 (transport, last leg)"],
            field_check="Can a truck with the batteries and the panels reach the plot?",
            value_tag="proxy",
            measure={"slope_pct": slope, "road_m": road},
            threshold=f"slope above {float(p['slope_high_pct']):g}% or no mapped road within "
            f"5 km high, above {float(p['slope_medium_pct']):g}% or road beyond "
            f"{float(p['road_far_m']):g} m medium",
        )
    )
    hn = float(p["heritage_near_m"])
    close = [h for h in inp.heritage if float(h.get("distance_m", 1e9)) <= hn]
    rows.append(
        RiskRow(
            id="heritage",
            category="spatial",
            item="Heritage and worship",
            level="medium" if close else "low",
            evidence=(
                "; ".join(
                    f"{h.get('name') or h.get('kind')} ({h.get('kind')}, {float(h['distance_m']):.0f} m)"
                    for h in close[:5]
                )
                if close
                else f"no mapped historic, religious or burial site within {hn:g} m of the plot "
                "or the network (Overture places and land use, from OSM)"
            ),
            sources=list(inp.heritage_sources),
            affects=["block5", "block7", "PS8"],
            standards=["PS8"] if close else [],
            field_check="Ask the chief about graves, sacred trees and places of worship near "
            "the plot and the route",
            value_tag="proxy",
            measure={"within": len(close)},
            threshold=f"any within {hn:g} m medium",
        )
    )
    near_km = float(p["grid_near_km"])
    layer = (
        f"the national grid-lines layer ({', '.join(inp.grid_sources)})"
        if inp.grid_sources
        else "the national grid-lines layer"
    )
    gk = inp.grid_km
    rows.append(
        RiskRow(
            id="grid_arrival",
            category="spatial",
            item="Grid arrival",
            # no distance from block 1 is not assessed, never low
            level="not_assessed" if gk is None else ("medium" if gk < near_km else "low"),
            evidence=(
                "block 1 has no distance to a mapped grid connection point (an MV line or "
                f"substation mapped in OpenStreetMap, from {layer})"
                if gk is None
                else f"block 1's mapped grid connection point (the nearest MV line or "
                f"substation mapped in OpenStreetMap, from {layer}) {gk:.1f} km from the site's "
                "nearest edge"
            )
            + (f"; {inp.grid_note}" if inp.grid_note else "")
            + f". The {near_km:g} km is a placeholder screening distance with no legal basis.",
            sources=list(inp.grid_sources),
            affects=["block9 (grid-arrival scenario)"],
            field_check="Ask the utility's district office whether and when the grid is coming",
            value_tag=None if gk is None else "proxy",
            measure={"grid_km": gk},
            threshold=f"nearer than {near_km:g} km medium (placeholder screening distance)",
        )
    )
    rows.append(minigrid_row(inp))
    return rows


MINIGRID_NO_LIST = (
    "Mini-grid overlap not assessed: no verified inventory and service-area coverage for this "
    "country and date. Nearby projects may exist."
)
MINIGRID_PARTIAL = "No match in the available dated list; coverage incomplete"
MINIGRID_FAILED = "Assessment unavailable because the source could not be retrieved"
MINIGRID_STATUS = {
    "existing": "existing",
    "under_development": "under development",
    "planned": "planned",
}


def minigrid_row(inp: RiskInputs) -> RiskRow:
    """An overlap with a listed system's service area, or its mapped point inside the site where the
    list draws no area for it, is a referral ("review"), never a severity; the point distance is
    context; no overlap is not clearance."""
    km, cov = inp.minigrid_km, inp.minigrid_coverage
    overlap = bool(inp.minigrid_overlap) or inp.minigrid_inside
    listed = cov in ("areas", "points") and km is not None
    status = MINIGRID_STATUS.get(str(inp.minigrid_status)) or "status unknown"
    who = (
        f"{inp.minigrid_name or 'an unnamed mini-grid'} ({status}, {inp.minigrid_source_note})"
        if listed
        else ""
    )
    context = (
        f"The nearest listed system, {who}, is {km:.1f} km from the site's edge (point "
        "distance, context only)."
        if listed and km is not None
        else ""
    )
    if cov == "failed":
        level, evidence = (
            "not_assessed",
            MINIGRID_FAILED + (f" ({inp.minigrid_note})." if inp.minigrid_note else "."),
        )
    elif not listed:
        level, evidence = "not_assessed", MINIGRID_NO_LIST
    elif overlap:
        how = (
            "its service area overlaps the site's customer area"
            if inp.minigrid_overlap
            else "its mapped point lies inside the site's customer area (the list draws no "
            "service area for it)"
        )
        level = "review"
        evidence = f"Review: {who}: {how}. A referral for a person to check, not a severity." + (
            f" It is {km:.1f} km from the site's edge." if km is not None and km > 0 else ""
        )
    else:
        level, evidence = "not_assessed", f"{MINIGRID_PARTIAL}. {context}"
    operator = f" ({inp.minigrid_operator})" if inp.minigrid_operator else ""
    field_check = (
        "Ask locally whether any mini-grid serves or plans to serve the site"
        + ("; the list could not be read" if cov == "failed" else "")
        if not listed
        else f"Visit the mini-grid operator{operator} and ask whether it serves these "
        "households or holds a licence, concession or registered area that covers them"
        if level == "review"
        else "Ask locally and at the regulator whether any mini-grid serves, is licensed for "
        "or plans to serve the site: the list is incomplete"
    )
    return RiskRow(
        id="existing_minigrid",
        category="spatial",
        item="Existing mini-grid",
        level=level,
        evidence=evidence,
        sources=list(inp.minigrid_sources),
        affects=["block11"],
        field_check=field_check,
        measure={
            "minigrid_km": km if listed else None,
            "overlap": inp.minigrid_overlap,
            "inside": inp.minigrid_inside,
        },
        value_tag="proxy" if listed else None,
        threshold="an overlap with a listed service area, or a listed point inside the site "
        "where the list draws no area, is review; the distance is context only",
    )


def non_technical_rows(inp: RiskInputs, p: Mapping[str, Any]) -> list[RiskRow]:
    rows: list[RiskRow] = []
    model = (inp.operating_model or "").lower()
    rows.append(
        RiskRow(
            id="theft",
            category="non_technical",
            item="Theft of cable and equipment",
            level="high" if inp.underground else "medium",
            evidence=("underground network" if inp.underground else "overhead network")
            + "; the plot's fencing is a cost line, its effect unknown until the site visit "
            "(AMDA; Peterschmidt 2026)",
            affects=["block8 (fencing, guard)", "block9"],
            standards=["PS4"],
            field_check="Ask what has been stolen in the village before (solar panels, "
            "batteries, cable) and who guards community assets",
            value_tag="default",
        )
    )
    rows.append(
        RiskRow(
            id="mismanagement",
            category="non_technical",
            item="Mismanagement",
            level="medium" if model in ("community", "public", "") else "low",
            evidence=f"the leading operating model is {model or 'not set'}; community and "
            "public models carry weaker governance in the preset (AMDA)",
            affects=["block9"],
            field_check="Who would run it, who keeps the accounts, who answers when it breaks?",
            value_tag="default",
        )
    )
    pr = inp.payment_rate
    rows.append(
        RiskRow(
            id="payment",
            category="non_technical",
            item="Low payment",
            level=_lvl(
                pr is not None and pr < float(p["payment_very_low"]),
                pr is not None and pr < float(p["payment_low"]),
            ),
            evidence=f"block 9's payment rate {_pct(pr)}",
            affects=["block9"],
            field_check="Ask mobile-money agents and shops how people pay for airtime and "
            "goods, and how often they default",
            value_tag="default",
            measure={"payment_rate": pr},
            threshold=f"under {float(p['payment_very_low']):.0%} high, under {float(p['payment_low']):.0%} medium",
        )
    )
    rows.append(
        RiskRow(
            id="tariff_cap",
            category="non_technical",
            item="Tariff-cap breach",
            level="high" if inp.cap_breach else "low",
            evidence="block 9's cost-reflective tariff "
            + ("breaches" if inp.cap_breach else "does not breach")
            + " the regulated cap",
            affects=["block9"],
            field_check="Ask the regulator how a tariff above the cap would be approved",
            value_tag="proxy",
        )
    )
    ds = inp.diesel_share
    rows.append(
        RiskRow(
            id="fuel",
            category="non_technical",
            item="Fuel-price exposure",
            level=_lvl(
                ds is not None and ds >= float(p["diesel_share_high"]),
                ds is not None and ds >= float(p["diesel_share_medium"]),
            ),
            evidence=f"{_pct(ds)} of the energy from the diesel generator (block 6)",
            affects=["block9"],
            standards=["PS3"],
            field_check="Price diesel at the nearest pump and ask how often it runs out",
            value_tag="proxy",
            measure={"diesel_share": ds},
        )
    )
    im = inp.imported_share
    rows.append(
        RiskRow(
            id="currency",
            category="non_technical",
            item="Currency exposure",
            level=_lvl(
                im is not None and im >= float(p["imported_share_high"]),
                im is not None and im >= float(p["imported_share_medium"]),
            ),
            evidence=f"{_pct(im)} of the capital cost imported (block 8's lines bought abroad)",
            affects=["block9"],
            field_check="Ask local suppliers which parts they stock and in which currency "
            "they price them",
            value_tag="default",
            measure={"imported_share": im},
        )
    )
    reg = inp.regulation
    rows.append(
        RiskRow(
            id="regulatory",
            category="non_technical",
            item="Regulation",
            level="medium" if reg == "no" else ("low" if reg == "yes" else "medium"),
            evidence=(
                f"gazetted mini-grid regulation: {inp.regulation_source}"
                if reg == "yes"
                else "no gazetted mini-grid regulation in the register"
                if reg == "no"
                else "the register has no row for this country"
            ),
            affects=["block9", "block6 (licence)"],
            field_check="Meet the regulator: which licence, how long, what it costs",
            value_tag="default",
        )
    )
    for rid, item, check, std in (
        (
            "land_tenure",
            "Land tenure at the plot",
            "Whose land is the plot, under what title or customary right, and will they sign?",
            "PS5",
        ),
        (
            "community_acceptance",
            "Community acceptance",
            "Hold the community meeting: does the village want it, on these terms?",
            "PS1",
        ),
    ):
        rows.append(
            RiskRow(
                id=rid,
                category="non_technical",
                item=item,
                level="field",
                evidence="no desk source",
                affects=["block5", "block11"],
                standards=[std],
                field_check=check,
            )
        )
    return rows


# ------------------------------------------------------------------ the screen

PS_TEXT = {
    "PS1": "Assessment and management of environmental and social risks",
    "PS2": "Labour and working conditions",
    "PS3": "Resource efficiency and pollution prevention",
    "PS4": "Community health, safety and security",
    "PS5": "Land acquisition and involuntary resettlement",
    "PS6": "Biodiversity conservation and living natural resources",
    "PS8": "Cultural heritage",
}
# the World Bank ESF standard and the AfDB ISS operational safeguard each PS maps onto
PS_TO = {
    "PS1": ("ESS1", "OS1"),
    "PS2": ("ESS2", "OS5"),
    "PS3": ("ESS3", "OS4"),
    "PS4": ("ESS4", "OS1"),
    "PS5": ("ESS5", "OS2"),
    "PS6": ("ESS6", "OS3"),
    "PS8": ("ESS8", "OS1"),
}
MITIGATIONS = {
    "PS1": "An environmental and social management plan scaled to the site, with a named "
    "person responsible and a grievance channel the community knows how to use.",
    "PS2": "Written contracts, safety gear and training for the construction crew; no "
    "child labour; local hiring where the skills exist.",
    "PS3": "Battery take-back with the supplier; bunded storage for diesel and lubricants; "
    "spill kit at the power house.",
    "PS4": "Fencing and signage at the power house; poles and drops at safe clearances; "
    "community briefing on electrical safety.",
    "PS5": "A land agreement with the owner or the community, witnessed by the chief and "
    "the district, before any works; no physical displacement.",
    "PS6": "Route and siting that avoid the protected or wetland area; no clearing inside "
    "it; a biodiversity check by the district environment office.",
    "PS8": "A chance-finds procedure; graves and sacred sites avoided, agreed with the chief.",
}
DOCUMENTS = {
    "ifc": [
        "IFC Sustainability Policy (2012), para. 40 (categories A, B, C)",
        "IFC Performance Standards 1 to 8 and their Guidance Notes (2012)",
        "WBG Environmental, Health and Safety General Guidelines (2007)",
    ],
    "wb": [
        "World Bank Environmental and Social Framework (2016), ESS1 to ESS10",
        "Bank Directive on Environmental and Social Risk Classification (2016, rev. 2021)",
    ],
    "afdb": [
        "AfDB Integrated Safeguards System (2023), Operational Safeguards 1 to 10 and the "
        "category definitions (checked at build: categories 1 to 3 for investment projects)",
    ],
}
DISCLAIMER = (
    "An indicative desk screening from open data, not a determination. The category is the "
    "lender's or the authority's to set, after a site visit and the documents the framework "
    "requires. The screen never suggests a framework's highest category: a mini-grid of this "
    "size does not reach it, and the tool cannot rule it out from the desk either."
)


def screen(rows: Sequence[RiskRow], eia: Mapping[str, Any]) -> Screen:
    flagged = [r for r in rows if r.level in ("high", "medium")]
    touched = {"PS1", "PS2", "PS3", "PS4"}  # always: assessment, workforce, batteries, safety
    for r in rows:
        if r.level in ("high", "medium", "field"):
            touched |= set(r.standards)
    beyond = {s for r in flagged for s in r.standards} - {"PS1", "PS2", "PS3", "PS4"}
    high_beyond = any(
        r.level == "high" and set(r.standards) - {"PS1", "PS2", "PS3", "PS4"} for r in rows
    )
    level: Literal["low", "medium", "high"] = (
        "high"
        if high_beyond
        else "medium"
        if beyond or any(r.level == "high" for r in rows)
        else "low"
    )
    reasons = [
        f"{r.item}: {r.level} ({', '.join(r.standards)})" for r in flagged if r.standards
    ] or ["nothing beyond PS1 to PS4 is flagged above low"]
    nat_scale = [s.strip() for s in str(eia.get("categories") or "").split(",") if s.strip()]
    if nat_scale:
        top = nat_scale[0]
        allowed = nat_scale[1:] or nat_scale
        med = min(1, len(allowed) - 1) if len(allowed) > 2 else 0
        nat = {"high": allowed[0], "medium": allowed[med], "low": allowed[-1]}[level]
    else:
        top, nat = "", "no national scale in the register"
    frameworks = {
        "ifc": Framework(
            framework="IFC Performance Standards",
            category="B" if level != "low" else "C",
            top_category="A",
            scale=["A", "B", "C"],
            reasons=reasons,
            documents=DOCUMENTS["ifc"],
        ),
        "wb": Framework(
            framework="World Bank ESF",
            category={"high": "Substantial", "medium": "Moderate", "low": "Low"}[level],
            top_category="High",
            scale=["High", "Substantial", "Moderate", "Low"],
            reasons=[r.replace("PS", "PS ") for r in reasons],
            documents=DOCUMENTS["wb"],
        ),
        "afdb": Framework(
            framework="AfDB Integrated Safeguards System",
            category="Category 2" if level != "low" else "Category 3",
            top_category="Category 1",
            scale=["Category 1", "Category 2", "Category 3"],
            reasons=reasons,
            documents=DOCUMENTS["afdb"],
        ),
        "national": Framework(
            framework=str(eia.get("framework") or "National EIA law"),
            category=nat,
            top_category=top,
            scale=nat_scale,
            reasons=reasons,
            documents=[str(eia.get("source") or "the country register has no EIA source")],
        ),
    }
    standards = [
        {
            "ps": ps,
            "title": PS_TEXT[ps],
            "wb": PS_TO[ps][0],
            "afdb": PS_TO[ps][1],
            "why": ", ".join(
                r.item for r in rows if ps in r.standards and r.level in ("high", "medium", "field")
            )
            or {
                "PS1": "always",
                "PS2": "the construction workforce",
                "PS3": "batteries and diesel storage",
                "PS4": "the network and the power house",
            }.get(ps, ""),
        }
        for ps in sorted(touched)
    ]
    return Screen(
        level=level,
        standards=standards,
        frameworks=frameworks,
        mitigations={ps: MITIGATIONS[ps] for ps in sorted(touched)},
        disclaimer=DISCLAIMER,
    )


def build_register(inp: RiskInputs) -> RiskRegister:
    p_in = resolve(PARAMS, inp.assumptions, "block10")
    p = values(p_in)
    rows = spatial_rows(inp, p) + non_technical_rows(inp, p)
    closed = set(inp.closed)
    for r in rows:
        # land tenure and acceptance always go to the field
        r.send_to_field = r.id not in closed or r.level == "field"
    rows.sort(key=lambda r: (ORDER[r.level], r.category, r.id))
    by = {r.id: r for r in rows}
    lines: list[dict[str, Any]] = []
    tree = by.get("tree_cover")
    if tree and float(tree.measure.get("tree_m") or 0) > 0:
        m = float(tree.measure["tree_m"])
        lines.append(
            {
                "line": "clearing",
                "item": "Vegetation clearing along the network",
                "quantity": round(m, 1),
                "unit": "m",
                "usd": round(m * float(p["clearing_usd_per_m"]), 2),
                "tag": "default",
                "from": "tree_cover",
            }
        )
    cyc = by.get("cyclone")
    if cyc and cyc.level in ("medium", "high") and inp.pole_mount_usd > 0:
        lines.append(
            {
                "line": "pole_class_uplift",
                "item": "Pole class and PV mounting uplift for the cyclone zone",
                "quantity": float(p["pole_uplift_share"]),
                "unit": "share of the pole and mounting lines",
                "usd": round(inp.pole_mount_usd * float(p["pole_uplift_share"]), 2),
                "tag": "default",
                "from": "cyclone",
            }
        )
    sec = by.get("security")
    if sec and sec.level in ("medium", "high"):
        lines.append(
            {
                "line": "guard",
                "item": "Night guard at the power house",
                "quantity": 12,
                "unit": "months a year",
                "usd": round(12 * float(p["guard_usd_month"]), 2),
                "tag": "default",
                "from": "security",
                "opex": True,
            }
        )
    fl = by.get("flood")
    if fl and fl.level in ("medium", "high") and float(fl.measure.get("plot_depth_m") or 0) > 0:
        lines.append(
            {
                "line": "drainage",
                "item": "Raising and draining the plot",
                "quantity": 1,
                "unit": "site",
                "usd": float(p["drainage_usd"]),
                "tag": "default",
                "from": "flood",
            }
        )
    params9 = {
        "security_level": sec.level if sec else None,
        "fuel_exposure": by["fuel"].level,
        "currency_exposure": by["currency"].level,
        "payment_level": by["payment"].level,
    }
    notes = [
        "the lines for block 8 and the parameters for block 9 are proposed here, not yet "
        "applied to the run",
    ]
    return RiskRegister(
        site_id=inp.site_id,
        rows=rows,
        screen=screen(rows, inp.eia),
        block8_lines=lines,
        block9_params=params9,
        notes=notes,
        parameters={k: v.as_value().model_dump(mode="json") for k, v in p_in.items()},
    )
