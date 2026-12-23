"""The unbalanced three-phase check, a report only.

After the design is final, every single-phase meter goes on a phase and pandapower's
three-phase flow (`runpp_3ph`, asymmetric loads) runs once per stored load case. No conductor
and no cost changes: the balanced design stands, and this says how far a real phase
allocation would move its voltages.

- Allocation, both reported: planned, round-robin A, B, C along each feeder in pole order
  from the source (what a careful crew does); careless, every single-phase meter on a phase
  drawn at random, 20 seeded draws, the median and the worst per feeder.
- A three-phase meter takes a third of its load on each phase. A node's coincident load (as
  the balanced check's) is shared over its meters equally.
- Per feeder: the lowest phase-to-neutral voltage, the voltage unbalance factor (negative
  over positive sequence, %, pandapower's `unbalance_percent`), and whether the lowest phase
  voltage meets the design limit and the country tolerance; a flag above 2% (EN 50160's
  limit for LV supply, tag reference).
- Zero sequence: no manufacturer sheet held. r0 = r1 + 3 r_neutral with the neutral at phase
  section, x0 = 3 x1, c0 = c1: tag placeholder (the plan's rule; c0 our choice, negligible at
  LV). The source is Dyn11 (our choice): a stiff zero-sequence source at the busbar, x0/x1 =
  1 and r0/x0 = 0.1 (placeholders).
- The library's model has no explicit neutral conductor: neutral current is not reported.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np

from gisele.core.block7.catalogue import Conductor
from gisele.core.block7.engine import Design, DesignParams, _PowerNet
from gisele.core.block7.graph import Route

VUF_LIMIT_PCT = 2.0
VUF_SOURCE = (
    "EN 50160 (voltage characteristics of electricity supplied by public networks): supply "
    "voltage unbalance on LV networks within 2% (negative over positive sequence, 10-minute "
    "means, 95% of a week); reference"
)
VECTOR_GROUP = "Dyn11 (our choice): the source busbar a stiff zero-sequence source"
NEUTRAL_NOTE = (
    "the library's three-phase line model has no explicit neutral conductor, so neutral "
    "current is not reported"
)
ZERO_RULE = (
    "no verified zero-sequence sheet found for ABC: r0 = r1 + 3 r_neutral with the neutral at "
    "phase section, x0 = 3 x1, c0 = c1 (our choice; negligible at LV); placeholder. r1 is the "
    "catalogue's, Nexans Olex's conductor DC resistance at 20 C (equal to the sheet); x1 is the "
    "catalogue's 0.10 ohm/km, within the manufacturers' 0.087 to 0.106 by size"
)
SOURCE_X0X = 1.0  # placeholder: the source's zero over positive sequence reactance
SOURCE_R0X0 = 0.1  # placeholder
DRAWS = 20
SEED = 20261209  # our choice: the careless draws are reproducible
PHASES = ("a", "b", "c")


def zero_sequence(c: Conductor) -> dict[str, Any]:
    """The placeholder zero-sequence data of one conductor."""
    return {
        "r0_ohm_km": c.r_ohm_km + 3.0 * c.r_ohm_km,
        "x0_ohm_km": 3.0 * c.x_ohm_km,
        "c0_nf_km": c.c_nf_km,
        "tag": "placeholder",
        "rule": ZERO_RULE,
    }


def pole_order(route: Route, d: Design, fid: int | None = None) -> list[int]:
    """A feeder's connection nodes (every feeder's, feeder by feeder, when `fid` is None)
    from the source outwards: by distance along the route, then node."""
    dist = route.dist_to_root()
    out: list[int] = []
    for f in sorted(d.feeders, key=lambda f: f.fid):
        if fid is not None and f.fid != fid:
            continue
        nodes = sorted({int(n) for n in (*f.loads, *f.ends)}, key=lambda n: (dist[n], n))
        out += nodes
    return out


def allocate(
    order: Sequence[int],
    m1: Mapping[int, int],
    rule: str,
    rng: np.random.Generator | None = None,
) -> dict[int, tuple[int, int, int]]:
    """Single-phase meters per phase at each node: `planned` gives them A, B, C in turn in
    `order`; `careless` draws each meter's phase from `rng`."""
    out: dict[int, tuple[int, int, int]] = {}
    turn = 0
    for n in order:
        k = int(m1.get(n, 0))
        if k <= 0:
            continue
        counts = [0, 0, 0]
        if rule == "planned":
            for _ in range(k):
                counts[turn % 3] += 1
                turn += 1
        elif rule == "careless":
            assert rng is not None, "careless allocation needs a seeded generator"
            for ph in rng.integers(0, 3, size=k):
                counts[int(ph)] += 1
        else:
            raise ValueError(rule)
        out[int(n)] = (counts[0], counts[1], counts[2])
    return out


def flow(
    route: Route,
    d: Design,
    node_load: np.ndarray,
    node_cust: np.ndarray,
    node_m1: np.ndarray,
    node_m3: np.ndarray,
    fam: tuple[Conductor, ...],
    coincidence: Callable[[int], float],
    dp: DesignParams | None = None,
    alloc: Mapping[int, tuple[int, int, int]] | None = None,
    zs_scale: float = 1.0,
) -> dict[str, Any]:
    """One three-phase flow of the design at a load case with the meters on their phases. `zs_scale`
    multiplies the derived zero-sequence r0 and x0. Bus rows in the order of `engine.bus_profile`
    (the source busbar first)."""
    import pandapower as pp

    dp = dp or DesignParams()
    alloc = alloc or {}
    where = {n: f.fid for f in d.feeders for n in (*f.loads, *f.ends)}
    cust: dict[int, float] = {}
    for n, fid in where.items():
        cust[fid] = cust.get(fid, 0.0) + float(node_cust[n])
    coinc = {fid: float(coincidence(max(round(c), 1))) for fid, c in cust.items()}
    pn = _PowerNet(route, d.lines, {}, fam, dp)
    net = pn.net
    zs = [
        {**z, "r0_ohm_km": z["r0_ohm_km"] * zs_scale, "x0_ohm_km": z["x0_ohm_km"] * zs_scale}
        for z in (zero_sequence(c) for c in fam)
    ]
    net.line["r0_ohm_per_km"] = np.array([z["r0_ohm_km"] for z in zs])[pn.cond]
    net.line["x0_ohm_per_km"] = np.array([z["x0_ohm_km"] for z in zs])[pn.cond]
    net.line["c0_nf_per_km"] = np.array([z["c0_nf_km"] for z in zs])[pn.cond]
    net.ext_grid["x0x_max"] = SOURCE_X0X
    net.ext_grid["r0x0_max"] = SOURCE_R0X0
    for n, fid in sorted(where.items(), key=lambda kv: (kv[1], kv[0])):
        p_kw = float(node_load[n]) * coinc[fid]
        if p_kw <= 0:
            continue
        m1, m3 = int(node_m1[n]), int(node_m3[n])
        a1 = alloc.get(n, (0, 0, 0))
        if m1 > 0 and sum(a1) != m1:
            raise ValueError(f"node {n}: {m1} single-phase meters, {sum(a1)} allocated")
        m = m1 + m3
        if m == 0:
            m3, m = 1, 1  # a load with no meter counted: balanced
        each = p_kw / m
        ph = [each * (a1[i] if m1 > 0 else 0) + each * m3 / 3.0 for i in range(3)]
        tan = dp.tan_at(n)
        pp.create_asymmetric_load(
            net,
            bus=pn.bus[(fid, n)],
            p_a_mw=ph[0] / 1000.0,
            p_b_mw=ph[1] / 1000.0,
            p_c_mw=ph[2] / 1000.0,
            q_a_mvar=ph[0] * tan / 1000.0,
            q_b_mvar=ph[1] * tan / 1000.0,
            q_c_mvar=ph[2] * tan / 1000.0,
        )
    keys = sorted(pn.bus.items(), key=lambda kv: kv[1])
    buses = [pn.root_bus, *(b for _k, b in keys)]
    feeder = np.array([-1, *(f for (f, _n), _b in keys)], dtype=np.int64)
    node = np.array([route.root, *(n for (_f, n), _b in keys)], dtype=np.int64)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            pp.runpp_3ph(net, numba=False)
        except Exception as exc:
            return {"status": "does not converge", "detail": type(exc).__name__}
    r3 = net.res_bus_3ph.loc[buses]
    v = r3[["vm_a_pu", "vm_b_pu", "vm_c_pu"]].to_numpy(dtype=np.float64)
    vuf = np.nan_to_num(r3["unbalance_percent"].to_numpy(dtype=np.float64), nan=0.0)
    return {
        "status": "converged",
        "bus_feeder": feeder,
        "bus_node": node,
        "bus_v_pu": v,
        "bus_vuf_pct": vuf,
    }


def feeder_rows(
    out: Mapping[str, Any], d: Design, v_limit: float, country_tolerance: float, offset: int = 0
) -> list[dict[str, Any]]:
    """Per feeder of one three-phase flow (feeders count from 1, after `offset`)."""
    rows = []
    for f in sorted(d.feeders, key=lambda f: f.fid):
        if out.get("status") != "converged":
            rows.append({"feeder": f.fid + 1 + offset, "status": out.get("status")})
            continue
        m = out["bus_feeder"] == f.fid
        if not m.any():
            continue
        v = out["bus_v_pu"][m]
        i, j = np.unravel_index(int(np.argmin(v)), v.shape)
        low = round(float(v[i, j]), 5)
        vuf = round(float(out["bus_vuf_pct"][m].max()), 4)
        rows.append(
            {
                "feeder": f.fid + 1 + offset,
                "lowest_phase_v_pu": low,
                "lowest_phase": PHASES[int(j)],
                "lowest_node": int(out["bus_node"][m][i]),
                "vuf_max_pct": vuf,
                "meets_design_limit": low >= v_limit - 1e-9,
                "meets_country_tolerance": low >= 1.0 - country_tolerance - 1e-9,
                "flag_vuf_above_2pct": vuf > VUF_LIMIT_PCT,
            }
        )
    return rows


def case_report(
    route: Route,
    d: Design,
    node_load: np.ndarray,
    node_cust: np.ndarray,
    node_m1: np.ndarray,
    node_m3: np.ndarray,
    fam: tuple[Conductor, ...],
    coincidence: Callable[[int], float],
    dp: DesignParams,
    v_limit: float,
    country_tolerance: float,
    offset: int = 0,
    seed: int = SEED,
    draws: int = DRAWS,
    zs_scale: float = 1.0,
) -> dict[str, Any]:
    """One load case: the planned allocation's rows and the careless draws' median and
    worst, per feeder."""
    m1 = {int(n): int(node_m1[n]) for n in np.flatnonzero(node_m1 > 0)}

    def rows(alloc: Mapping[int, tuple[int, int, int]]) -> list[dict[str, Any]]:
        out = flow(
            route, d, node_load, node_cust, node_m1, node_m3, fam, coincidence, dp, alloc, zs_scale
        )
        return feeder_rows(out, d, v_limit, country_tolerance, offset)

    planned: dict[int, tuple[int, int, int]] = {}
    for f in d.feeders:
        planned.update(allocate(pole_order(route, d, f.fid), m1, "planned"))
    rng = np.random.default_rng(seed)
    order = pole_order(route, d)
    drawn = [rows(allocate(order, m1, "careless", rng)) for _ in range(draws)]

    def summary(how: str) -> list[dict[str, Any]]:
        out = []
        for k, first in enumerate(drawn[0]):
            ok = [dr[k] for dr in drawn if "lowest_phase_v_pu" in dr[k]]
            if not ok:
                out.append(first)
                continue
            vs = [x["lowest_phase_v_pu"] for x in ok]
            us = [x["vuf_max_pct"] for x in ok]
            v = float(np.median(vs)) if how == "median" else min(vs)
            u = float(np.median(us)) if how == "median" else max(us)
            out.append(
                {
                    "feeder": first["feeder"],
                    "lowest_phase_v_pu": round(v, 5),
                    "vuf_max_pct": round(u, 4),
                    "meets_design_limit": v >= v_limit - 1e-9,
                    "meets_country_tolerance": v >= 1.0 - country_tolerance - 1e-9,
                    "flag_vuf_above_2pct": u > VUF_LIMIT_PCT,
                    "draws_converged": len(ok),
                }
            )
        return out

    return {
        "planned": rows(planned),
        "careless": {
            "draws": draws,
            "seed": seed,
            "median": summary("median"),
            "worst": summary("worst"),
        },
        "single_phase_meters": int(sum(m1.values())),
        "three_phase_meters": int(node_m3.sum()),
    }


def basis() -> dict[str, Any]:
    """What every unbalance report states."""
    return {
        "status": "checked",
        "rule": "report only: the balanced design stands, no conductor or cost changes",
        "allocation": "planned: round-robin A, B, C along each feeder in pole order from the "
        "source; careless: each single-phase meter's phase drawn at random, "
        f"{DRAWS} seeded draws, the median and the worst per feeder",
        "load_split": "a node's coincident load shared over its meters equally; a "
        "three-phase meter a third on each phase",
        "zero_sequence": {"rule": ZERO_RULE, "tag": "placeholder"},
        "source": "the busbar held at 1.0 pu positive sequence; zero sequence x0/x1 "
        f"{SOURCE_X0X}, r0/x0 {SOURCE_R0X0} (placeholders)",
        "vector_group": VECTOR_GROUP,
        "vuf_limit_pct": VUF_LIMIT_PCT,
        "vuf_limit_source": VUF_SOURCE,
        "neutral_note": NEUTRAL_NOTE,
    }


REQUIREMENT = (
    "Construction requirement: single-phase meters are connected "
    "A, B, C in turn along each feeder from the source (planned round-robin), each meter's phase "
    "recorded at connection. The balanced design's voltages assume it; careless connection leaves "
    "the feeder ends lower (the careless rows)"
)


def side_by_side(feeders: Any, report: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Per feeder at the design horizon: the balanced design's lowest voltage beside the
    round-robin's and the careless draws' (tag placeholder: the zero sequence is derived)."""
    case = (report.get("cases") or {}).get("p90_horizon") or {}
    planned = {r.get("feeder"): r for r in case.get("planned") or []}
    med = {r.get("feeder"): r for r in (case.get("careless") or {}).get("median") or []}
    worst = {r.get("feeder"): r for r in (case.get("careless") or {}).get("worst") or []}
    out = []
    for f in feeders:
        label = int(f.feeder) + 1
        out.append(
            {
                "feeder": label,
                "balanced_v_min_pu": f.v_min_pu_horizon,
                "round_robin_lowest_phase_pu": (planned.get(label) or {}).get("lowest_phase_v_pu"),
                "careless_median_pu": (med.get(label) or {}).get("lowest_phase_v_pu"),
                "careless_worst_pu": (worst.get(label) or {}).get("lowest_phase_v_pu"),
                "tag": "placeholder",
            }
        )
    return out
