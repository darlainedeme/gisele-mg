"""Reads the pool of single-household days that stage 1 simulated with RAMP
(`scripts/ramp_pool.py`,
run in RAMP's own environment) and draws groups of N households from it, seeded:

    uv run python scripts/peak_multiplier.py --pool pool_OM_F3.npz \
        --out packages/data/src/gisele/data/tables/peak_multiplier_ramp_v1.csv

- **Groups:** N in {1, 2, 5, 10, 20, 35, 50, 75, 100, 150, 200, 300, 500}; in each replication 500
  households get a tier from the mix (drawn), and group N is the first N of them, so one replication
  gives every N. Each day of the year (2021) every household takes a different day of its tier's
  month
  from the pool (drawn without replacement within the day): RAMP's own independence of households
  and
  days, and its shared peak window within a tier and month.
- **Mixes:** "regional", block 3's desired service levels for AMDA's Eastern and Southern region
  (25, 50,
  100, 200, 500 W at 49, 28, 17, 5, 1%; their RAMP tiers 1 to 5, block3.household_levels); and
  "all_level_1", every household on tier 1.
- **Ratio (the plan's):** for windows of 1, 10 and 15 minutes, clock-aligned blocks, the group's
  largest
  w-minute mean over the year divided by the largest of its hourly means.
- **Also stored, `ratio_mean_household`:** the same peak divided by N times the per-household peak
  block 7
  is given today: each household's tier peak of a 100-household mean series (block 3 takes a
  building's
  peak from its tier shape, which aggregates 100 households), summed over the mix. This is the basis
  block
  7 multiplies c(N) by. The two ratios meet at large N.
- **Seeded:** one integer seed; the same arguments and pool give the same table, byte for byte.
"""

from __future__ import annotations

import argparse
import calendar
import json
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

NS = (1, 2, 5, 10, 20, 35, 50, 75, 100, 150, 200, 300, 500)
WINDOWS = (1, 10, 15)
MIXES: dict[str, tuple[float, ...]] = {
    "regional": (0.49, 0.28, 0.17, 0.05, 0.01),
    "all_level_1": (1.0, 0.0, 0.0, 0.0, 0.0),
}
YEAR = 2021
SEED = 20261209
ARCHETYPE_HOUSEHOLDS = 100  # the library's series aggregate 100 households (the record's README)


def load_pool(path: str | Path) -> dict[tuple[int, int], np.ndarray]:
    """(tier 1..5, month 1..12) -> household-days (P, 1440) in W."""
    z = np.load(path, allow_pickle=False)
    out = {}
    for key in z.files:
        if key.startswith("t") and "_m" in key:
            t, m = key[1:].split("_m")
            a = z[key]
            out[(int(t), int(m))] = a.reshape(-1, a.shape[-1]).astype(np.float32)
    return out


def pool_manifest(path: str | Path) -> dict[str, Any]:
    z = np.load(path, allow_pickle=False)
    return json.loads(str(z["manifest"])) if "manifest" in z.files else {}


def _days(days: int) -> list[int]:
    """Months of the days drawn: every day of the year at 365, else `days` evenly spaced."""
    months = [m for m in range(1, 13) for _ in range(calendar.monthrange(YEAR, m)[1])]
    if days >= len(months):
        return months
    pick = np.linspace(0, len(months) - 1, days).round().astype(int)
    return [months[i] for i in pick]


def _engine_peak_w(
    pool: Mapping[tuple[int, int], np.ndarray],
    shares: Sequence[float],
    months: Sequence[int],
    rng: np.random.Generator,
) -> float:
    """Block 7's per-household peak today, for a mix: each tier's largest hourly mean of a
    100-household
    series, built day by day from the pool as the library was, weighted by the mix."""
    total = 0.0
    for t, share in enumerate(shares, start=1):
        if share <= 0:
            continue
        best = 0.0
        for m in months:
            p = pool[(t, m)]
            k = min(ARCHETYPE_HOUSEHOLDS, len(p))
            mean_day = p[rng.choice(len(p), k, replace=False)].mean(axis=0)
            best = max(best, float(mean_day.reshape(24, 60).mean(axis=1).max()))
        total += share * best
    return total


def build(
    ns: Sequence[int] = NS,
    mixes: Sequence[str] = tuple(MIXES),
    windows: Sequence[int] = WINDOWS,
    replications: int = 200,
    days: int = 365,
    seed: int = SEED,
    pool: Mapping[tuple[int, int], np.ndarray] | str | Path | None = None,
) -> pd.DataFrame:
    """The full table: one row per n, mix, window and replication."""
    if pool is None:
        raise ValueError("stage 1's pool is needed: scripts/ramp_pool.py")
    if not isinstance(pool, Mapping):
        pool = load_pool(pool)
    ns = sorted(int(n) for n in ns)
    nmax = ns[-1]
    starts = [0, *ns[:-1]]
    months = _days(days)
    rows = []
    for mi, mix in enumerate(mixes):
        shares = np.asarray(MIXES[mix], dtype=float)
        eng_w = _engine_peak_w(
            pool,
            shares,
            sorted(set(months)),
            np.random.default_rng(np.random.SeedSequence([seed, mi, 999_999])),
        )
        for rep in range(replications):
            rng = np.random.default_rng(np.random.SeedSequence([seed, mi, rep]))
            tiers = rng.choice(np.arange(1, 6), size=nmax, p=shares / shares.sum())
            rows_of = {t: np.flatnonzero(tiers == t) for t in range(1, 6)}
            best = {w: np.zeros(len(ns)) for w in windows}
            best_h = np.zeros(len(ns))
            h = np.empty((nmax, 1440), dtype=np.float32)
            for m in months:
                for t, idx in rows_of.items():
                    if len(idx):
                        p = pool[(t, m)]
                        h[idx] = p[rng.choice(len(p), len(idx), replace=False)]
                cum = np.cumsum(np.add.reduceat(h, starts, axis=0, dtype=np.float64), axis=0)
                for w in windows:
                    best[w] = np.maximum(
                        best[w], cum.reshape(len(ns), 1440 // w, w).mean(axis=2).max(axis=1)
                    )
                best_h = np.maximum(best_h, cum.reshape(len(ns), 24, 60).mean(axis=2).max(axis=1))
            for k, n in enumerate(ns):
                for w in windows:
                    peak = float(best[w][k])
                    rows.append(
                        {
                            "n": n,
                            "mix": mix,
                            "window_min": w,
                            "replication": rep,
                            "peak_kw": round(peak / 1000.0, 6),
                            "hourly_peak_kw": round(float(best_h[k]) / 1000.0, 6),
                            "ratio": peak / float(best_h[k]) if best_h[k] > 0 else float("nan"),
                            "mean_household_peak_kw": round(n * eng_w / 1000.0, 6),
                            "ratio_mean_household": peak / (n * eng_w)
                            if eng_w > 0
                            else float("nan"),
                            "days": len(months),
                            "seed": seed,
                        }
                    )
    t = pd.DataFrame(rows)
    t["ratio"] = (t["peak_kw"] / t["hourly_peak_kw"]).round(6)
    t["ratio_mean_household"] = (t["peak_kw"] / t["mean_household_peak_kw"]).round(6)
    return t


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pool", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--replications", type=int, default=200)
    ap.add_argument("--days", type=int, default=365)
    ap.add_argument("--seed", type=int, default=SEED)
    a = ap.parse_args()
    t0 = time.perf_counter()
    t = build(replications=a.replications, days=a.days, seed=a.seed, pool=a.pool)
    t.to_csv(a.out, index=False, lineterminator="\n")
    meta = {
        "pool": pool_manifest(a.pool),
        "replications": a.replications,
        "days": a.days,
        "seed": a.seed,
        "rows": len(t),
        "seconds": round(time.perf_counter() - t0, 1),
    }
    Path(a.out).with_suffix(".json").write_text(
        json.dumps(meta, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in meta.items() if k != "pool"}))


if __name__ == "__main__":
    main()
