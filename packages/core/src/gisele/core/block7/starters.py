"""Which machines have a motor, what can start each one the network cannot start as it is, and what
it costs. Behind block7.motor_start_fixes, on by default; off, nothing here is read.

A machine whose start dips its pole, or the inverter, past the limit takes **the cheapest option
that passes**:

- a three-phase machine: a soft starter, or a variable-speed drive;
- a single-phase machine:
  - (a) a three-phase motor with a drive that has a single-phase input. A drive's output is
    three-phase, so it cannot run the single-phase motor;
  - (b) a single-phase soft starter on the motor it has;
  - (c) a three-phase motor on a three-phase connection, started direct on line, where its pole's
    line carries the three phases. The LV bundle has four wires; behind a single-phase transformer
    it carries one phase, and (c) is not an option.

A motor bought is the next listed size up, and its start is checked at the size bought. The dip is
the one `checks.motor_starting` computes. A machine no option starts is flagged for the field plan.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gisele.core.block7 import checks
from gisele.core.block7.pricing import cost_of

RULE = (
    "the engine takes the cheapest option whose start stays inside the dip limit and the "
    "inverter's surge, machine by machine"
)
# a three-phase meter in place of a single-phase one: the cost catalogue's USD 250 less its USD 80.
# Held here, since block 7 reads no meter row: an edit of one does not reach it
METER_STEP_USD = 170.0
# a start that passes with less than this to spare is marked
TIGHT = 0.02

# version 2's activities whose machine a motor drives: the motor is the machine's rated power
V2_MOTORS = frozenset(
    {
        "hammer_mill",
        "cassava_grater",
        "rice_huller",
        "oil_expeller",
        "thresher_sheller",
        "feed_mill",
        "cold_room",
        "ice_maker",
        "milk_chiller",
        "irrigation_pump",
        "water_kiosk",
        "carpentry",
        "sawmill",
        "brick_press",
        "soap_making",
    }
)
# and those with none to check, with the reason
V2_NO_MOTOR = {
    "grain_dryer": "a heater and a fan",
    "fish_dryer": "a heater and a fan",
    "chest_freezer": "a sealed compressor of about 100 W",
    "vaccine_fridge": "a sealed compressor of about 100 W",
    "egg_incubator": "a heater",
    "poultry_brooder": "a heater",
    "welding": "a welding set, not a motor",
    "bakery": "an electric oven",
    "barber": "hand tools",
    "hair_salon": "hand tools and dryers",
    "tailoring": "sewing machines of about 100 W and an iron",
    "phone_charging": "electronics",
    "mobile_money": "electronics",
    "bar_restaurant": "domestic fridges",
    "shop": "domestic fridges",
    "agro_input_shop": "lamps and electronics",
    "cinema_tv": "electronics",
    "guest_house": "lamps, fans and a fridge",
    "school_ict": "electronics",
    "street_lighting": "lamps",
    "telecom_tower": "electronics",
    "mine_anchor": "entered by the user, its machines not listed",
}


def motor_kw(type_id: str, name: str, rated_kw: float) -> float | None:
    """The kW of a productive user's largest motor, or None: version 2's activities by their ids,
    the first table's types as before."""
    if type_id in checks.MOTOR_KW:
        return checks.MOTOR_KW[type_id]
    if type_id in V2_MOTORS:
        return float(rated_kw)
    if type_id in V2_NO_MOTOR:
        return None
    return checks.motor_kw(type_id, name, rated_kw)


@dataclass(frozen=True)
class Equipment:
    """One listed unit (gisele.data.motor_equipment)."""

    kind: str  # soft_starter_3ph, soft_starter_1ph, drive_1ph_in, motor_3ph
    kw: float
    usd: float  # equipment only, excluding VAT
    usd_high: float
    max_a: float | None
    tag: str
    note: str


def next_up(equipment: Sequence[Equipment], kind: str, kw: float) -> Equipment | None:
    """The smallest listed unit of a kind at or above `kw`."""
    fits = [e for e in equipment if e.kind == kind and e.kw >= kw - 1e-9]
    return min(fits, key=lambda e: e.kw, default=None)


@dataclass(frozen=True)
class Pole:
    """Where a machine connects: the path to its source and the limits its start must meet."""

    r_ohm: float
    x_ohm: float
    tx_kva: float | None  # its transformer's; None on the power house's busbar
    single_tx: bool  # its transformer is single-phase, so its line carries one phase
    v0: float  # the voltage there before the start
    dip_limit: float
    min_start: float
    drop_m: float


def start(
    kw: float, multiple: float, pf: float, three: bool, pole: Pole, p: Mapping[str, Any]
) -> dict[str, Any]:
    """One start at a pole, by `checks.motor_starting`'s own rule."""
    s_kva = multiple * kw / (float(p["motor_efficiency"]) * float(p["power_factor_productive"]))
    sin = math.sin(math.acos(pf))
    k_line = 1.0 if (three or pole.single_tx) else 6.0
    k_tx = 1.0 if (three or pole.single_tx) else 3.0
    dip = k_line * s_kva * 1000.0 * (pole.r_ohm * pf + pole.x_ohm * sin) / checks.LV_V**2
    if pole.tx_kva:
        share = checks.TX_R_SHARE * pf + checks.TX_X_SHARE * sin
        dip += k_tx * float(p["transformer_uk"]) * s_kva / pole.tx_kva * share
    v = pole.v0 - dip
    ok = dip <= pole.dip_limit + 1e-9 and v >= pole.min_start - 1e-9
    return {
        "start_kva": round(s_kva, 2),
        "dip": round(dip, 5),
        "v_at_start_pu": round(v, 5),
        "network": "passes" if ok else "fails",
    }


def _part(line: str, usd: float, tag: str, note: str) -> dict[str, Any]:
    return {"line": line, "usd": round(usd, 2), "tag": tag, "note": note}


def options(
    kw: float,
    three: bool,
    pole: Pole,
    equipment: Sequence[Equipment],
    unit_costs: Mapping[str, float],
    p: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """What could start one machine, each with its dip, its parts and what they cost; no price
    where nothing listed is large enough."""
    soft, drive = float(p["soft_starter_multiplier"]), float(p["vfd_multiplier"])
    direct, pf_s = float(p["motor_start_multiplier"]), float(p["motor_start_pf"])
    out: list[dict[str, Any]] = []

    def add(name: str, label: str, motor: float, st: dict[str, Any], parts: list[Any]) -> None:
        priced = all(x is not None for x in parts)
        out.append(
            {
                "option": name,
                "label": label,
                "motor_kw": motor,
                **st,
                "parts": [x for x in parts if x is not None],
                "usd": round(sum(x["usd"] for x in parts), 2) if priced else None,
            }
        )

    def unit(line: str, e: Equipment | None) -> dict[str, Any] | None:
        return None if e is None else _part(line, e.usd, e.tag, e.note)

    if three:
        e = next_up(equipment, "soft_starter_3ph", kw)
        assumed = "assumed, no listed unit of this size"
        add(
            "soft_starter",
            "a soft starter",
            kw,
            start(kw, soft, pf_s, True, pole, p),
            [
                unit("motor_soft_starter", e)
                or _part(
                    "motor_soft_starter", float(p["soft_starter_usd_per_kw"]) * kw, assumed, ""
                )
            ],
        )
        add(
            "drive",
            "a variable-speed drive",
            kw,
            start(kw, drive, checks.VFD_PF, True, pole, p),
            [_part("motor_drive", float(p["vfd_usd_per_kw"]) * kw, assumed, "")],
        )
        return out
    motor = next_up(equipment, "motor_3ph", kw)
    size = motor.kw if motor is not None else kw
    add(
        "a",
        "a three-phase motor with a drive on its single-phase connection",
        size,
        start(size, drive, checks.VFD_PF, False, pole, p),
        [
            unit("motor_three_phase", motor),
            unit("motor_drive", next_up(equipment, "drive_1ph_in", size)),
        ],
    )
    amps = kw * 1000.0 / (float(p["motor_efficiency"]) * float(p["power_factor_productive"]) * 230)
    e = next_up(equipment, "soft_starter_1ph", kw)
    if e is not None and e.max_a is not None and amps > e.max_a:
        e = None  # the machine's running current is above what the starter carries
    add(
        "b",
        "a single-phase soft starter",
        kw,
        start(kw, soft, pf_s, False, pole, p),
        [unit("motor_soft_starter", e)],
    )
    if not pole.single_tx:
        drop = pole.drop_m * cost_of(unit_costs, "drop_cable")
        add(
            "c",
            "a three-phase motor on a three-phase connection",
            size,
            start(size, direct, pf_s, True, pole, p),
            [
                unit("motor_three_phase", motor),
                _part(
                    "motor_connection",
                    METER_STEP_USD + drop,
                    "the cost catalogue's",
                    "a three-phase meter in place of the single-phase one, and "
                    f"{pole.drop_m:.0f} m of two more wires on its drop, at the catalogue's one "
                    "drop price",
                ),
            ],
        )
    return out


ITEMS = {
    "motor_soft_starter": "Soft starters for the motors flagged at start",
    "motor_drive": "Variable-speed drives for the motors flagged at start",
    "motor_three_phase": "Three-phase motors in place of single-phase ones",
    "motor_connection": "Three-phase connections for single-phase machines",
}


def _listed(opts: Sequence[Mapping[str, Any]]) -> str:
    """Each option's dip in words, the three ways of a single-phase machine by their letters."""
    return "; ".join(
        (f"({o['option']}) " if len(o["option"]) == 1 else "")
        + f"{o['label']}: {float(o['dip']):.1%}"
        for o in opts
    )


def with_fixes(
    record: Mapping[str, Any], inverter_kw: float | None, p: Mapping[str, Any], basis: str
) -> dict[str, Any]:
    """`checks.with_surge`, then each flagged machine's cheapest option that passes, and what the
    project buys for it, in the year before its machine runs."""
    out = checks.with_surge(record, inverter_kw, p, basis)
    surge, base = out["surge_kva"], float(out["surge_base_kva"])
    items: list[dict[str, Any]] = []
    flagged = 0
    for row in out["rows"]:
        what = f"{row['type']} ({float(row['motor_kw']):g} kW)"
        if row.get("status") != "checked":
            row["machine_fix"] = {
                "title": f"{what}: not on the design",
                "text": f"{what} is not on the design, so its start is not checked",
                "in_costs": False,
            }
            continue
        opts = [dict(o) for o in row.get("options") or []]
        for o in opts:
            o["inverter"] = (
                "unknown"
                if surge is None
                else ("passes" if float(o["start_kva"]) + base <= surge else "fails")
            )
        row["options"] = opts
        if not row.get("flag"):
            continue
        flagged += 1
        direct = row["methods"][0]
        head = f"{what} would dip its pole by {float(direct['dip']):.1%} started as it is"
        ok = [o for o in opts if o["network"] == "passes" and o["inverter"] != "fails"]
        priced = [o for o in ok if o["usd"] is not None]
        pick = min(priced, key=lambda o: (o["usd"], o["dip"]), default=None)
        tried = _listed(opts)
        if pick is None:
            row["verdict"] = "flagged, no fix on the network"
            row["fix"] = {"method": None, "cost_usd": None}
            why = (
                f"no listed price for what would start it ({ok[0]['label']})"
                if ok
                else "nothing starts it inside the limits"
            )
            if row["phases"] == 1 and not any(o["option"] == "c" for o in opts):
                why += "; its transformer is single-phase, so a three-phase connection is not there"
            text = f"{head}. {tried}. It cannot be served as designed: {why}. Not in the costs."
            row["machine_fix"] = {
                "title": f"{what}: cannot be served as designed",
                "text": text,
                "in_costs": False,
            }
        else:
            tight = float(pick["dip"]) > float(out["dip_limit"]) - TIGHT
            row["verdict"] = "flagged, fixed"
            row["fix"] = {
                "method": pick["label"],
                "option": pick["option"],
                "cost_usd": pick["usd"],
                "dip": pick["dip"],
                "start_kva": pick["start_kva"],
                "motor_kw": pick["motor_kw"],
                **({"tight": True} if tight else {}),
            }
            text = (
                f"{head}. {tried}. The cheapest that passes is {pick['label']}: a "
                f"{float(pick['dip']):.1%} dip"
                + (", less than 2 points inside the limit" if tight else "")
                + f", USD {float(pick['usd']):,.0f} of equipment, in the costs."
            )
            row["machine_fix"] = {
                "title": f"{what}: {pick['label']}",
                "text": text,
                "in_costs": True,
            }
            for x in pick["parts"]:
                items.append(
                    {
                        "line": x["line"],
                        "item": ITEMS[x["line"]],
                        "units": float(row.get("units") or 1.0),
                        "usd_each": x["usd"],
                        "year": max(int(row.get("from_year") or 1) - 1, 0),
                        "tag": x["tag"],
                        "note": x["note"],
                    }
                )
        row["text"] = row["flag"] = text
    out["flagged"] = flagged
    out["costed"] = {
        "rule": RULE,
        "items": items,
        "usd": round(sum(x["units"] * x["usd_each"] for x in items), 2),
    }
    return out
