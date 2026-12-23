"""Block 7's network engineering checks: each feeder's voltage drop against the country's supply
tolerance and its losses, the loads' power factor by class, and whether a motor's start (a mill's,
first of all) dips the voltage at its pole or trips the battery inverter, with the fix that costs
least.

The design keeps its planning limit (6%, ESMAP 2000) wherever it is tighter than the
country's tolerance, so the check reports where each feeder stands against both. The
motor check reads the kept design as built: the path from the motor's pole to its source
(the power house's busbar or its transformer), the voltage there at the P50 load, and
the start's apparent power through that path's impedance (the usual impedance method for
a start's dip). The inverter's side is the lens step's, once the supply preview has
sized it. Every threshold is a placeholder, tagged default."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from gisele.core.block7.bom import SerialDesign
from gisele.core.block7.catalogue import Conductor

LV_V = 400.0  # the LV line-to-line voltage the designs and their equivalents are at

# the largest motor in each of block 4's types, from the appliance list of its types table
# (productive_use_types_v0.csv): what starts, not the user's whole rated power
MOTOR_KW: dict[str, float] = {
    "milling": 11.0,  # hammer mill 11 kW
    "oil_pressing": 5.5,  # screw expeller 5.5 kW
    "drying_threshing": 3.0,  # thresher 3 kW
    "carpentry": 2.2,  # planer 2.2 kW
    "cold_storage": 3.0,  # cold room compressor 3 kW
    "milk_chilling": 2.5,  # bulk milk cooler 2.5 kW
    "irrigation_pumping": 2.2,  # surface pump 2.2 kW
    "water_pumping": 1.5,  # borehole pump 1.5 kW
    "small_manufacturing": 1.5,  # dough mixer 1.5 kW (the oven is resistive)
}
MILLS = ("milling", "oil_pressing", "drying_threshing")
# a type outside the table (the v2 catalogue's) is driven by a motor as large as its rated
# power when its id or name says so
MOTOR_WORDS = ("mill", "press", "thresh", "pump", "compressor", "chill", "cooler")

# the starting methods, cheapest first: the parameter holding each one's multiple of the
# rated current and its cost per kW (none for direct on line)
METHODS: tuple[tuple[str, str, str | None], ...] = (
    ("direct on line", "motor_start_multiplier", None),
    ("soft starter", "soft_starter_multiplier", "soft_starter_usd_per_kw"),
    ("variable-speed drive", "vfd_multiplier", "vfd_usd_per_kw"),
)
# a drive draws its current near unity power factor; a motor started across the line or
# through a soft starter at the locked rotor's (block7.motor_start_pf)
VFD_PF = 0.95
# a small distribution transformer's reactance over its impedance (X/R about 1.5)
TX_X_SHARE = 1.5 / math.hypot(1.0, 1.5)
TX_R_SHARE = 1.0 / math.hypot(1.0, 1.5)


def motor_kw(type_id: str, name: str, rated_kw: float) -> float | None:
    """The kW of a productive user's largest motor, or None when it has none."""
    if type_id in MOTOR_KW:
        return MOTOR_KW[type_id]
    text = f"{type_id} {name}".lower()
    if any(w in text for w in MOTOR_WORDS):
        return float(rated_kw)
    return None


def is_mill(type_id: str, name: str) -> bool:
    return type_id in MILLS or any(w in f"{type_id} {name}".lower() for w in ("mill", "press"))


def tan_of(pf: float) -> float:
    return math.tan(math.acos(min(max(float(pf), 0.05), 1.0)))


def node_tan(
    building_node: np.ndarray,
    peak_kw: np.ndarray,
    public_kw: np.ndarray | None,
    productive_kw: np.ndarray | None,
    members: np.ndarray,
    n_nodes: int,
    pf_house: float,
    pf_public: float,
    pf_productive: float,
) -> np.ndarray | None:
    """Each route node's reactive over active load (tan phi) from its potential customers'
    classes: households at `pf_house`, public facilities at `pf_public`, productive users
    at `pf_productive`. The same mix stands for every load case. None when every class
    has the households' factor: the engine's single factor, as before."""
    if pf_public == pf_house and pf_productive == pf_house:
        return None
    ok = (building_node >= 0) & members
    total = np.where(ok, peak_kw, 0.0)
    prod = np.where(ok, productive_kw, 0.0) if productive_kw is not None else np.zeros_like(total)
    pub = np.where(ok, public_kw, 0.0) if public_kw is not None else np.zeros_like(total)
    house = np.clip(total - prod - pub, 0.0, None)
    q = house * tan_of(pf_house) + pub * tan_of(pf_public) + prod * tan_of(pf_productive)
    p_node = np.zeros(n_nodes)
    q_node = np.zeros(n_nodes)
    np.add.at(p_node, building_node[ok], total[ok])
    np.add.at(q_node, building_node[ok], q[ok])
    out = np.full(n_nodes, tan_of(pf_house))
    has = p_node > 0
    out[has] = q_node[has] / p_node[has]
    return out


def feeder_power_factor(loads: Sequence[int], node_load: np.ndarray, tan: np.ndarray | None,
                        pf_house: float) -> float | None:  # fmt: skip
    """A feeder's loads combined, at their nodes' classes."""
    p = float(np.sum(node_load[list(loads)])) if len(loads) else 0.0
    if p <= 0:
        return None
    if tan is None:
        return round(float(pf_house), 4)
    q = float(np.sum(node_load[list(loads)] * tan[list(loads)]))
    return round(p / math.hypot(p, q), 4)


def voltage_check(
    feeders: Sequence[Mapping[str, Any]],
    planning_drop: float,
    country_tolerance: float,
    basis: str,
    case: str,
) -> dict[str, Any]:
    """Every feeder's voltage drop at the design-horizon load against the country's supply
    tolerance, beside the planning limit the design was sized to."""
    drops = [
        (int(f["feeder"]), f.get("voltage_drop_horizon"), f.get("transformer")) for f in feeders
    ]
    known = [(fid, d, t) for fid, d, t in drops if d is not None]
    over = [fid for fid, d, _t in known if d > country_tolerance + 1e-9]
    design_drop = min(planning_drop, country_tolerance)
    worst = max(known, key=lambda x: x[1], default=None)
    return {
        "rule": "each feeder's lowest voltage at the design-horizon load (the run's growth "
        "bundle's final design year at P90), its drop from the source's busbar, against the "
        "country's supply tolerance at the customer; the design is sized to the planning limit "
        "or the country's tolerance, whichever is tighter",
        "case": case,
        "planning_drop_limit": round(planning_drop, 5),
        "country_tolerance": round(country_tolerance, 5),
        "country_basis": basis,
        "design_drop_limit": round(design_drop, 5),
        "feeders": len(drops),
        "feeders_checked": len(known),
        "feeders_over_country_limit": over,
        "worst_feeder": None if worst is None else worst[0] + 1,
        "worst_drop": None if worst is None else round(float(worst[1]), 5),
        "status": "not checked" if not known else ("fails" if over else "passes"),
    }


def _parents(serial: SerialDesign) -> dict[int, dict[int, tuple[int, float, int]]]:
    """Each feeder's tree as child -> (parent, metres, conductor)."""
    out: dict[int, dict[int, tuple[int, float, int]]] = {}
    for f, c, par, ln, cond in zip(
        serial.fe_feeder.tolist(),
        serial.fe_child.tolist(),
        serial.fe_parent.tolist(),
        serial.fe_len.tolist(),
        serial.fe_cond.tolist(),
        strict=True,
    ):
        out.setdefault(int(f), {})[int(c)] = (int(par), float(ln), int(cond))
    return out


def path_impedance(
    tree: Mapping[int, tuple[int, float, int]], node: int, fam: Sequence[Conductor]
) -> tuple[int, float, float, float]:
    """(source node, R ohm, X ohm, metres) from a connection node up its feeder."""
    r = x = m = 0.0
    u = int(node)
    seen = 0
    while u in tree and seen < 100_000:
        par, ln, cond = tree[u]
        r += fam[cond].r_ohm_km * ln / 1000.0
        x += fam[cond].x_ohm_km * ln / 1000.0
        m += ln
        u = par
        seen += 1
    return u, r, x, m


def motor_starting(
    motors: Sequence[Mapping[str, Any]],
    serial: SerialDesign,
    fams: Mapping[int, Sequence[Conductor]],
    v_pre: Mapping[int, float],
    sources: Mapping[int, Mapping[str, Any]],
    p: Mapping[str, Any],
    base_kw: float,
    root: int,
    site_peak_kw: float | None = None,
    equipment: Sequence[Any] = (),
    unit_costs: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Each motor's start on the kept design, the network's side: the dip at its pole and
    the voltage left at its terminals, for each starting method, with the cheapest that
    passes. `fams` holds each feeder's conductor family, `v_pre` the voltage at each
    motor's node at the P50 load, `sources` the transformers by their node (their kVA and
    whether single-phase); the power house's busbar holds its voltage while the inverter
    stays within its surge (the lens step checks that)."""
    rule = (
        "a motor started direct on line draws its locked-rotor current at a low power factor "
        "for a few seconds; the dip at its pole is that apparent power through the impedance "
        "of the line from its source (and its transformer's), the voltage left at its terminals "
        "the P50 flow's minus the dip; a soft starter or a variable-speed drive cuts the "
        "current; the cheapest method that keeps both within their limits is kept, and the "
        "start plus the site's peak (the design year's hourly load, what the supply carries) "
        "is checked against the surge of the supply preview's battery inverter and generator"
    )
    out: dict[str, Any] = {
        "rule": rule,
        "base_load_kw": round(float(base_kw), 3),
        "site_peak_kw": None if site_peak_kw is None else round(float(site_peak_kw), 3),
        "dip_limit": float(p["motor_dip_limit"]),
        "min_start_pu": float(p["motor_min_start_pu"]),
        "rows": [],
    }
    if not motors:
        out["status"] = "no motor loads"
        return out
    trees = _parents(serial)
    eff, pf_m = float(p["motor_efficiency"]), float(p["power_factor_productive"])
    pf_s = float(p["motor_start_pf"])
    uk = float(p["transformer_uk"])
    rows: list[dict[str, Any]] = []
    for mo in motors:
        b = int(mo["building"])
        node = int(serial.b_node[b]) if 0 <= b < len(serial.b_node) else -1
        kw = float(mo["motor_kw"])
        base_row: dict[str, Any] = {
            "id": str(mo.get("id") or ""),
            "type": str(mo.get("type") or mo.get("type_id") or "motor"),
            "type_id": str(mo.get("type_id") or ""),
            "mill": bool(mo.get("mill")),
            "motor_kw": kw,
            "phases": 3 if mo.get("three_phase") else 1,
            # the businesses it stands for, under population growth
            **({"units": float(mo["units"])} if mo.get("units") else {}),
            **({"from_year": int(mo["from_year"])} if mo.get("from_year") else {}),
        }
        fid = serial.node_feeder.get(node) if node >= 0 else None
        if fid is None or fid not in trees:
            if not (p.get("motor_start_fixes") and (node == root or node in sources)):
                rows.append({**base_row, "status": "not on the design", "methods": []})
                continue
            # on its transformer's own pole, where no line runs: the transformer alone (no machine
            # is left unchecked)
            src, r_ohm, x_ohm, metres = node, 0.0, 0.0, 0.0
        else:
            src, r_ohm, x_ohm, metres = path_impedance(trees[fid], node, fams[fid])
        tx = sources.get(src) if src != root else None
        single_tx = bool(tx and tx.get("single_phase"))
        three = base_row["phases"] == 3
        # the line's share: a single-phase start on a three-phase line loads one phase and
        # the neutral (6 times its three-phase equivalent); behind a single-phase unit the
        # family is already that equivalent
        k_line = 1.0 if (three or single_tx) else 6.0
        k_tx = 1.0 if (three or single_tx) else 3.0
        v0 = float(v_pre.get(node, 1.0))
        methods = []
        for label, mult_key, cost_key in METHODS:
            mult = float(p[mult_key])
            pf_start = VFD_PF if label == "variable-speed drive" else pf_s
            s_kva = mult * kw / (eff * pf_m)
            p_w = s_kva * 1000.0 * pf_start
            q_var = s_kva * 1000.0 * math.sin(math.acos(pf_start))
            dip = k_line * (r_ohm * p_w + x_ohm * q_var) / LV_V**2
            if tx and tx.get("kva"):
                sin_s = math.sin(math.acos(pf_start))
                dip += (
                    k_tx
                    * uk
                    * s_kva
                    / float(tx["kva"])
                    * (TX_R_SHARE * pf_start + TX_X_SHARE * sin_s)
                )
            v_start = v0 - dip
            ok = dip <= out["dip_limit"] + 1e-9 and v_start >= out["min_start_pu"] - 1e-9
            methods.append(
                {
                    "method": label,
                    "current_multiple": mult,
                    "start_kva": round(s_kva, 2),
                    "dip": round(dip, 5),
                    "v_at_start_pu": round(v_start, 5),
                    "network": "passes" if ok else "fails",
                    "cost_usd": 0.0 if cost_key is None else round(float(p[cost_key]) * kw, 2),
                }
            )
        pick = next((m for m in methods if m["network"] == "passes"), None)
        rows.append(
            {
                **base_row,
                "status": "checked",
                "node": node,
                "feeder": None if fid is None else int(fid) + 1,
                "source": "the power house's busbar"
                if tx is None
                else f"its {tx['kva']:g} kVA {'single-phase ' if single_tx else ''}transformer",
                "path_m": round(metres, 1),
                "r_ohm": round(r_ohm, 5),
                "x_ohm": round(x_ohm, 5),
                "v_before_pu": round(v0, 5),
                "methods": methods,
                "network_pick": None if pick is None else pick["method"],
            }
        )
        if p.get("motor_start_fixes"):  # What could start it, and what it costs
            from gisele.core.block7 import starters

            pole = starters.Pole(
                r_ohm,
                x_ohm,
                float(tx["kva"]) if tx and tx.get("kva") else None,
                single_tx,
                v0,
                out["dip_limit"],
                out["min_start_pu"],
                float(serial.b_drop[b]),
            )
            rows[-1]["options"] = starters.options(kw, three, pole, equipment, unit_costs or {}, p)
    out["rows"] = rows
    out["status"] = "network checked"
    return out


def with_surge(
    record: Mapping[str, Any], inverter_kw: float | None, p: Mapping[str, Any], basis: str
) -> dict[str, Any]:
    """The lens step's side of each motor's start: the start plus the site's P50 peak
    against the battery inverter's surge, the method kept (the cheapest that passes both
    the network and the inverter) and the flag with its costed fix."""
    out = {**record, "rows": [dict(r) for r in record.get("rows") or []]}
    surge = None if not inverter_kw else float(inverter_kw) * float(p["inverter_surge_factor"])
    # the load the source carries when the motor starts: the site's hourly peak where the run
    # has its hours, else the network's coincident design load (larger, per-customer peaks)
    peak = record.get("site_peak_kw")
    base = float(peak if peak is not None else record.get("base_load_kw") or 0.0)
    base_kva = base / max(float(p["power_factor"]), 0.05)
    out["surge_base_kva"] = round(base_kva, 3)
    out["inverter_kw"] = None if inverter_kw is None else round(float(inverter_kw), 3)
    out["inverter_basis"] = basis
    out["surge_kva"] = None if surge is None else round(surge, 2)
    out["surge_factor"] = float(p["inverter_surge_factor"])
    flagged = 0
    for row in out["rows"]:
        if row.get("status") != "checked":
            continue
        methods = [dict(m) for m in row["methods"]]
        for m in methods:
            need = float(m["start_kva"]) + base_kva
            m["surge_needed_kva"] = round(need, 2)
            m["inverter"] = "unknown" if surge is None else ("passes" if need <= surge else "fails")
        row["methods"] = methods
        ok = [
            m
            for m in methods
            if m["network"] == "passes" and m["inverter"] in ("passes", "unknown")
        ]
        kept = ok[0] if ok else None
        dol = methods[0]
        what = f"{row['type']} ({row['motor_kw']:g} kW)"
        if kept is not None and kept["method"] == "direct on line":
            row["verdict"] = "passes"
            row["flag"] = None
            row["text"] = (
                f"{what} starts direct on line: a {dol['dip']:.1%} dip at its pole, "
                f"{dol['start_kva']:,.0f} kVA at start"
                + (
                    ""
                    if surge is None
                    else f" plus the site's peak within the inverter's {surge:,.0f} kVA surge"
                )
            )
            row["fix"] = None
        else:
            flagged += 1
            why = []
            if dol["network"] == "fails":
                why.append(f"dip its pole by {dol['dip']:.1%}")
            if dol["inverter"] == "fails":
                why.append(f"ask the inverter for {dol['surge_needed_kva']:,.0f} kVA of surge")
            head = f"{what} would {' and '.join(why)} if started direct on line"
            if kept is not None:
                row["verdict"] = "flagged, fixed"
                row["fix"] = {
                    "method": kept["method"],
                    "cost_usd": kept["cost_usd"],
                    "dip": kept["dip"],
                    "start_kva": kept["start_kva"],
                }
                row["text"] = (
                    f"{head}: a {kept['method']} (about USD {kept['cost_usd']:,.0f}) brings it to "
                    f"a {kept['dip']:.1%} dip and {kept['start_kva']:,.0f} kVA"
                )
            else:
                last = methods[-1]
                need_kw = float(last["surge_needed_kva"]) / float(p["inverter_surge_factor"])
                row["verdict"] = "flagged, no fix on the network"
                row["fix"] = {
                    "method": "a larger battery inverter or a stronger line",
                    "inverter_kw_needed": round(need_kw, 1)
                    if last["inverter"] == "fails"
                    else None,
                    "cost_usd": None,
                }
                row["text"] = (
                    f"{head}, and even a variable-speed drive leaves a {last['dip']:.1%} dip and "
                    f"{last['surge_needed_kva']:,.0f} kVA of surge: it needs a stronger line to "
                    "its pole"
                    + (
                        f" or a battery inverter of about {need_kw:,.0f} kW"
                        if last["inverter"] == "fails"
                        else ""
                    )
                )
            row["flag"] = row["text"]
    out["flagged"] = flagged
    out["status"] = (
        "no motor loads"
        if not out["rows"]
        else ("checked" if surge is not None else "network checked; the inverter is not sized yet")
    )
    return out
