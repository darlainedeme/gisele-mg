"""The Morris screen.

Method: Morris (1991), pp. 163-165, equation 1, and Campolongo, Cariboni and Saltelli (2007), pp.
1510-1512.

Each factor moves in normalised units u in [0, 1] (x = L + (U - L) u). A trajectory starts
at a random point of the p-level grid {0, 1/(p-1), ..., 1} and moves each factor once, in a
random order, by a step of size delta = p / (2 (p - 1)), up or down: up where only up stays
in [0, 1], down where only down does, and either at random where both do. A step that would
leave [0, 1] is never taken, so no point is clipped onto the grid. Each step gives one
elementary effect, kept with its endpoints and its signed step:

    EE_i = [f(u + step e_i) - f(u)] / step

in the output's units per the factor's whole normalised range. Over a factor's valid effects
the screen reports mu (the mean, signed effects can cancel), mu_star (the mean of the
absolute effects) and sigma (the sample standard deviation, unavailable below two effects).
A point that did not solve gives no effect: the effects that touch it are invalid, never
zero, and the counts say how many.

mu_star is not a variance share, and a large sigma signals curvature or interaction, not which. The
trajectory-cluster resampling below is a D diagnostic with no nominal coverage claim.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np

from gisele.core import quantiles as qs

# 1: the screen on the p-level grid, effects kept with their endpoints and steps, the
# trajectory-cluster resampling diagnostic and the point budget
MORRIS_VERSION = "morris/1"
TOL = 1e-12
LIMITS = (
    "mu_star ranks influence over the chosen ranges; it is not a share of variance and not "
    "the change at an endpoint",
    "a large sigma signals curvature or interaction, without saying which",
    "the resampling envelope is a diagnostic over whole trajectories, with no nominal "
    "coverage: it is not a confidence interval",
    "the ranges are chosen bounds, not probabilities",
)

Point = dict[str, Any]
Evaluate = Callable[[Mapping[str, float]], Point]


def _grid(levels: int) -> tuple[np.ndarray, float]:
    if levels < 2 or levels % 2:
        raise ValueError(f"levels must be even and at least 2, not {levels}")
    return np.linspace(0.0, 1.0, levels), levels / (2.0 * (levels - 1))


def resample_mu_star(
    ee: np.ndarray, ids: Sequence[str], resamples: int, seed: int
) -> dict[str, dict[str, Any]]:
    """The 5th to 95th percentile of mu_star over resamples of whole trajectories (the rows of `ee`,
    NaN where an effect is invalid): each resample draws trajectories with replacement and keeps
    every factor of a drawn trajectory together. A D diagnostic, not a confidence interval."""
    rng = np.random.default_rng(seed)
    t = ee.shape[0]
    out: dict[str, dict[str, Any]] = {}
    draws = [rng.integers(0, t, size=t) for _ in range(resamples)] if t else []
    for j, fid in enumerate(ids):
        stars: list[float] = []
        for idx in draws:
            col = ee[idx, j]
            col = col[np.isfinite(col)]
            if col.size:
                stars.append(float(np.mean(np.abs(col))))
        if len(stars) < 2:
            out[fid] = {"low": None, "high": None, "resamples": len(stars)}
            continue
        out[fid] = {
            "low": qs.quantile(stars, 0.05).value,
            "high": qs.quantile(stars, 0.95).value,
            "resamples": len(stars),
        }
    return out


def screen(
    evaluate: Evaluate,
    ids: Sequence[str],
    trajectories: int,
    levels: int,
    seed: int,
    resamples: int = 0,
    max_points: int | None = None,
) -> dict[str, Any]:
    """The Morris screen of `evaluate` (normalised factors in, a point with "status" and
    "value" out) over `trajectories` random trajectories on a `levels`-level grid."""
    grid, delta = _grid(levels)
    k = len(ids)
    rng = np.random.default_rng(seed)
    effects: list[dict[str, Any]] = []
    attempted = failed = complete = 0
    stop: str | None = None
    ee = np.full((trajectories, k), np.nan)

    def budget_left() -> bool:
        return max_points is None or attempted < max_points

    for t in range(trajectories):
        if not budget_left():
            stop = f"max_points ({max_points}) reached before trajectory {t + 1}"
            break
        u = {fid: float(rng.choice(grid)) for fid in ids}
        order = [ids[i] for i in rng.permutation(k)]
        signs = rng.random(k)  # drawn whole, so a stop never shifts later trajectories
        prev = evaluate(u)
        attempted += 1
        failed += prev.get("status") != "solved"
        whole = True
        for n, fid in enumerate(order):
            if not budget_left():
                stop = f"max_points ({max_points}) reached inside trajectory {t + 1}"
                whole = False
                break
            up, down = u[fid] + delta <= 1.0 + TOL, u[fid] - delta >= -TOL
            step = delta if (up and (not down or signs[n] < 0.5)) else -delta
            nxt = {**u, fid: min(max(u[fid] + step, 0.0), 1.0)}  # rounding only: TOL
            point = evaluate(nxt)
            attempted += 1
            failed += point.get("status") != "solved"
            valid = prev.get("status") == "solved" and point.get("status") == "solved"
            value = (float(point["value"]) - float(prev["value"])) / step if valid else None
            if valid:
                ee[t, ids.index(fid)] = value
            effects.append(
                {
                    "trajectory": t,
                    "factor": fid,
                    "u_from": u[fid],
                    "u_to": nxt[fid],
                    "step": step,
                    "others": {g: u[g] for g in ids if g != fid},
                    "ee": value,
                    "status": "valid"
                    if valid
                    else f"invalid: {prev.get('status')} to {point.get('status')}",
                }
            )
            u, prev = nxt, point
        if not whole:
            break
        complete += 1
    rows: list[dict[str, Any]] = []
    for j, fid in enumerate(ids):
        col = ee[:, j][np.isfinite(ee[:, j])]
        r_valid = int(col.size)
        rows.append(
            {
                "id": fid,
                "r_valid": r_valid,
                "r_attempted": sum(1 for e in effects if e["factor"] == fid),
                "mu": float(col.mean()) if r_valid else None,
                "mu_star": float(np.abs(col).mean()) if r_valid else None,
                "sigma": float(np.std(col, ddof=1)) if r_valid >= 2 else None,
            }
        )
    rows.sort(key=lambda r: (r["mu_star"] is None, -(r["mu_star"] or 0.0)))
    if resamples:
        env = resample_mu_star(ee[:complete] if complete else ee[:0], ids, resamples, seed)
        for r in rows:
            r["mu_star_envelope"] = env[r["id"]]
    valid_n = sum(1 for e in effects if e["status"] == "valid")
    return {
        "status": "incomplete" if stop else "computed",
        "stop": stop,
        "method": "Morris elementary effects on a p-level grid, steps of p / (2 (p - 1)) "
        "in normalised units, never clipped (Morris 1991; Campolongo et al. 2007)",
        "version": MORRIS_VERSION,
        "levels": levels,
        "delta": delta,
        "trajectories": trajectories,
        "seed": seed,
        "factors": rows,
        "effects": effects,
        "counts": {
            "trajectories_complete": complete,
            "points_attempted": attempted,
            "points_failed": failed,
            "effects_attempted": len(effects),
            "effects_valid": valid_n,
            "effects_invalid": len(effects) - valid_n,
        },
        "limits": list(LIMITS),
    }
