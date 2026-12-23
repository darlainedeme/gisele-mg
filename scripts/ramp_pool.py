"""Run once, offline, in RAMP's own environment (the record's README: Python 3.11,
rampdemand==0.5.0, pandas==1.5.3, numpy==1.24.4, openpyxl; rampdemand 0.5 fails with pandas 2),
never in the engine's:

    python scripts/ramp_pool.py --inputs <dir>/inputs_ramp_excel/households --out pool.npz \
        --regime OM --zone F3 --per-day 18 --seed 20261209

- **Source:** Stevanato (2026), "Load-demand archetypes for rural users in Sub-Saharan Africa",
  v1.0.0,
  Zenodo, doi 10.5281/zenodo.22832973 (CC BY 4.0): `inputs_ramp_excel.zip`, one RAMP input per
  archetype
  and month (`HH_<regime>_<zone>_T<tier>/month_MM.xlsx`). Read as data by rampdemand's loader; no
  downloaded code runs.
- **One use case per tier and month**, as the archetypes were built: every simulated household of
  that
  tier and month shares the use case's peak time range (RAMP draws it once per use case). Each day
  of the
  month (calendar 2021, as the README's example), `--per-day` households are drawn one by one with
  the
  user's single-profile generator: independent household-days, W per household.
- **Seeded:** Python's and numpy's generators are reset from `--seed`, the tier and the month before
  each
  use case, so the pool is the same on every run with the same RAMP version.
- **Output:** one compressed file, `t<tier>_m<MM>` arrays of shape (days, per_day, 1440) in W
  (float32),
  and `manifest` (JSON): the arguments, the RAMP version, each input file's md5.
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import io
import json
import random
import sys
import time
from pathlib import Path

import numpy as np


def month_pool(xlsx: Path, year: int, month: int, per_day: int, seed: int) -> np.ndarray:
    from ramp import UseCase
    from ramp.core.utils import get_day_type

    random.seed(seed)
    np.random.seed(seed % (2**32))
    last = calendar.monthrange(year, month)[1]
    uc = UseCase(
        name=xlsx.parent.name,
        date_start=f"{year}-{month:02d}-01",
        date_end=f"{year}-{month:02d}-{last:02d}",
    )
    uc.load(str(xlsx))
    uc.initialize(force=True)  # the peak time range from the loaded users
    out = np.zeros((len(uc.days), per_day, 1440), dtype=np.float32)
    for d_idx, day in enumerate(uc.days):
        dtype = get_day_type(day)
        for k in range(per_day):
            prof = np.zeros(1440)
            for user in uc.users:  # one household user class per file; summed if there are more
                prof += user.generate_single_load_profile(d_idx, uc.peak_time_range, dtype)
            out[d_idx, k] = prof
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inputs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--regime", default="OM")
    ap.add_argument("--zone", default="F3")
    ap.add_argument("--tiers", default="1,2,3,4,5")
    ap.add_argument("--months", default="1,2,3,4,5,6,7,8,9,10,11,12")
    ap.add_argument("--per-day", type=int, default=18)
    ap.add_argument("--seed", type=int, default=20261209)
    ap.add_argument("--year", type=int, default=2021)
    a = ap.parse_args()
    import ramp

    arrays: dict[str, np.ndarray] = {}
    md5: dict[str, str] = {}
    t0 = time.perf_counter()
    for tier in (int(x) for x in a.tiers.split(",")):
        for month in (int(x) for x in a.months.split(",")):
            f = Path(a.inputs) / f"HH_{a.regime}_{a.zone}_T{tier}" / f"month_{month:02d}.xlsx"
            md5[f"{f.parent.name}/{f.name}"] = hashlib.md5(f.read_bytes()).hexdigest()
            seed = a.seed * 1000 + tier * 100 + month
            arrays[f"t{tier}_m{month:02d}"] = month_pool(f, a.year, month, a.per_day, seed)
            print(
                f"tier {tier} month {month:02d}: {arrays[f't{tier}_m{month:02d}'].shape}, "
                f"{time.perf_counter() - t0:.0f} s",
                flush=True,
            )
    manifest = {
        "regime": a.regime,
        "zone": a.zone,
        "per_day": a.per_day,
        "seed": a.seed,
        "year": a.year,
        "rampdemand": getattr(ramp, "__version__", "unknown"),
        "python": sys.version.split()[0],
        "record": "doi 10.5281/zenodo.22832973, inputs_ramp_excel.zip "
        "(md5 9f657ba56eb14ba7d6d01bd3037ce6c2)",
        "inputs_md5": md5,
        "unit": "W per household, one minute, local solar time",
    }
    sink = io.BytesIO()
    np.savez_compressed(sink, manifest=np.array(json.dumps(manifest, sort_keys=True)), **arrays)
    Path(a.out).write_bytes(sink.getvalue())
    print(json.dumps({k: v for k, v in manifest.items() if k != "inputs_md5"}), flush=True)


if __name__ == "__main__":
    main()
