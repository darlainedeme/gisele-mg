"""The contract these tests fix:

- `scripts/peak_multiplier.py`, run once offline, simulates groups of N households from
  the same RAMP archetype definitions behind the stored library (Stevanato 2026, Zenodo doi
  10.5281/zenodo.22832973: the RAMP input workbooks), at one-minute resolution, for N in
  {1, 2, 5, 10, 20, 35, 50, 75, 100, 150, 200, 300, 500}, for the mixes "regional" (the tier
  shares block 3 uses) and "all_level_1" (the extreme), 200 replications. Its function
  `build(ns, mixes, windows, replications, days, seed)` returns the table; same arguments,
  same table, to the byte.
- For each averaging window w in {1, 10, 15} minutes, clock-aligned blocks (as EN 50160's
  10-minute means): ratio = the group's largest w-minute mean over the simulated days / the
  largest of its hourly means. Aligned blocks nest in the hour, so every ratio is at least 1
  and the 1-minute ratio is at least the 10- and the 15-minute one.
- The full table ships with the data layer: `gisele/data/tables/peak_multiplier_ramp_v1.csv`,
  one row per N, mix, window and replication; `gisele.data.peak_multiplier` reads it, fits a
  smooth curve per window and mix (`curve`), and gives block 7 its multiplier
  (`coincidence_for`). Tag "derived, RAMP archetypes".
- The RAMP simulation itself (stage 1, `scripts/ramp_pool.py`) runs in RAMP's own environment
  (rampdemand 0.5 needs pandas below 2), so the seeding test runs stage 2 on a small synthetic pool.
- The switch `block7.peak_multiplier`: "placeholder" (the default until the release's defaults
  flip together: today's 1.6 to 1.0 rule, `profiles.coincidence`), "ramp_10min" (the plan's
  default when on), "ramp_1min", "ramp_15min".

Accept (the plan): the table is reproducible from the seeded script; the regression harness
passes with the switch off (the harness, not these tests).
"""

from __future__ import annotations

import importlib.util
import itertools
from pathlib import Path
from typing import Any

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
NS = (1, 2, 5, 10, 20, 35, 50, 75, 100, 150, 200, 300, 500)
WINDOWS = (1, 10, 15)
MIXES = ("regional", "all_level_1")


def _table() -> Any:
    from gisele.data import peak_multiplier as pm

    return pm.load_table()


def _script() -> Any:
    path = ROOT / "scripts" / "peak_multiplier.py"
    spec = importlib.util.spec_from_file_location("peak_multiplier", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_table_covers_the_plan_grid() -> None:
    t = _table()
    assert {
        "n",
        "mix",
        "window_min",
        "replication",
        "ratio",
        "peak_kw",
        "hourly_peak_kw",
        "ratio_mean_household",
        "mean_household_peak_kw",
        "days",
        "seed",
    } <= set(t.columns)
    assert set(t["n"]) == set(NS)
    assert set(t["window_min"]) == set(WINDOWS)
    assert set(MIXES) <= set(t["mix"])
    per = t.groupby(["n", "mix", "window_min"]).size()
    assert (per == 200).all()


def test_every_ratio_is_at_least_one_and_shorter_windows_peak_higher() -> None:
    t = _table()
    assert (t["ratio"] >= 1.0 - 1e-12).all()
    assert np.allclose(t["ratio"], t["peak_kw"] / t["hourly_peak_kw"])
    w = t.pivot_table(index=["n", "mix", "replication"], columns="window_min", values="ratio")
    assert (w[1] >= w[10] - 1e-12).all() and (w[1] >= w[15] - 1e-12).all()


def test_the_fitted_curves_are_smooth_and_follow_the_table() -> None:
    from gisele.data import peak_multiplier as pm

    t = _table()
    for basis, col in (("group_hourly", "ratio"), ("mean_household", "ratio_mean_household")):
        for mix in MIXES:
            for win in WINDOWS:
                c = pm.curve(win, mix, basis)
                med = t[(t["mix"] == mix) & (t["window_min"] == win)].groupby("n")[col].median()
                for n in NS:
                    assert c(n) >= 1.0
                    assert c(n) == pytest.approx(max(float(med[n]), 1.0), rel=0.10), (
                        basis,
                        mix,
                        win,
                        n,
                    )
                # between the grid points it stays between its neighbours (no overshoot), past 500
                # it holds
                for lo, hi in itertools.pairwise(NS):
                    mid = c((lo * hi) ** 0.5)
                    assert min(c(lo), c(hi)) - 1e-9 <= mid <= max(c(lo), c(hi)) + 1e-9
                assert c(1000) == pytest.approx(c(500)) and c(0) == pytest.approx(c(1))


def test_the_curve_pickles_for_the_design_pool() -> None:
    import pickle

    from gisele.data import peak_multiplier as pm

    c = pm.coincidence_for("ramp_10min")
    back = pickle.loads(pickle.dumps(c))
    assert all(back(n) == c(n) for n in (1, 7, 60, 500))


def _synthetic_pool(seed: int = 3) -> dict[tuple[int, int], np.ndarray]:
    """A small pool shaped as stage 1's: 40 household-days per tier and month, W per minute."""
    rng = np.random.default_rng(seed)
    return {
        (t, m): (rng.random((40, 1440)) < 0.05).astype(np.float32) * 20.0 * t
        for t in range(1, 6)
        for m in range(1, 13)
    }


def test_the_script_is_seeded() -> None:
    mod = _script()
    pool = _synthetic_pool()
    kw = {
        "ns": [1, 5, 20],
        "mixes": ["regional"],
        "windows": list(WINDOWS),
        "replications": 2,
        "days": 3,
    }
    a = mod.build(seed=1, pool=pool, **kw)
    b = mod.build(seed=1, pool=pool, **kw)
    c = mod.build(seed=2, pool=pool, **kw)
    assert a.to_csv(index=False) == b.to_csv(index=False)
    assert a.to_csv(index=False) != c.to_csv(index=False)
    assert (a["ratio"] >= 1.0 - 1e-9).all()
    w = a.pivot_table(index=["n", "replication"], columns="window_min", values="peak_kw")
    assert (w[1] >= w[10] - 1e-9).all() and (w[1] >= w[15] - 1e-9).all()


def test_the_switch_defaults_to_the_placeholder() -> None:
    from gisele.core.block3.profiles import coincidence
    from gisele.core.block7.network import PARAMS
    from gisele.data import peak_multiplier as pm

    p = PARAMS["peak_multiplier"]
    assert p.value == "ramp_10min_mean_household"
    assert {c for c, _ in p.choices} >= {"placeholder", "ramp_1min", "ramp_10min", "ramp_15min"}
    old = pm.coincidence_for("placeholder")
    assert all(old(n) == coincidence(n) for n in range(1, 700))
    new = pm.coincidence_for("ramp_10min")
    assert all(new(n) == pm.curve(10, "regional")(n) for n in NS)
    mean = pm.coincidence_for("ramp_10min_mean_household")
    assert all(mean(n) == pm.curve(10, "regional", "mean_household")(n) for n in NS)


def test_the_provenance_says_derived() -> None:
    from gisele.data import peak_multiplier as pm

    prov = pm.provenance()
    assert prov["tag"] == "derived, RAMP archetypes"
    assert "10.5281/zenodo.22832973" in prov["source"]
    assert prov["script"] == "scripts/peak_multiplier.py"
    assert prov["build"]["replications"] == 200 and prov["build"]["days"] == 365
    assert prov["build"]["pool"]["rampdemand"] == "0.5.0"
