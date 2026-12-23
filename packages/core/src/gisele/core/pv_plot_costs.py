"""Comparable plot-dependent USD2025 costs, with exact catalogue-row provenance.

This is a siting estimate, not the full plant EPC cost. All candidates supply the same target. The
connection's cable and its MV transformers are sized for the village's design peak, the highest over
the years.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from gisele.core.block7.catalogue import (
    STEP_UP_3PH_KVA,
    TX_3PH_KVA,
    family,
    smallest_breaker,
    smallest_conductor,
    smallest_rating,
)
from gisele.core.block7.engine import DesignParams
from gisele.core.block7.network import PARAMS as BLOCK7
from gisele.core.block7.pricing import cost_of, pole_unit, transformer_cost

ASSUMPTIONS = {
    "tree_removal_usd_per_crown": 25,
    "canopy_handling_usd_per_m2": 0.5,
    "earthworks_usd_per_m3": 5,
    "land_lease_years": 20,
    "land_discount_rate": 0.08,
    "hand_2m_penalty_usd": 10000,
    "hand_penalty_ends_m": 5,
}


# The LV line, sized by Block 7's conductor rule on the village's design peak (pv-siting/6;
# inverters and genset sit on the plot, so the line carries what the village draws, at most its peak
# over the years, never the plant's installed capacity). Block 7 sizes a feeder from its head
# current (block7/engine.py `_breakers` and `_upgrade`): the head breaker is the smallest of its
# ratings above the current times the breaker margin, the starting conductor the smallest of Block
# 7's family rated for the breaker over the conductor margin, then one size up while the line is
# loaded over the thermal limit or the drop passes Block 7's LV limit; MV when none passes. Every
# value is Block 7's own, so Network and PV layout agree.
_DESIGN = DesignParams()


@dataclass(frozen=True)
class LvSizing:
    power_factor: float
    lv_kv: float
    thermal_limit: float
    v_min_pu: float
    lv_voltage_tolerance: float
    breaker_margin: float
    conductor_margin: float
    pole_span_m: float
    mode: str

    @property
    def drop_limit(self) -> float:
        """Block 7's LV limit: its planning limit, or the supply tolerance where tighter
        (block7/network.py, DesignParams v_min_pu)."""
        return 1.0 - max(self.v_min_pu, 1.0 - self.lv_voltage_tolerance)


LV_SIZING = LvSizing(
    power_factor=float(BLOCK7["power_factor"].value),
    lv_kv=float(BLOCK7["lv_kv"].value),
    thermal_limit=float(BLOCK7["thermal_limit"].value),
    v_min_pu=float(BLOCK7["v_min_pu"].value),
    lv_voltage_tolerance=float(BLOCK7["lv_voltage_tolerance"].value),
    breaker_margin=float(_DESIGN.breaker_margin),
    conductor_margin=float(_DESIGN.conductor_margin),
    pole_span_m=float(BLOCK7["pole_span_m"].value),
    mode=str(BLOCK7["mode"].value),
)
LV_SIZING_SOURCE = (
    "gisele.core.block7.network.PARAMS: power_factor 0.9 (placeholder), lv_kv 0.4 kV, "
    "thermal_limit 0.8 of rating, v_min_pu 0.94 (ESMAP 2000 TP007, the 6% LV drop) against "
    "lv_voltage_tolerance 0.10 (the tighter governs), pole_span_m 45 m; "
    "gisele.core.block7.engine.DesignParams: breaker_margin 1.09 and conductor_margin 0.91 (the "
    "ported engine's CF1 and breaker to conductor ratio); breakers and conductors "
    "gisele.core.block7.catalogue (BREAKERS; IEC 60228 Al R at 20 C; typical X and ratings)"
)


def lv_check(
    load_kw: float, length_m: float, rows: dict[str, Any], mode: str | None = None
) -> dict[str, Any]:
    """Block 7's conductor rule for a line carrying the village's peak `load_kw`: the head
    breaker, the smallest priced conductor of Block 7's family for it, then the next size up
    until the line is within Block 7's thermal limit and its LV drop limit at this length."""
    if not math.isfinite(load_kw) or not math.isfinite(length_m) or load_kw <= 0 or length_m < 0:
        raise ValueError("Positive power and nonnegative distance required")
    s = LV_SIZING
    mode = mode or s.mode
    fam = tuple(c for c in family(mode) if c.cost_id in rows)
    if not fam:
        raise ValueError(f"No priced LV conductor for the {mode} mode")
    pf = s.power_factor
    volts = s.lv_kv * 1000
    limit = s.drop_limit
    current = load_kw * 1000 / (math.sqrt(3) * volts * pf)
    breaker = smallest_breaker(current * s.breaker_margin)
    start = None if breaker is None else smallest_conductor(fam, breaker / s.conductor_margin)

    def impedance(c: Any) -> float:
        return float(c.r_ohm_km + c.x_ohm_km * math.tan(math.acos(pf)))

    def drop_pct(c: Any) -> float:
        return 100 * load_kw * impedance(c) * length_m / volts**2

    tried = []
    chosen = None
    for c in fam[start:] if start is not None else ():
        loading = current / c.i_max_a
        tried.append(
            {
                "conductor": c.name,
                "ampacity_a": c.i_max_a,
                "loading": loading,
                "voltage_drop_pct": drop_pct(c),
            }
        )
        if loading <= s.thermal_limit + 1e-9 and drop_pct(c) <= limit * 100 + 1e-9:
            chosen = c
            break
    largest = fam[-1]
    thermal = start is not None and current / largest.i_max_a <= s.thermal_limit + 1e-9
    reach = limit * volts**2 / (load_kw * 1000 * impedance(largest)) * 1000
    shown = chosen or largest
    return {
        "load_kw": load_kw,
        "mode": mode,
        "conductor": shown.name,
        "cost_id": shown.cost_id,
        "r_ohm_km": shown.r_ohm_km,
        "x_ohm_km": shown.x_ohm_km,
        "current_a": current,
        "breaker_a": breaker,
        "sizing_current_a": None if breaker is None else breaker / s.conductor_margin,
        "ampacity_a": shown.i_max_a,
        "thermal_pass": thermal,
        "thermal_limit": s.thermal_limit,
        "power_factor": pf,
        "line_voltage_v": volts,
        "drop_limit_pct": limit * 100,
        "voltage_drop_pct": drop_pct(shown),
        "sizes_tried": tried,
        "maximum_lv_distance_m": reach if thermal else 0,
        "voltage_only_distance_m": reach,
        "passes": chosen is not None,
        "source": LV_SIZING_SOURCE,
        "basis": "Block 7's conductor rule on the village's design peak: balanced three-phase "
        "400 V at Block 7's power factor, all of it carried the whole length. The head "
        "breaker is the smallest rating above the current x 1.09, the conductor the smallest "
        "rated for the breaker / 0.91, then the next size up until loaded within 80% and "
        "dV/V = P_W * L_km * (R + X*tan(acos(PF))) / V_LL^2 is within Block 7's LV limit. "
        "Nominal 20 C resistance; hot conductor, installation derating, upstream drop and "
        "motor starting need detailed design.",
    }


def connection_cost(
    length_m: float,
    rows: dict[str, Any],
    *,
    load_kw: float,
    mode: str | None = None,
    lv: bool = True,
) -> dict[str, Any]:
    """The line priced LV on the conductor `lv_check` sizes for the village's design peak
    (`load_kw`), when it passes and `lv` is allowed, else MV with Block 7's two transformer
    ends sized for the same peak."""
    check = lv_check(load_kw, length_m, rows, mode)
    labour = 1 + rows["installation_labour"]["rate"] / 100
    if check["passes"] and lv:
        # the cable with its installation labour, and the route works as Block 7 prices a
        # metre of LV route: an overhead pole and its hardware every pole span, or a trench
        costs = {k: float(r["rate"]) for k, r in rows.items()}
        if check["mode"] == "overhead":
            per_pole = 1 / LV_SIZING.pole_span_m
            route = {"pole_wood_9m": length_m * per_pole, "pole_hardware": length_m * per_pole}
            route_usd = length_m * pole_unit(costs) / LV_SIZING.pole_span_m
        else:
            route = {"trenching": length_m}
            route_usd = length_m * cost_of(costs, "trenching")
        quantities = {check["cost_id"]: length_m, **route}
        return {
            "voltage": "LV 0.4 kV",
            "length_m": length_m,
            "lv_check": check,
            "conductor": check["conductor"],
            "line_usd": length_m * rows[check["cost_id"]]["rate"] * labour + route_usd,
            "transformers_usd": 0.0,
            "transformer_kva_each": 0,
            "transformer_count": 0,
            "quantities": quantities,
            "catalogue_ids": [*quantities, "installation_labour"],
        }
    # Block 7's rule for the two ends: Network's MV option and the PV plot show the same transformer
    # for the same load. The step-up at the power house from STEP_UP_3PH_KVA and the step-down at
    # the load from TX_3PH_KVA, each the smallest rating that carries the peak at Block 7's loading
    # limit and power factor, priced as Block 7 prices them (block7/mv.py comparison_cost and
    # block7/pricing.py).
    pf = float(BLOCK7["power_factor"].value)
    limit = float(BLOCK7["transformer_loading_limit"].value)
    kva = load_kw / pf
    step_up = smallest_rating(kva, STEP_UP_3PH_KVA, limit)
    step_down = smallest_rating(kva, TX_3PH_KVA, limit)
    if step_up is None or step_down is None:
        raise ValueError("The peak exceeds Block 7's largest transformer ratings")
    costs = {key: float(row["rate"]) for key, row in rows.items()}
    step_up_usd = step_up * cost_of(costs, "step_up_transformer")
    step_down_usd = transformer_cost(step_down, costs)
    return {
        "voltage": "MV 11 kV with two transformer endpoints",
        "length_m": length_m,
        "lv_check": check,
        # the per-km line row carries its poles, insulators, labour and the smallest
        # conductor (block7/catalogue.py MV_ACSR, block7/pricing.py mv_line_cost)
        "conductor": "ACSR 25 Gopher, in the 11 kV line row",
        "line_usd": length_m / 1000 * rows["minigrid_mv_line_11kv"]["rate"],
        "transformers_usd": step_up_usd + step_down_usd,
        "transformer_kva_each": max(step_up, step_down),
        "transformer_count": 2,
        "transformers": {
            "load_kva": kva,
            "loading_limit": limit,
            "power_factor": pf,
            "step_up_kva": step_up,
            "step_up_usd": step_up_usd,
            "step_down_kva": step_down,
            "step_down_usd": step_down_usd,
            "rule": "Block 7: smallest rating carrying the peak at its loading limit "
            "(block7/catalogue.py smallest_rating, STEP_UP_3PH_KVA and TX_3PH_KVA; "
            "block7/network.py transformer_loading_limit and power_factor)",
        },
        "quantities": {
            "minigrid_mv_line_11kv": length_m / 1000,
            "step_up_transformer": step_up,
            "transformer": step_down,
            "transformer_fixed": 1,
        },
        "catalogue_ids": [
            "minigrid_mv_line_11kv",
            "step_up_transformer",
            "transformer",
            "transformer_fixed",
        ],
    }


def plot_cost(
    *,
    line_m: float | None = None,
    connection: dict[str, Any] | None = None,
    access_m: float,
    fence_m: float,
    area_m2: float,
    crop_m2: float,
    mean_slope_degrees: float,
    minimum_hand_m: float,
    crowns: float,
    canopy_m2: float,
    rows: dict[str, Any],
    load_kw: float,
    wet_allowance_usd: float = 0,
) -> dict[str, Any]:
    if minimum_hand_m < 2 or mean_slope_degrees > 8:
        raise ValueError("Flood/slope screen failed")
    if connection is None:
        if line_m is None:
            raise ValueError("A line length or a priced connection is required")
        connection = connection_cost(line_m, rows, load_kw=load_kw)
    years, rate = ASSUMPTIONS["land_lease_years"], ASSUMPTIONS["land_discount_rate"]
    annuity = (1 - (1 + rate) ** -years) / rate
    annual_land = crop_m2 / 10000 * rows["land_lease"]["rate"]
    # Balanced planar grading proxy: total cut + fill volume for an equivalent
    # square, not a surveyed bill of quantities. Full flattening is assumed.
    earth_m3 = area_m2 * math.sqrt(area_m2) * math.tan(math.radians(mean_slope_degrees)) / 4
    breakdown = {
        "seasonal_water_allowance": wet_allowance_usd,
        "connection_line": connection["line_usd"],
        "transformers": connection["transformers_usd"],
        "access_track": access_m / 1000 * rows["access_track"]["rate"],
        "tree_crowns": crowns * ASSUMPTIONS["tree_removal_usd_per_crown"],
        "canopy_area": canopy_m2 * ASSUMPTIONS["canopy_handling_usd_per_m2"],
        "cropland_lease_pv": annual_land * annuity,
        "fence": fence_m * rows["fencing"]["rate"],
        "earthworks": earth_m3 * ASSUMPTIONS["earthworks_usd_per_m3"],
        "flood_margin_penalty": ASSUMPTIONS["hand_2m_penalty_usd"]
        * max(0, min(1, (5 - minimum_hand_m) / 3)),
    }
    ids = sorted(set(connection["catalogue_ids"] + ["access_track", "fencing", "land_lease"]))
    return {
        "currency": "USD2025",
        "total_usd": sum(breakdown.values()),
        "lines": [
            {
                "id": key,
                "value": value,
                "unit": "USD2025",
                "tag": "D",
                "note": "unsourced prototype allowance"
                if key
                in {
                    "seasonal_water_allowance",
                    "tree_crowns",
                    "canopy_area",
                    "earthworks",
                    "flood_margin_penalty",
                }
                else "screening estimate; exact catalogue rows and quantities recorded alongside",
                "source": "docs/methods/06-site-and-resource.md",
            }
            for key, value in breakdown.items()
        ],
        "site_works_usd": {
            k: v for k, v in breakdown.items() if k not in {"connection_line", "transformers"}
        },
        "connection_use": "ranking_only; block 7 owns the routed network cost",
        "breakdown_usd": breakdown,
        "connection": connection,
        "access_length_m": access_m,
        "fence_length_m": fence_m,
        "fenced_area_m2": area_m2,
        "cropland_m2": crop_m2,
        "cropland_annual_lease_usd": annual_land,
        "land_annuity_factor": annuity,
        "earthworks_cut_plus_fill_m3": earth_m3,
        "assumptions": ASSUMPTIONS,
        "catalogue_rows": [rows[k] for k in ids],
        "basis": (
            "Plot-dependent upfront costs plus 20-year cropland lease PV at 8%, and an explicit "
            "flood-risk allowance. Excludes common generation/equipment cost and taxes. "
            "Connection: to the load centre, straight unless it crosses mapped water, then "
            "the cheaper of an LV route on Block 7's graph and an MV long span; LV on the "
            "smallest conductor Block 7's thermal limit and 6% drop allow at the village "
            "peak, all load lumped at the line's end. "
            "Clearing and earthworks rates and flood allowance are unsourced D assumptions."
        ),
    }


def scaled_total(cost: dict[str, Any], multiplier: float) -> float:
    """Scale line construction only; transformer endpoints remain fixed."""
    return float(cost["total_usd"] + (multiplier - 1) * cost["breakdown_usd"]["connection_line"])
