"""Voltage drop and losses in the service drops, behind `block7.conductor_datasheets`.

Without the switch a drop is a length and two price rows. With it, each connected building's drop is
a conductor:

- **Sizes**: single-phase 2x10 and 2x16 mm2 aluminium, three-phase 4x16. 2x16 and 4x16 are Nexans
  Olex's (rows T2_001 and T2_002: DC resistance at 20 C, reactance, current in still air at 40 C
  ambient with the conductor at 80 C; tag reference). 2x10 is a second maker's (row T2_004:
  resistance 3.08 ohm/km at a temperature the sheet does not give, read here as 20 C; 38 A in
  conditions it does not give); its reactance is not on the sheet and takes 2x16's (placeholder).
- **Current:** the building's own peak (the design horizon's where the run has one, else the P90
  set's)
  times the single-meter multiplier c(1), at the building's power factor: I = P / (V cos phi), with
  V = 230 V single-phase and sqrt(3) 400 V three-phase.
- **Resistance** at the drop's conductor temperature, as the feeders': T = 40 + 40 (I / I_rated)^2,
  R(T) = R20 [1 + 0.00403 (T - 20)].
- **Voltage drop:** single-phase 2 I (R cos phi + X sin phi) L over 230 V; three-phase sqrt(3) I (R
  cos
  phi + X sin phi) L over 400 V.
- **Rule (our choice):** the pole's 0.94 pu limit is unchanged; the drop has its own budget of 2% of
  nominal. Over it, one size up (single-phase 2x10 to 2x16); where the largest still fails the
  building
  is flagged and reported. Moving its connection point to another pole is not implemented.
- **Losses:** at the P50 set's own peaks (no multiplier, as the feeders' losses take the coincident
  load), at the three load levels (1, 0.5, 0.2 of the current), each at its own temperature: k I^2 R
  L,
  k = 2 single-phase and 3 three-phase.
- **Price:** the catalogue has one drop cable row whatever the size (drop_cable, placeholder): an
  upsized drop costs the same until the Mozambique catalogue prices sizes. Said so in the output.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

BUDGET_PCT = 2.0  # our choice: the drop's own share of nominal voltage
V_1PH, V_3PH = 230.0, 400.0
T_AMB_C, T_MAX_C, ALPHA_AL = 40.0, 80.0, 0.00403


@dataclass(frozen=True)
class DropConductor:
    name: str
    phases: int
    r20_ohm_km: float
    x_ohm_km: float
    rated_a: float
    source: str
    tag: str


SIZES: tuple[DropConductor, ...] = (
    DropConductor(
        "2x10 Al",
        1,
        3.08,
        0.094,
        38.0,
        "manufacturer's datasheet (resistance at an unstated temperature, read as 20 C; "
        "rating in unstated conditions); reactance taken from 2x16",
        "reference (reactance placeholder)",
    ),
    DropConductor(
        "2x16 Al",
        1,
        1.91,
        0.094,
        49.0,
        "Nexans Olex: DC 20 C resistance, reactance, rating at 40 C ambient and 80 C conductor "
        "in still air",
        "reference",
    ),
    DropConductor(
        "4x16 Al",
        3,
        1.91,
        0.100,
        44.0,
        "Nexans Olex, as 2x16",
        "reference",
    ),
)
SINGLE = (SIZES[0], SIZES[1])
THREE = (SIZES[2],)


def _r_at(c: DropConductor, current_a: float) -> tuple[float, float]:
    t = T_AMB_C + (T_MAX_C - T_AMB_C) * (current_a / c.rated_a) ** 2
    return c.r20_ohm_km * (1.0 + ALPHA_AL * (t - 20.0)), t


def drop_pct(
    c: DropConductor, p_kw: float, length_m: float, pf: float
) -> tuple[float, float, float]:
    """(voltage drop in % of nominal, current A, conductor temperature C) of one drop."""
    if p_kw <= 0 or length_m <= 0:
        return 0.0, 0.0, T_AMB_C
    sin = math.sqrt(max(1.0 - pf * pf, 0.0))
    if c.phases == 3:
        i = p_kw * 1000.0 / (math.sqrt(3) * V_3PH * pf)
        r, t = _r_at(c, i)
        dv = math.sqrt(3) * i * (r * pf + c.x_ohm_km * sin) * length_m / 1000.0
        return 100.0 * dv / V_3PH, i, t
    i = p_kw * 1000.0 / (V_1PH * pf)
    r, t = _r_at(c, i)
    dv = 2.0 * i * (r * pf + c.x_ohm_km * sin) * length_m / 1000.0
    return 100.0 * dv / V_1PH, i, t


def loss_kw(c: DropConductor, p_kw: float, length_m: float, pf: float) -> float:
    if p_kw <= 0 or length_m <= 0:
        return 0.0
    v = math.sqrt(3) * V_3PH if c.phases == 3 else V_1PH
    i = p_kw * 1000.0 / (v * pf)
    r, _ = _r_at(c, i)
    k = 3.0 if c.phases == 3 else 2.0
    return k * i * i * r * length_m / 1000.0 / 1000.0


def check(
    b_node: np.ndarray,
    b_drop_m: np.ndarray,
    three_phase: np.ndarray,
    members_check: np.ndarray,
    peak_check_kw: np.ndarray,
    members_loss: np.ndarray,
    peak_loss_kw: np.ndarray,
    pf_of: Callable[[int], float],
    single_meter: float,
    pole_v: dict[int, float],
    labels: Sequence[str | None],
    drop_target_m: float,
    nearer_pole: Callable[[int], bool] | None = None,
) -> dict[str, Any]:
    """Every connected building's drop: its size, voltage drop, the meter's voltage, and the drops'
    losses at three load levels. `labels`: what a building is where it is not a household (a
    productive user's type, a facility), None for a household."""
    n = len(b_node)
    sizes = {c.name: 0 for c in SIZES}
    upsized = failing = below_094_single = below_094_after = 0
    worst = 0.0
    rows: list[dict[str, Any]] = []
    flagged: list[dict[str, Any]] = []
    for b in range(n):
        if b_node[b] < 0 or not members_check[b]:
            continue
        node = int(b_node[b])
        length = float(b_drop_m[b])
        pf = pf_of(node)
        p = float(peak_check_kw[b]) * single_meter
        ladder = THREE if three_phase[b] else SINGLE
        size = ladder[0]
        dv, i, t = drop_pct(size, p, length, pf)
        first_dv = dv
        while dv > BUDGET_PCT + 1e-12 and ladder.index(size) + 1 < len(ladder):
            size = ladder[ladder.index(size) + 1]
            dv, i, t = drop_pct(size, p, length, pf)
        if size is not ladder[0]:
            upsized += 1
        sizes[size.name] += 1
        worst = max(worst, dv)
        v_pole = pole_v.get(node)
        v_meter = None if v_pole is None else v_pole - dv / 100.0
        if v_pole is not None and v_pole - first_dv / 100.0 < 0.94 - 1e-12:
            below_094_single += 1
        if v_meter is not None and v_meter < 0.94 - 1e-12:
            below_094_after += 1
        row = {
            "building": b,
            "label": labels[b],
            "peak_kw_with_multiplier": round(p, 3),
            "length_m": round(length, 1),
            "size": size.name,
            "current_a": round(i, 2),
            "conductor_c": round(t, 1),
            "drop_pct": round(dv, 3),
            "pole_v_pu": None if v_pole is None else round(v_pole, 5),
            "meter_v_pu": None if v_meter is None else round(v_meter, 5),
        }
        if dv > BUDGET_PCT + 1e-12:
            failing += 1
            flagged.append(
                {
                    **row,
                    "nearer_pole_within_preferred_drop": None
                    if nearer_pole is None
                    else bool(nearer_pole(b)),
                }
            )
        if labels[b]:
            rows.append(row)
    lk = {"peak": 0.0, "half": 0.0, "fifth": 0.0}
    for b in range(n):
        if b_node[b] < 0 or not members_loss[b]:
            continue
        pf = pf_of(int(b_node[b]))
        ladder = THREE if three_phase[b] else SINGLE
        size = ladder[0]
        p_chk = float(peak_check_kw[b]) * single_meter
        while drop_pct(size, p_chk, float(b_drop_m[b]), pf)[
            0
        ] > BUDGET_PCT + 1e-12 and ladder.index(size) + 1 < len(ladder):
            size = ladder[ladder.index(size) + 1]
        for label, scale in (("peak", 1.0), ("half", 0.5), ("fifth", 0.2)):
            lk[label] += loss_kw(size, float(peak_loss_kw[b]) * scale, float(b_drop_m[b]), pf)
    return {
        "status": "checked",
        "rule": f"each drop within {BUDGET_PCT:g}% of nominal at the building's own peak times the "
        "single-meter multiplier, one size up where it fails (our choice); the pole's limit "
        "unchanged",
        "single_meter_multiplier": round(float(single_meter), 4),
        "sizes": [
            {
                "name": c.name,
                "phases": c.phases,
                "r20_ohm_km": c.r20_ohm_km,
                "x_ohm_km": c.x_ohm_km,
                "rated_a": c.rated_a,
                "source": c.source,
                "tag": c.tag,
            }
            for c in SIZES
        ],
        "drops_by_size": sizes,
        "upsized": upsized,
        "over_budget_at_largest": failing,
        "worst_drop_pct": round(worst, 3),
        "meters_below_094_if_one_limit_at_the_meter": below_094_single,
        "meters_below_094_after_upsizing": below_094_after,
        "flagged": flagged[:50],
        "connection_point_move": "not implemented: a flagged building is reported (preferred drop "
        f"{drop_target_m:g} m)",
        "productive_and_public": rows[:200],
        "losses_kw": {k: round(v, 4) for k, v in lk.items()},
        "price": "the catalogue's one drop cable row whatever the size (drop_cable, "
        "placeholder): an "
        "upsized drop costs the same until the Mozambique catalogue prices sizes",
    }
