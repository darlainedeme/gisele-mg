"""The tie line rated from the power it carries: one function for wind and hydro.

- **The rating.** The tie carries the most the source bought sends at once: `P_tie`, its
  apparent power `S = P_tie / power factor` (0.90, D). An optional export cap holds `P_tie`
  below the source's rating where a cap is declared (none is today).
- **LV first.** Within the LV screen length (1,000 m, D), the smallest aerial bundled cable
  that carries the current at 400 V three-phase and drops no more than the margin (5% of the
  line, D, a line-only margin until the route's own headroom is known) is the tie: cable and
  poles, no transformer.
- **Else MV.** Beyond the screen, or where no LV section passes, an 11 kV three-phase line
  with a transformer at each end. Each end takes the smallest standard three-phase rating at
  or above `S / 0.80`, block 7's loading allowance; a positive duty below the first rating
  buys that minimum (10 kVA). The 10 and 16 kVA units are priced as installed on their own
  rows, larger ones per kVA plus the fixed cost each, as block 7 prices them. At the source
  end the unit is a D budget for a compatible step-up, its reverse duty, ratio and protection
  flagged. The conductor is the smallest ACSR that carries the current and drops no more
  than the margin; the line row's per-km price holds the smallest, a larger adds its
  difference, and a row priced as a sourced installed package adds nothing (block 7's rule).
- **None built buys no tie.** A zero `P_tie` returns kind "none" at no cost.

Straight-line length, a D approximate case and not a routed design: the caller says so. Losses, the
transfer limit and the delivered power are the hydro slice's, not this function's.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np

from gisele.core.block7.catalogue import (
    ABC,
    MV_ACSR,
    STEP_UP_3PH_KVA,
    TX_3PH_KVA,
    Conductor,
    tx_row,
)
from gisele.core.block7.pricing import cost_of, pole_unit, transformer_cost

SOURCE_END = (
    "the source end's unit is a D budget for a compatible step-up: its reverse duty, ratio and "
    "protection are not checked"
)
DROP_BASIS = "a line-only voltage-drop margin, D, until the route's own headroom is known"


@dataclass(frozen=True)
class TieRules:
    """The tie's D rules, from the caller's settings."""

    power_factor: float = 0.90
    loading: float = 0.80  # block 7's transformer loading allowance
    lv_max_m: float = 1000.0
    lv_v: float = 400.0
    mv_kv: float = 11.0
    drop_max: float = 0.05
    pole_m: float = 40.0
    mv_row: str = "minigrid_mv_line_11kv"


def _costs(cat: Mapping[str, Any]) -> dict[str, float]:
    return {k: float(v.value("central")) for k, v in cat.items() if hasattr(v, "value")}


def current_a(kva: float, volts: float) -> float:
    """Three-phase line current (A) for an apparent power (kVA) at a line voltage (V)."""
    return kva * 1000.0 / (math.sqrt(3.0) * volts)


def drop_share(c: Conductor, amps: float, length_m: float, volts: float, pf: float) -> float:
    """The three-phase voltage drop over the line, a share of the line voltage."""
    sin = math.sqrt(max(1.0 - pf * pf, 0.0))
    return (
        math.sqrt(3.0) * amps * (length_m / 1000.0) * (c.r_ohm_km * pf + c.x_ohm_km * sin) / volts
    )


def end_rating(kva: float, loading: float) -> int:
    """The smallest standard three-phase rating at or above `kva / loading`; the first
    rating for any positive duty below it; the step-up ratings beyond the distribution ones."""
    need = kva / max(loading, 1e-9)
    for r in TX_3PH_KVA:
        if r >= need - 1e-9:
            return r
    for r in STEP_UP_3PH_KVA:
        if r >= need - 1e-9:
            return r
    raise ValueError(f"no standard rating carries {need:.1f} kVA")


def _end_cost(rating: int, costs: Mapping[str, float]) -> float:
    if rating <= TX_3PH_KVA[-1]:
        return transformer_cost(rating, costs)
    return rating * cost_of(costs, "step_up_transformer")


def _section(
    family: tuple[Conductor, ...], amps: float, length_m: float, volts: float, rules: TieRules
) -> tuple[Conductor | None, list[dict[str, Any]]]:
    """The smallest section that carries the current within the margin, and why each
    smaller one failed."""
    failed: list[dict[str, Any]] = []
    for c in family:
        drop = drop_share(c, amps, length_m, volts, rules.power_factor)
        if amps > c.i_max_a:
            failed.append({"conductor": c.name, "fails": "current", "ampacity_a": c.i_max_a})
            continue
        if drop > rules.drop_max + 1e-12:
            failed.append(
                {"conductor": c.name, "fails": "voltage drop", "drop_pct": round(100 * drop, 2)}
            )
            continue
        return c, failed
    return None, failed


def rated_tie(
    distance_m: float,
    power_kw: float,
    cat: Mapping[str, Any],
    rules: TieRules,
    *,
    cap_kw: float | None = None,
    basis: str = "",
) -> dict[str, Any]:
    """The tie for `power_kw` sent over `distance_m`, priced at the catalogue's central costs (USD):
    its kind, the rating, current and section, what failed, and its capex split into hardware, any
    row priced as a sourced installed total (block 8's rule) and any small end unit priced as an
    installed package."""
    length = max(float(distance_m), 0.0)
    send = max(float(power_kw), 0.0)
    if cap_kw is not None:
        send = min(send, max(float(cap_kw), 0.0))
    # the length for display, and the length every limit and price reads
    head: dict[str, Any] = {
        "length_m": round(length, 1),
        "length_exact_m": length,
        "basis": basis,
        "power_kw": round(send, 3),
        **({"cap_kw": round(float(cap_kw), 3)} if cap_kw is not None else {}),
    }
    if send <= 1e-9:
        return {
            **head,
            "kind": "none",
            "note": "none built, so no tie line",
            "capex_usd": 0.0,
            "hardware_usd": 0.0,
            "installed_total_usd": 0.0,
            "installed_total_rows": [],
            "rows": [],
            "poles": 0,
            "transformers": 0,
        }
    costs = _costs(cat)
    kva = send / max(rules.power_factor, 1e-9)
    head["kva"] = round(kva, 3)
    failed: list[dict[str, Any]] = []
    if length <= rules.lv_max_m:
        amps = current_a(kva, rules.lv_v)
        c, failed = _section(ABC, amps, length, rules.lv_v, rules)
        if c is not None:
            row = str(c.cost_id)
            poles = math.ceil(length / max(rules.pole_m, 1e-9))
            capex = length * cost_of(costs, row) + poles * pole_unit(costs)
            return {
                **head,
                "kind": "LV",
                "volts": rules.lv_v,
                "current_a": round(amps, 3),
                "conductor": c.name,
                "drop_pct": round(
                    100 * drop_share(c, amps, length, rules.lv_v, rules.power_factor), 3
                ),
                "drop_basis": DROP_BASIS,
                "failed": failed,
                "rows": [row, "pole_wood_9m", "pole_hardware"],
                "poles": poles,
                "transformers": 0,
                "capex_usd": round(capex, 2),
                "hardware_usd": round(capex, 2),
                "installed_total_usd": 0.0,
                "installed_total_rows": [],
            }
    volts = rules.mv_kv * 1000.0
    amps = current_a(kva, volts)
    c_mv, mv_failed = _section(MV_ACSR, amps, length, volts, rules)
    if c_mv is None:
        raise ValueError(f"no MV conductor carries {amps:.1f} A over {length:.0f} m")
    row = rules.mv_row
    if row not in costs:
        raise KeyError(f"the tie line's row {row} is not in the cost catalogue")
    package = getattr(cat.get(row), "status", None) == "sourced"
    base = cost_of(costs, str(MV_ACSR[0].cost_id))
    extra = 0.0 if package else max(cost_of(costs, str(c_mv.cost_id)) - base, 0.0)
    line = length / 1000.0 * (cost_of(costs, row) + extra)
    rating = end_rating(kva, rules.loading)
    each = _end_cost(rating, costs)
    capex = line + 2 * each
    # a 10 or 16 kVA unit is a package priced installed on its own row, as block 7's network prices
    # it: the soft-cost adders but no installation share on it
    small = tx_row(rating) if rating <= TX_3PH_KVA[-1] else None
    packaged = 2 * each if small else 0.0
    return {
        **head,
        "kind": "MV",
        "volts": volts,
        "current_a": round(amps, 3),
        "conductor": c_mv.name,
        "drop_pct": round(100 * drop_share(c_mv, amps, length, volts, rules.power_factor), 4),
        "drop_basis": DROP_BASIS,
        "failed": [*failed, *mv_failed],
        "lv_tried": length <= rules.lv_max_m,
        "rows": [
            row,
            *([str(c_mv.cost_id)] if extra else []),
            *([small] if small else ["transformer", "transformer_fixed"]),
        ],
        "poles": 0,
        "transformers": 2,
        "transformer_kva": rating,
        "loading": rules.loading,
        "transformer_usd_each": round(each, 2),
        "source_end": SOURCE_END,
        "capex_usd": round(capex, 2),
        "hardware_usd": round(capex - (line if package else 0.0) - packaged, 2),
        "installed_total_usd": round(line, 2) if package else 0.0,
        "installed_total_rows": [row] if package else [],
        "installed_package_usd": round(packaged, 2),
        "installed_package_rows": [small] if small else [],
    }


# Hydro's tie method. The tie rated above carries the scheme's output from its powerhouse's
# terminals to the mini-grid power house; the plant sees what arrives: send = min(terminal, limit),
# receive = max(0, send - losses) the texts print the rules the tie applied: at the default rules,
# the words they printed before
LOSS_BASIS = (
    "the conductor's three-phase I squared R loss at each interval's sent power, on its "
    "resistance at 20 C (the network's cable table) over the tie's straight length, at the "
    "{pf:.2f} power factor (D); the two transformers' losses on an MV tie are not modelled"
)
LIMIT_BASIS = (
    "the most restrictive approved duty: the conductor's ampacity, the {drop:g}% voltage-drop "
    "margin at its length, and on an MV tie each end's rating at the {loading:g}% loading "
    "allowance"
)


def loss_basis(rules: TieRules) -> str:
    return LOSS_BASIS.format(pf=rules.power_factor)


def limit_basis(rules: TieRules) -> str:
    return LIMIT_BASIS.format(
        drop=round(100 * rules.drop_max, 6), loading=round(100 * rules.loading, 6)
    )


NOT_EVALUATED = "not_evaluated"
LIMIT_FAILED = "limit_failed"
PASSED = "passed"


def electrics(tie: Mapping[str, Any], rules: TieRules) -> dict[str, Any]:
    """A rated tie's send limit (kW), which duty binds it, and its loss inputs: the
    conductor's whole resistance (ohm, one phase), the line voltage and the power factor.
    None built carries nothing and loses nothing."""
    kind = tie.get("kind")
    pf = rules.power_factor
    if kind == "none":
        return {
            "send_limit_kw": 0.0,
            "binding": "none built",
            "r_ohm": 0.0,
            "volts": rules.lv_v,
            "power_factor": pf,
            "limits_kw": {},
            "loss_basis": loss_basis(rules),
        }
    family = ABC if kind == "LV" else MV_ACSR
    c = next((x for x in family if x.name == tie.get("conductor")), None)
    if c is None:
        raise ValueError(f"the tie's conductor {tie.get('conductor')!r} is not in block 7's table")
    volts = float(tie["volts"])
    km = float(tie.get("length_exact_m", tie["length_m"])) / 1000.0
    sin = math.sqrt(max(1.0 - pf * pf, 0.0))

    def kw(amps: float) -> float:
        return math.sqrt(3.0) * volts * amps * pf / 1000.0

    limits = {"ampacity": kw(c.i_max_a)}
    per_amp = math.sqrt(3.0) * km * (c.r_ohm_km * pf + c.x_ohm_km * sin) / volts
    if per_amp > 0:
        limits["voltage_drop"] = kw(rules.drop_max / per_amp)
    if kind == "MV":
        limits["transformer"] = float(tie["transformer_kva"]) * rules.loading * pf
    binding = min(limits, key=lambda k: limits[k])
    return {
        "send_limit_kw": round(limits[binding], 6),
        "binding": binding,
        "limits_kw": {k: round(v, 3) for k, v in limits.items()},
        "limit_basis": limit_basis(rules),
        "conductor": c.name,
        "r_ohm": round(c.r_ohm_km * km, 9),
        "volts": volts,
        "power_factor": pf,
        "loss_basis": loss_basis(rules),
    }


def loss_kw(send_kw: Any, e: Mapping[str, Any]) -> Any:
    """The conductor's loss (kW) at a sent power (kW): S^2 R / V^2, S = P / power factor."""
    s_va = np.asarray(send_kw, dtype=float) * 1000.0 / float(e["power_factor"])
    return s_va * s_va * float(e["r_ohm"]) / float(e["volts"]) ** 2 / 1000.0


def deliver(terminal_kw: Any, e: Mapping[str, Any], cap_kw: float | None = None) -> dict[str, Any]:
    """The power arriving at the mini-grid power house each interval from the terminals' output:
    `send = min(terminal, cap)`, `receive = max(0, send - losses)`. The mandatory duty is the most
    the terminals send at once, or the declared export cap; a duty above the tie's send limit fails,
    with the binding limit and no dispatch credit, never clipped silently."""
    t = np.asarray(terminal_kw, dtype=float)
    peak = float(t.max()) if t.size else 0.0
    duty = peak if cap_kw is None else min(peak, max(float(cap_kw), 0.0))
    limit = float(e["send_limit_kw"])
    if duty > limit + 1e-9:
        return {
            "status": LIMIT_FAILED,
            "binding": e.get("binding"),
            "required_kw": round(duty, 3),
            "supported_kw": round(limit, 3),
            **({"cap_kw": round(float(cap_kw), 3)} if cap_kw is not None else {}),
        }
    send = t if cap_kw is None else np.minimum(t, max(float(cap_kw), 0.0))
    lost = loss_kw(send, e)
    receive = np.maximum(0.0, send - lost)
    return {
        "status": PASSED,
        "duty_kw": round(duty, 3),
        "send_limit_kw": round(limit, 3),
        "binding": e.get("binding"),
        **({"cap_kw": round(float(cap_kw), 3)} if cap_kw is not None else {}),
        "send": send,
        "receive": receive,
        "loss": lost,
    }
