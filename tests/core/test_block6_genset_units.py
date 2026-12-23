"""Block 6's generator is either none or a whole number of real units, behind a block 6 switch that
ships off (`block6.genset_units`).

The count is chosen on the representative days inside the lifetime fixed point and the full year is
solved once with it fixed.

With three sizes and prices per kW falling with size, none-or-next is no longer exact, so the rule
is made exact with a bound (a decision of this build): the capacity-cost frontier of whole-unit
combinations (each capacity at its cheapest combination, dominated ones dropped, capped at the first
capacity at or above the hour's peak need), one LP with the generator free at no capacity cost up to
the cap for L, a lower bound on the rest of the NPC at any capacity, then the frontier's capacities
in increasing cost from none, stopping when a capacity's cost plus L reaches the best NPC found. The
rest of the NPC is nonincreasing in the fixed capacity, so the stop loses nothing. Ties go to fewer
kW.

The earlier energy-preserving shortcut (the hour's energy at a / 0.30 + b) is reported beside it,
never the run's fuel.
"""

from __future__ import annotations

import itertools
import random
import threading
from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import pytest

from gisele.core.block6 import lp
from gisele.core.block6 import supply as s6
from gisele.core.canonical import digest
from gisele.core.types import Tag
from tests.core.test_block6 import CATALOGUE, _inputs, _typical_year

ON = {"block6.genset_units": True}
PER_KW = {**ON, "block6.genset_unit_price": "per_kw"}
# the cap's tolerance wide enough to admit every option: the ranking before block6/26
CAP_OFF = {**ON, "block6.genset_cap_tolerance_kwh": 1e9}
NO_AGEING = {"ws05.asset_ageing_enabled": False}
# how closely a replay at the printed three-decimal sizes reproduces the run's at full precision
PRINTED = 1e-5
SIZES = (7.2, 12.0, 24.0)  # 9, 15 and 30 kVA at 0.8
PRICES = (2469.67, 3087.09, 3704.50)  # The equipment prices, USD2025 a unit
SMALLEST = 7.2
MIN_LOAD = 0.30
A = 0.0357  # the affine curve's no-load term, litres per rated kW per running hour
B = 0.2933  # its slope, litres a kWh

TODAY = {
    "sizes": {
        "pv_kwp": 1128.708,
        "pv_inverter_kw": 940.59,
        "battery_kwh_usable": 1412.841,
        "battery_inverter_kw": 287.2,
        "genset_kw": 94.687,
        "genset_new_kw": 94.687,
        "genset_existing_kept_kw": 0.0,
    },
    "litres_per_year": 31903.961,
    "npc_total": 2485700.8,
    "npc_fuel": 429401.38,
    "lcoe": 0.26814,
    "running_hours": 1392.0,
    "sensitivity_genset_kw": [94.687, 102.061, 82.293, 90.175, 103.373, 95.14, 93.819],
}

PARTS = (
    "sizes",
    "energy_kwh",
    "shares",
    "fuel",
    "battery",
    "genset",
    "npc",
    "unit_costs",
    "sensitivities",
    "frontier",
    "power_floor",
    "solve",
    "notes",
)


def _f(v: Any) -> float:
    return float(v.value)


def _whole(kw: float) -> bool:
    """A whole-number sum of the table's units, none included (to the sizes' 3 decimals)."""
    top = [int(kw // s) + 1 for s in SIZES]
    return any(
        abs(sum(n * s for n, s in zip(ns, SIZES, strict=True)) - kw) < 1e-6
        for ns in itertools.product(*(range(t + 1) for t in top))
    )


def _small(scale: float, **kw: Any) -> s6.SupplyInputs:
    """The test village's load scaled, so the continuous LP buys a generator of a few hundred watts
    to about 95 kW (the LP is close to linear in the load: the sizes scale with it)."""
    loads, _ = _typical_year()
    return _inputs(load_by_year={6: loads[6] * scale}, **kw)


def _recorded(inp: s6.SupplyInputs) -> tuple[s6.SupplyResult, list[dict[str, Any]]]:
    """A run with every LP solve recorded: its hours, the whole-unit options it was handed and the
    capacity it fixed the new generator at. Only this test's thread's solves: these sizings have no
    biomass, so block 6's full-year pool is not used, and a run an earlier test left going in the
    API's run pool calls the same `lp.solve`."""
    calls: list[dict[str, Any]] = []
    real = lp.solve
    me = threading.get_ident()

    def solve(*a: Any, **kw: Any) -> lp.Solution:
        sol = real(*a, **kw)
        if threading.get_ident() == me:
            calls.append(
                {
                    "hours": len(a[0]),
                    "options": kw.get("genset_options"),
                    "fixed_kw": kw.get("genset_fixed_kw"),
                }
            )
        return sol

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(s6.lp, "solve", solve)
        result = s6.run_supply(inp)
    return result, calls


# ------------------------------------------------------------------ the table and the switch


def test_the_unit_table_is_three_priced_units_tagged_placeholder() -> None:
    """Mozambique delivery, duty, VAT and installation not in them), provisional."""
    assert s6.GENSET_POWER_FACTOR == 0.8
    table = [(u.kva, u.kw, u.usd_per_unit) for u in s6.GENSET_UNITS]
    assert table == [(9.0, 7.2, 2469.67), (15.0, 12.0, 3087.09), (30.0, 24.0, 3704.50)]
    assert [u.name for u in s6.GENSET_UNITS] == [
        "Perkins XL10P package",
        "Perkins PKAPS-16.5 package",
        "Perkins PKAPS-33 package",
    ]
    for u in s6.GENSET_UNITS:
        assert u.kw == pytest.approx(u.kva * s6.GENSET_POWER_FACTOR)
        assert u.tag == Tag.DEFAULT
        for word in ("Provisional", "placeholder", "17.8887", "Mozambique"):
            assert word in u.source, word
        # the reader's text names no team role and no issue
        assert "06" not in u.source
    assert min(u.kw for u in s6.GENSET_UNITS) == SMALLEST
    assert s6.GENSET_MIN_LOAD == 0.30


def test_the_capacity_cost_frontier_by_hand() -> None:
    """Each capacity at its cheapest combination, a capacity dropped where a larger one costs
    less (two 9 kVA units, 14.4 kW at USD 4,939.34, and 12 + 7.2 kW at 5,556.76 both lose to
    one 30 kVA unit at 3,704.50), capped at the first capacity at or above the need, in
    increasing cost from none."""

    def view(fr: list[s6.GensetCombination]) -> list[tuple[float, float, tuple[float, ...]]]:
        return [(c.kw, round(c.usd, 2), c.units_kw) for c in fr]

    assert view(s6.genset_frontier(30.0)) == [
        (0.0, 0.0, ()),
        (7.2, 2469.67, (7.2,)),
        (12.0, 3087.09, (12.0,)),
        (24.0, 3704.50, (24.0,)),
        (31.2, 6174.17, (24.0, 7.2)),
    ]
    assert [c.kw for c in s6.genset_frontier(40.0)] == [0.0, 7.2, 12.0, 24.0, 31.2, 36.0, 48.0]
    assert [c.kw for c in s6.genset_frontier(13.0)] == [0.0, 7.2, 12.0, 24.0]
    assert [c.kw for c in s6.genset_frontier(7.2)] == [0.0, 7.2]
    assert [c.kw for c in s6.genset_frontier(5.0)] == [0.0, 7.2]
    assert [c.kw for c in s6.genset_frontier(0.0)] == [0.0]
    assert s6.genset_frontier(48.0)[-1].counts == (0, 0, 2)
    # the sensitivity: every unit at the catalogue's per-kW line, so nothing is dominated;
    # equal costs go to the fewer units (one 30 kVA rather than two 15 kVA)
    flat = s6.genset_frontier(30.0, 400.0)
    assert [c.kw for c in flat] == [0.0, 7.2, 12.0, 14.4, 19.2, 21.6, 24.0, 26.4, 28.8, 31.2]
    assert all(c.usd == pytest.approx(400.0 * c.kw) for c in flat)
    assert next(c for c in flat if c.kw == 24.0).counts == (0, 0, 1)
    assert next(c for c in flat if c.kw == 31.2).units_kw == (24.0, 7.2)


def test_the_switch_is_on_by_default_with_its_price_basis_and_minimum_load() -> None:
    """On everywhere, provisional."""
    p = s6.PARAMS
    assert p["genset_units"].value is True
    assert (
        "commercial sizes" in p["genset_units"].basis and "provisional" in p["genset_units"].basis
    )
    assert p["genset_cap_tolerance_kwh"].value == 0.01
    assert p["genset_close_call_share"].value == 0.01
    assert p["genset_unit_price"].value == "units"
    assert {c for c, _ in p["genset_unit_price"].choices} == {"units", "per_kw"}
    assert "provisional installed cost" in p["genset_unit_price"].basis.lower()
    assert "400" in p["genset_unit_price"].basis
    assert p["genset_min_load"].value == 0.30
    assert "minimum load" in p["genset_min_load"].basis
    assert "genset_unit_kva" not in p  # one table of three sizes, not a size to pick
    # block 6's code changed, so its version moved past the affine flip's (block6/12)
    assert int(s6.CODE_VERSION.split("/")[1]) >= 13


def test_off_is_todays_sizing_to_the_digit() -> None:
    """Off, named (on is the default from block6/26): no solve is handed whole-unit options or a
    fixed generator."""
    today, calls = _recorded(_inputs(asset_ageing=NO_AGEING))
    assert calls and all(c["options"] is None and c["fixed_kw"] is None for c in calls)
    assert {k: v.value for k, v in today.sizes.items()} == TODAY["sizes"]
    assert today.fuel["litres_per_year"].value == TODAY["litres_per_year"]
    assert today.npc["total"].value == TODAY["npc_total"]
    assert today.npc["fuel"].value == TODAY["npc_fuel"]
    assert today.lcoe_usd_kwh is not None and today.lcoe_usd_kwh.value == TODAY["lcoe"]
    assert today.genset["running_hours_per_year"].value == TODAY["running_hours"]
    assert [x.genset_kw for x in today.sensitivities] == TODAY["sensitivity_genset_kw"]
    assert set(today.genset_units) == {"on"}
    assert today.genset_units["on"].value is False
    assert today.parameters["genset_units"].value is False
    assert today.parameters["genset_units"].tag == Tag.USER


def test_the_default_is_the_whole_unit_run() -> None:
    """With nothing named, a run sizes whole units: the same figures as naming them on,
    with the switch's tag the only difference (block6/26)."""
    base = _inputs()
    default = s6.run_supply(replace(base, assumptions={}))
    named = s6.run_supply(replace(base, assumptions={"block6.genset_units": True}))
    assert default.parameters["genset_units"].value is True
    assert default.parameters["genset_units"].tag == Tag.DEFAULT
    assert named.parameters["genset_units"].tag == Tag.USER
    for part in PARTS:
        assert digest(getattr(default, part)) == digest(getattr(named, part)), part
    assert default.genset_units["on"].value is True


# ------------------------------------------------------------------ the rule, by hand

DAY = np.arange(24)
SUN = np.clip(np.sin((DAY - 6) / 12 * np.pi), 0.0, None)
# 1 kW all day and 3 kW from 18:00 to 22:00, three days: two sunny, one cloudy, scaled
BASE = np.tile(np.where((DAY >= 18) & (DAY < 22), 3.0, 1.0), 3)
TECH = lp.Technology(eta_charge=0.95, eta_discharge=0.95, c_rate=0.5)


@dataclass(frozen=True)
class Case:
    scale: float  # the load, times the base
    dim: float  # the cloudy day's sun, a share of the first day's
    cloudy_days: float  # the days of the year the cloudy day stands for
    energy: float  # the generator's energy NPC per kWh a year
    cap: float  # the cap on unserved energy
    floor_kw: float | None  # the power floor
    weighted: bool  # representative days, or 72 hours in a row
    per_kw: bool  # the catalogue's USD 400/kW line instead of 06's unit prices
    expect: tuple[int, int, int]  # the MILP's units of 7.2, 12 and 24 kW, pinned
    capital_factor: float = 1.0  # NPC per USD of equipment

    @property
    def load(self) -> np.ndarray:
        return BASE * self.scale

    @property
    def prices(self) -> tuple[float, ...]:
        return tuple(400.0 * s for s in SIZES) if self.per_kw else PRICES

    def unit(self) -> lp.UnitNPC:
        """The LP's own per-kW generator price is the catalogue line (USD 400/kW): what the
        continuous LP, today's, sizes on."""
        return lp.UnitNPC(
            pv_kwp=1500.0,
            battery_kwh=400.0,
            battery_inverter_kw=150.0,
            genset_kw=400.0 * self.capital_factor,
            genset_kept_kw=0.0,
            energy_genset_kwh=self.energy,
            unserved_kwh=10.0,
        )

    def cf(self) -> np.ndarray:
        return np.concatenate([SUN, 0.8 * SUN, self.dim * SUN])

    def weights(self) -> np.ndarray | None:
        days = np.array([200.0, 165.0 - self.cloudy_days, self.cloudy_days])
        return days if self.weighted else None

    def frontier(self) -> list[s6.GensetCombination]:
        need = max(float(self.load.max()), self.floor_kw or 0.0)
        return s6.genset_frontier(need, 400.0 if self.per_kw else None)

    def options(self) -> list[lp.GensetOption]:
        return [lp.GensetOption(c.kw, self.capital_factor * c.usd) for c in self.frontier()]

    def solve(self, **kw: Any) -> lp.Solution:
        return lp.solve(
            self.load,
            self.cf(),
            self.unit(),
            TECH,
            self.cap,
            day_weights=self.weights(),
            firm_min_kw=self.floor_kw,
            **kw,
        )

    @property
    def expect_kw(self) -> float:
        return round(sum(n * s for n, s in zip(self.expect, SIZES, strict=True)), 9)


CASES = {
    # the continuous LP buys 0.5 kW; none is cheapest, PV and the battery carry it
    "none": Case(3.0, 0.7, 10.0, 2.0, 0.02, None, True, False, (0, 0, 0)),
    # 1.5 kW: one 9 kVA unit
    "smallest": Case(3.0, 0.5, 10.0, 2.0, 0.02, None, True, False, (1, 0, 0)),
    # 6.6 kW, under the smallest unit, and the 15 kVA unit beats the 9 kVA one
    "12_below_7.2": Case(13.0, 0.5, 30.0, 2.0, 0.02, None, True, False, (0, 1, 0)),
    # 12.6 kW: one 30 kVA unit beats 15 + 9 kVA (19.2 kW, off the frontier) and 15 kVA
    "24_over_12_and_7.2": Case(15.0, 0.3, 10.0, 2.0, 0.02, None, True, False, (0, 0, 1)),
    # 30 kW, the generator carrying most of it: 30 + 9 kVA
    "two_sizes": Case(10.0, 0.3, 10.0, 1.0, 0.02, None, True, False, (1, 0, 1)),
    # a 12 kW floor binds, none is cheapest, and the inverter-charger carries it
    "floor_none": Case(3.0, 0.7, 10.0, 2.0, 0.02, 12.0, True, False, (0, 0, 0)),
    # a 60 kW floor binds; one 30 kVA unit and the inverter-charger carry it
    "floor_unit": Case(13.0, 0.5, 30.0, 2.0, 0.02, 60.0, True, False, (0, 0, 1)),
    # 72 hours in a row, no weights: the generator carries 28.4 kW
    "unweighted": Case(10.0, 0.5, 10.0, 2.0, 0.02, None, False, False, (1, 0, 1)),
    # the per-kW sensitivity on the 24-over case: two 9 kVA units, 14.4 kW
    "per_kw": Case(15.0, 0.3, 10.0, 2.0, 0.02, None, True, True, (2, 0, 0)),
}


def _oracle(pyo: Any, case: Case, counts: tuple[int, ...] | None = None) -> dict[str, Any]:
    """The test's own model, block 6's LP written in Pyomo with an integer count of each of
    the three units (`counts` fixes them) at its NPC: the MILP when free, one point of the
    brute force when fixed. Solved by HiGHS to a zero gap."""
    from pyomo.contrib.appsi.solvers import Highs

    unit = case.unit()
    cf = case.cf()
    load = case.load
    n = len(load)
    t_ = range(n)
    days = case.weights()
    w = np.ones(n) if days is None else np.repeat(days, 24)
    prev = [(t - 1) % n if days is None else (t // 24) * 24 + (t - 1) % 24 for t in t_]
    m = pyo.ConcreteModel()
    m.ppv, m.eb, m.pbi = (pyo.Var(domain=pyo.NonNegativeReals) for _ in range(3))
    m.u = pyo.Var(range(3), domain=pyo.NonNegativeIntegers, bounds=(0, 50))
    if counts is not None:
        for i, c in enumerate(counts):
            m.u[i].fix(c)
    kw = sum(SIZES[i] * m.u[i] for i in range(3))
    m.ch, m.dis, m.soc, m.gen = (pyo.Var(t_, domain=pyo.NonNegativeReals) for _ in range(4))
    m.un = pyo.Var(t_, domain=pyo.NonNegativeReals, bounds=lambda _m, t: (0.0, float(load[t])))
    m.bal = pyo.Constraint(
        t_, rule=lambda m, t: cf[t] * m.ppv + m.dis[t] - m.ch[t] + m.gen[t] + m.un[t] >= load[t]
    )
    m.dyn = pyo.Constraint(
        t_,
        rule=lambda m, t: (
            m.soc[t] == m.soc[prev[t]] + TECH.eta_charge * m.ch[t] - m.dis[t] / TECH.eta_discharge
        ),
    )
    m.smax = pyo.Constraint(t_, rule=lambda m, t: m.soc[t] <= m.eb)
    m.cmax = pyo.Constraint(t_, rule=lambda m, t: m.ch[t] <= m.pbi)
    m.dmax = pyo.Constraint(t_, rule=lambda m, t: m.dis[t] <= m.pbi)
    m.gmax = pyo.Constraint(t_, rule=lambda m, t: m.gen[t] <= kw)
    m.crate = pyo.Constraint(expr=m.pbi <= TECH.c_rate * m.eb)
    m.rel = pyo.Constraint(
        expr=sum(w[t] * m.un[t] for t in t_) <= case.cap * float((w * load).sum())
    )
    if case.floor_kw is not None:
        m.firm = pyo.Constraint(expr=m.pbi + kw >= case.floor_kw)
    m.obj = pyo.Objective(
        expr=unit.pv_kwp * m.ppv
        + unit.battery_kwh * m.eb
        + unit.battery_inverter_kw * m.pbi
        + sum(case.capital_factor * case.prices[i] * m.u[i] for i in range(3))
        + sum(w[t] * (unit.energy_genset_kwh * m.gen[t] + unit.unserved_kwh * m.un[t]) for t in t_)
    )
    opt = Highs()
    opt.config.mip_gap = 0.0
    opt.highs_options = {"threads": 1, "random_seed": 0, "mip_abs_gap": 0.0}
    opt.solve(m)
    return {
        "counts": tuple(round(pyo.value(m.u[i])) for i in range(3)),
        "objective": float(pyo.value(m.obj)),
        "pv_kwp": float(pyo.value(m.ppv)),
        "battery_kwh": float(pyo.value(m.eb)),
        "battery_inverter_kw": float(pyo.value(m.pbi)),
        "unserved_share": float(sum(w[t] * pyo.value(m.un[t]) for t in t_))
        / float((w * load).sum()),
    }


@pytest.fixture(scope="module")
def pyo() -> Any:
    return pytest.importorskip("pyomo.environ")


@pytest.mark.parametrize("name", list(CASES))
def test_the_frontier_rule_is_the_milps_design_and_npc(pyo: Any, name: str) -> None:
    """On hand-built days the fixed-generator LPs over the frontier give the MILP's units
    (free integer counts of all three sizes), sizes and objective, and each candidate's NPC is
    the brute force's at its combination (the oracle lives here, not in the code)."""
    case = CASES[name]
    sol = case.solve(genset_options=case.options())
    best = _oracle(pyo, case)
    assert sol.status == "Optimal"
    assert best["counts"] == case.expect
    assert sol.genset_choice is not None
    assert sol.genset_choice.kw == pytest.approx(case.expect_kw, abs=1e-9)
    assert sol.genset_new_kw == pytest.approx(case.expect_kw, abs=1e-9)
    assert sol.objective == pytest.approx(best["objective"], rel=1e-8)
    for key in ("pv_kwp", "battery_kwh", "battery_inverter_kw"):
        assert getattr(sol, key) == pytest.approx(best[key], abs=1e-6), key
    # the candidates: the frontier in increasing cost from none, each its brute-force NPC
    frontier = {round(c.kw, 6): c for c in case.frontier()}
    cands = sol.genset_candidates
    assert cands and cands[0].kw == 0.0 and cands[0].capital_npc == 0.0
    assert [c.capital_npc for c in cands] == sorted(c.capital_npc for c in cands)
    for c in cands:
        assert c.status == "Optimal" and c.npc is not None and c.rest_npc is not None
        counts = frontier[round(c.kw, 6)].counts
        assert c.npc == pytest.approx(_oracle(pyo, case, counts)["objective"], rel=1e-8)
        assert sol.genset_bound is not None and sol.genset_bound <= c.rest_npc + 1e-6
    assert sol.objective == pytest.approx(min(c.npc for c in cands if c.npc is not None))
    # the floor's row, where the floor binds, is in every candidate's solve
    assert sol.floored is (case.floor_kw is not None)
    if case.floor_kw is not None:
        assert sol.battery_inverter_kw + sol.genset_kw >= case.floor_kw - 1e-6


def test_plain_none_or_next_would_miss_the_milps_units(pyo: Any) -> None:
    """Why the frontier: with prices per kW falling with size the continuous LP's neighbours
    are not where the optimum is. Below the smallest unit the 15 kVA unit wins; between 12
    and 19.2 kW one 30 kVA unit wins over 15 + 9 kVA."""
    below, over = CASES["12_below_7.2"], CASES["24_over_12_and_7.2"]
    assert below.solve().genset_new_kw < SMALLEST
    assert below.solve(genset_options=below.options()).genset_new_kw == 12.0
    assert 12.0 < over.solve().genset_new_kw < 19.2
    assert over.solve(genset_options=over.options()).genset_new_kw == 24.0
    assert 19.2 not in [c.kw for c in over.frontier()]  # 15 + 9 kVA is dominated
    assert _oracle(pyo, over, (1, 1, 0))["objective"] > _oracle(pyo, over)["objective"]


@pytest.mark.parametrize("name", ["12_below_7.2", "two_sizes", "floor_unit"])
def test_the_stop_is_exact_the_rest_of_the_npc_never_rises_with_capacity(
    pyo: Any, name: str
) -> None:
    """The bound's argument, checked by brute force over the whole frontier: the NPC without
    the generator's capital is nonincreasing in the fixed capacity and never below L, so the
    candidates left unevaluated could not have won. The options' order does not matter."""
    case = CASES[name]
    rows = [
        (c.kw, case.capital_factor * c.usd, _oracle(pyo, case, c.counts)["objective"])
        for c in case.frontier()
    ]
    rest = [npc - cap for _, cap, npc in rows]
    for a, b in itertools.pairwise(rest):
        assert b <= a + 1e-6 * max(abs(a), 1.0)
    shuffled = case.options()
    random.Random(226).shuffle(shuffled)
    sol = case.solve(genset_options=shuffled)
    assert sol.genset_bound is not None and sol.genset_bound <= min(rest) + 1e-6
    assert sol.objective == pytest.approx(min(npc for _, _, npc in rows), rel=1e-8)
    assert sol.genset_choice is not None and sol.genset_choice.kw == case.expect_kw
    left = [cap for kw, cap, _ in rows if kw not in [c.kw for c in sol.genset_candidates]]
    assert all(cap + sol.genset_bound >= sol.objective - 1e-6 for cap in left)


def test_without_options_the_lp_is_todays() -> None:
    """No options and no fixed generator: today's LP, row for row and to the last digit; a
    fixed generator is held at its capacity."""
    case = CASES["floor_unit"]
    a = case.solve()
    b = case.solve(genset_options=None, genset_fixed_kw=None)
    assert a.objective == b.objective and a.rows == b.rows and a.cols == b.cols
    for name in ("charge", "discharge", "soc", "genset", "unserved"):
        assert np.array_equal(getattr(a, name), getattr(b, name)), name
    assert b.genset_choice is None and b.genset_bound is None and b.genset_candidates == ()
    fixed = case.solve(genset_fixed_kw=31.2)
    assert fixed.genset_new_kw == 31.2 and fixed.genset_choice is None


def test_the_cap_holds_by_construction_and_pv_takes_a_removed_generators_energy(pyo: Any) -> None:
    """With none allowed and none kept, PV grows to carry the cloudy day; with a little allowed,
    unserved takes up to the cap and PV the rest."""
    for cap in (0.0, 0.002):
        case = Case(3.0, 0.7, 10.0, 2.0, cap, None, True, False, (0, 0, 0), 2.0)
        cont = case.solve()
        sol = case.solve(genset_options=case.options())
        assert 0.0 < cont.genset_new_kw < SMALLEST
        assert sol.genset_choice is not None and sol.genset_choice.kw == 0.0
        w = np.repeat(case.weights(), 24)  # type: ignore[arg-type]
        share = float((w * sol.unserved).sum()) / float((w * case.load).sum())
        assert share <= cap + 1e-9
        assert share == pytest.approx(_oracle(pyo, case)["unserved_share"], abs=1e-9)
        assert sol.pv_kwp > cont.pv_kwp + 1e-3


# ------------------------------------------------------------------ the minimum-load rule


def test_the_energy_preserving_shortcut_by_hand() -> None:
    """The earlier count, kept as a reported column: the units running in an hour are the installed
    units of least total rating that carry it; an hour under 30% of that rating makes its energy at
    a / 0.30 + b litres a kWh, never with the full no-load term. Other hours are the affine count on
    the units running."""
    g = np.array([0.0, 1.0, 2.0, 5.0, 7.2, 8.0, 10.0, 28.0, 31.2])  # a 24 and a 7.2 kW unit
    w = np.array([1.0, 2.0, 1.0, 3.0, 1.0, 1.0, 2.0, 1.0, 1.0])
    out = s6.min_load_litres(g, (24.0, 7.2), w, MIN_LOAD)
    lifted = A / MIN_LOAD + B
    want = np.array(
        [
            0.0,  # stopped
            1.0 * lifted,  # the 7.2 kW unit at 14%, below its minimum
            2.0 * lifted,  # at 28%
            A * 7.2 + B * 5.0,  # at 69%
            A * 7.2 + B * 7.2,  # at full load
            A * 24.0 + B * 8.0,  # the 24 kW unit alone, at 33%
            A * 24.0 + B * 10.0,
            A * 31.2 + B * 28.0,  # both
            A * 31.2 + B * 31.2,
        ]
    )
    np.testing.assert_allclose(out.by_hour, want, rtol=1e-12, atol=1e-12)
    for t in (1, 2):  # never the full no-load term below the minimum
        assert out.by_hour[t] < A * SMALLEST + B * g[t]
    assert out.hours_below_min == 3.0  # the hours at 14% (two days) and 28% (one)
    assert out.running_hours == 12.0
    assert out.kwh == float((w * g).sum())  # the dispatch's energy, unchanged
    assert out.litres == pytest.approx(float((w * want).sum()), rel=1e-12)
    # one 24 kW unit at 5 kW is below its minimum too
    alone = s6.min_load_litres(np.array([5.0, 12.0]), (24.0,), None, MIN_LOAD)
    np.testing.assert_allclose(alone.by_hour, [5.0 * lifted, A * 24.0 + B * 12.0], rtol=1e-12)
    assert alone.hours_below_min == 1.0
    # no minimum and one unit: today's affine recount
    one = np.array([0.0, 0.4, 2.0, 7.2])
    assert s6.min_load_litres(one, (SMALLEST,), None, 0.0).litres == pytest.approx(
        s6.affine_litres(one, SMALLEST), rel=1e-12
    )
    assert s6.min_load_litres(np.zeros(4), (SMALLEST,)).litres == 0.0  # never runs
    assert s6.min_load_litres(one, (SMALLEST,)).hours_below_min == 2.0


def _replay(**kw: Any) -> s6.MinLoadReplay:
    base: dict[str, Any] = {
        "battery_kwh": 0.0,
        "battery_inverter_kw": 0.0,
        "soc_start": (0.0,),
        "eta_charge": 1.0,
        "eta_discharge": 1.0,
        "min_load": MIN_LOAD,
    }
    base.update(kw)
    load = np.asarray(base.pop("load"), dtype=np.float64)
    pv = np.asarray(base.pop("pv", np.zeros(len(load))), dtype=np.float64)
    genset = np.asarray(base.pop("genset"), dtype=np.float64)
    units = base.pop("units", (SMALLEST,))
    return s6.min_load_replay(load, pv, genset, units, **base)


def test_the_replay_lifts_to_the_floor_and_spills_what_no_battery_takes() -> None:
    out = _replay(load=[0.5, 1.0, 5.0, 3.0], pv=[0, 0, 0, 4.0], genset=[0.5, 1.0, 5.0, 0.0])
    floor = MIN_LOAD * SMALLEST  # 2.16 kW
    np.testing.assert_allclose(out.genset_kw, [floor, floor, 5.0, 0.0], atol=1e-12)
    want = [A * SMALLEST + B * floor] * 2 + [A * SMALLEST + B * 5.0, 0.0]
    np.testing.assert_allclose(out.by_hour, want, rtol=1e-12, atol=1e-12)
    assert out.running_hours == 3.0 and out.hours_lifted == 2.0
    # the two lifted hours' surplus and hour 3's PV above the load
    assert out.spilled_kwh == pytest.approx((floor - 0.5) + (floor - 1.0) + 1.0, abs=1e-12)
    assert out.unserved_kwh == 0.0 and out.kwh == pytest.approx(2 * floor + 5.0, abs=1e-12)
    # the three counts the site reports: the replay above today's recount here, and the
    # shortcut below both
    g = np.array([0.5, 1.0, 5.0, 0.0])
    todays = s6.affine_litres(g, SMALLEST)
    shortcut = s6.min_load_litres(g, (SMALLEST,), None, MIN_LOAD).litres
    assert out.litres > todays > shortcut
    assert s6.MIN_LOAD_REPLAY_LABEL == "Minimum load approximated by a fixed-mask replay"


def test_the_replay_stores_the_surplus_and_the_battery_serves_first_later() -> None:
    """The surplus charges the battery within its power and state of charge, carried hour by hour;
    in later hours the battery serves first, the generator never below its floor where its mask runs
    it, and what neither covers in a stopped hour is unserved."""
    out = _replay(
        load=[1.0, 3.0, 3.0, 1.0],
        genset=[1.0, 3.0, 0.0, 1.0],
        battery_kwh=10.0,
        battery_inverter_kw=5.0,
    )
    floor = MIN_LOAD * SMALLEST
    # hour 0: 2.16 made, 1.16 stored; hour 1: the battery gives 0.84 of its 1.16 and the unit
    # stays at its floor; hour 2 (stopped): the battery's last 0.32, 2.68 unserved; hour 3:
    # 1.16 stored again
    np.testing.assert_allclose(out.genset_kw, [floor, floor, 0.0, floor], atol=1e-12)
    np.testing.assert_allclose(out.soc_kwh, [1.16, 0.32, 0.0, 1.16], atol=1e-12)
    np.testing.assert_allclose(out.unserved_kw, [0.0, 0.0, 2.68, 0.0], atol=1e-12)
    assert out.hours_lifted == 3.0 and out.spilled_kwh == pytest.approx(0.0, abs=1e-12)
    assert out.litres == pytest.approx(3 * (A * SMALLEST + B * floor), rel=1e-12)
    # the battery's power and room bound the charge, its efficiency the stored energy
    lossy = _replay(
        load=[1.0],
        genset=[1.0],
        battery_kwh=10.0,
        battery_inverter_kw=0.5,
        eta_charge=0.95,
    )
    assert lossy.soc_kwh[0] == pytest.approx(0.5 * 0.95, abs=1e-12)
    assert lossy.spilled_kwh == pytest.approx(floor - 1.0 - 0.5, abs=1e-12)
    full = _replay(
        load=[1.0], genset=[1.0], battery_kwh=1.0, battery_inverter_kw=5.0, soc_start=(0.6,)
    )
    assert full.soc_kwh[0] == pytest.approx(1.0, abs=1e-12)
    assert full.spilled_kwh == pytest.approx(floor - 1.0 - 0.4, abs=1e-12)


def test_the_replay_starts_more_units_only_where_the_need_asks_and_stops_none() -> None:
    """The units running are the installed units of least total rating that carry the LP's
    output; the replay never starts a unit outside the mask."""
    out = _replay(load=[5.0, 20.0, 30.0, 3.0], genset=[5.0, 20.0, 30.0, 0.0], units=(24.0, 7.2))
    np.testing.assert_allclose(out.genset_kw, [5.0, 20.0, 30.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(
        out.by_hour,
        [A * 7.2 + B * 5.0, A * 24.0 + B * 20.0, A * 31.2 + B * 30.0, 0.0],
        rtol=1e-12,
    )
    assert out.unserved_kw[3] == pytest.approx(3.0)  # stopped in the mask, no battery
    big = _replay(load=[3.0], genset=[3.0], units=(24.0,))
    assert big.genset_kw[0] == pytest.approx(0.3 * 24.0) and big.hours_lifted == 1.0
    assert big.spilled_kwh == pytest.approx(0.3 * 24.0 - 3.0)
    # where the battery has run dry the need exceeds the LP's units: the next set starts
    more = _replay(load=[10.0], genset=[5.0], units=(24.0, 7.2))
    assert more.genset_kw[0] == pytest.approx(10.0)
    assert more.by_hour[0] == pytest.approx(A * 24.0 + B * 10.0, rel=1e-12)


def test_the_replay_restarts_each_representative_day_at_the_lps_state_and_weights_it() -> None:
    out = _replay(
        load=[3.0, 3.0, 3.0, 3.0],
        genset=[0.0, 0.0, 3.0, 3.0],
        battery_kwh=10.0,
        battery_inverter_kw=5.0,
        soc_start=(5.0, 0.0),
        hours_per_block=2,
        weights=np.array([2.0, 2.0, 3.0, 3.0]),
    )
    np.testing.assert_allclose(out.soc_kwh, [2.0, 0.0, 0.0, 0.0], atol=1e-12)
    np.testing.assert_allclose(out.unserved_kw, [0.0, 1.0, 0.0, 0.0], atol=1e-12)
    assert out.unserved_kwh == pytest.approx(2.0)  # one kW short, on a day standing for two
    assert out.running_hours == 6.0
    assert out.litres == pytest.approx(6 * (A * SMALLEST + B * 3.0), rel=1e-12)
    with pytest.raises(ValueError, match="soc_start"):
        _replay(load=[1.0, 1.0], genset=[1.0, 1.0], soc_start=(0.0,), hours_per_block=1)


def test_with_no_minimum_and_no_battery_the_replay_is_todays_recount_for_one_unit() -> None:
    g = np.array([0.0, 0.4, 2.0, 7.2])
    out = _replay(load=g, genset=g, min_load=0.0)
    assert out.litres == pytest.approx(s6.affine_litres(g, SMALLEST), rel=1e-12)
    assert out.hours_lifted == 0.0 and out.spilled_kwh == 0.0
    assert _replay(load=[1.0, 2.0], genset=[0.0, 0.0]).litres == 0.0  # never runs


# ------------------------------------------------------------------ the run


@pytest.fixture(scope="module")
def full_on() -> tuple[s6.SupplyResult, list[dict[str, Any]]]:
    """One 9 kVA unit has the cheapest replayed cost on the days, but its replay leaves 2,823 kWh
    unserved against the cap's 2,458, so it never ranks (block6/26); the days pick 9 plus 30 kVA, 12
    kW next, and the full year keeps 9 plus 30 kVA."""
    return _recorded(_small(0.098, resolution="full", assumptions=ON, asset_ageing=NO_AGEING))


@pytest.fixture(scope="module")
def full_cap_off() -> tuple[s6.SupplyResult, list[dict[str, Any]]]:
    """The same with the cap's tolerance wide open, the ranking before block6/26: on the days one
    9 kVA unit is the cheapest and 9 plus 30 kVA the next; on the full year the second is cheaper,
    so the full-year check swaps them."""
    # ageing off, as in `full_on`: on, its yearly replay adds full-year solves of its own
    return _recorded(_small(0.098, resolution="full", assumptions=CAP_OFF, asset_ageing=NO_AGEING))


@pytest.fixture(scope="module")
def days_on() -> dict[float, s6.SupplyResult]:
    """The test village at 0.5%, 1%, 10% and in full on the representative days, with a renewable
    share of 80% on the frontier, the switch on."""
    cfg = s6.SupplyConfig(frontier=[0.8])
    return {
        scale: s6.run_supply(_small(scale, assumptions=ON, config=cfg))
        for scale in (0.005, 0.01, 0.1, 1.0)
    }


@pytest.fixture(scope="module")
def days_off() -> dict[float, s6.SupplyResult]:
    cfg = s6.SupplyConfig(frontier=[0.8])
    return {scale: s6.run_supply(_small(scale, config=cfg)) for scale in (0.005, 0.01, 0.1, 1.0)}


def _kva_counts(r: s6.SupplyResult) -> list[tuple[float, int]]:
    return [(u["kva"], u["count"]) for u in r.genset_units["combination"]]


def test_on_no_generator_lies_between_none_and_the_smallest_unit(
    days_on: dict[float, s6.SupplyResult], days_off: dict[float, s6.SupplyResult]
) -> None:
    """Off, the LP buys generators of a few hundred watts at the small loads. On, every generator
    the run reports is none or a whole-number sum of the table's units, never under 7.2 kW: the
    sizes, each sensitivity and the frontier."""
    for scale in (0.005, 0.01):
        assert 0.0 < _f(days_off[scale].sizes["genset_kw"]) < SMALLEST, scale
    for scale, r in days_on.items():
        assert r.status == "computed", scale
        kw = _f(r.sizes["genset_new_kw"])
        assert kw == 0.0 or kw >= SMALLEST, scale
        assert _whole(kw), (scale, kw)
        assert _f(r.sizes["genset_kw"]) == kw  # no generator kept: greenfield
        combo = r.genset_units["combination"]
        assert sum(u["count"] * u["kw"] for u in combo) == pytest.approx(kw, abs=1e-6)
        assert _f(r.genset_units["kw"]) == pytest.approx(kw, abs=1e-6)
        for x in r.sensitivities:
            assert _whole(x.genset_kw), (scale, x.parameter, x.case, x.genset_kw)
        for point in r.frontier:
            assert point.feasible and _whole(point.genset_kw or 0.0), (scale, point)
    # ranked on the replayed cost: 0.25 kW and 0.41 kW, none (the 30% floor's fuel outweighs the
    # unit at 0.41 kW, as at the batch's small sites); 9.5 kW, one 9 kVA and one 30 kVA unit (the
    # LP's own pick was one 15 kVA); 94.8 kW, one 15 kVA and eight 30 kVA, 204 kW against the LP's
    # four 30 kVA: a small unit to run at low need and spare capacity the placeholder prices make
    # cheap. At 10% the two picks are a near-tie: one 9 kVA unit won by USD 444.61 of replayed NPC
    # before step 2's O&M base (block6/24), and 9 plus 30 kVA wins by USD 5.22 after it (USD
    # 257,384.07 against 257,389.29)
    assert _kva_counts(days_on[0.005]) == []
    assert _kva_counts(days_on[0.01]) == []
    assert _kva_counts(days_on[0.1]) == [(9.0, 1), (30.0, 1)]
    assert _kva_counts(days_on[1.0]) == [(15.0, 1), (30.0, 8)]


def test_the_cheapest_frontier_capacity_is_kept_and_every_candidate_is_reported(
    days_on: dict[float, s6.SupplyResult],
) -> None:
    """The output names the combination with 06's prices and its equipment price, the cap, and every
    frontier option, each sized at its own capacity (every option solved), with its NPC (capital,
    the rest and the total, the LP's objective with the lost-load penalty in and fuel at the flat
    rate it sizes on) and the replayed cost it is ranked on, in increasing capital from none; the
    chosen one is the cheapest replayed."""
    for scale, r in days_on.items():
        gu = r.genset_units
        assert gu["on"].value is True
        assert gu["price_basis"].value == "units"
        combo = gu["combination"]
        by_kva = {u.kva: u for u in s6.GENSET_UNITS}
        for row in combo:
            assert row["usd_per_unit"] == by_kva[row["kva"]].usd_per_unit
            assert row["name"] == by_kva[row["kva"]].name
        assert _f(gu["equipment_usd"]) == pytest.approx(
            sum(row["count"] * row["usd_per_unit"] for row in combo), abs=0.01
        )
        assert gu["equipment_usd"].tag == Tag.DEFAULT
        assert "Provisional placeholder Perkins" in (gu["equipment_usd"].note or "")
        cands = gu["candidates"]
        assert cands[0]["kw"] == 0.0 and cands[0]["capital_npc_usd"] == 0.0, scale
        caps = [c["capital_npc_usd"] for c in cands]
        assert caps == sorted(caps)
        fuel = _f(gu["fuel_npc_usd_per_litre"])
        lost = _f(gu["lost_load_npc_usd_per_kwh"])
        for c in cands:
            assert c["status"] == "Optimal"
            assert c["npc_usd"] == pytest.approx(c["capital_npc_usd"] + c["rest_npc_usd"], abs=0.02)
            assert _whole(c["kw"]) and c["kw"] <= _f(gu["cap_kw"]) + 1e-9
            # the replayed cost by hand: the flat fuel swapped for the replay's litres, and
            # only the replay's extra unserved energy charged
            extra = max(c["unserved_kwh_replay"] - c["unserved_kwh_lp"], 0.0)
            want = c["npc_usd"] + fuel * (c["litres_replay"] - c["litres_flat"]) + lost * extra
            assert c["replayed_npc_usd"] == pytest.approx(want, rel=1e-6, abs=0.05)
        chosen = [c for c in cands if c["chosen"]]
        assert len(chosen) == 1 and chosen[0]["kw"] == pytest.approx(_f(gu["kw"]))
        # At 10% one 9 kVA unit is then the cheapest replayed (USD 281,907.87) but past the cap,
        # which never ranks (block6/26): the chosen one, 9 plus 30 kVA at USD 282,901.25, is the
        # cheapest within it
        ranked = [c for c in cands if c["within_cap"]]
        assert chosen[0]["replayed_npc_usd"] == min(c["replayed_npc_usd"] for c in ranked)
        assert _whole(_f(gu["cap_kw"]))
        assert "replayed cost" in gu["rank_by"].value
        # every frontier option is solved, none skipped
        assert [c["kw"] for c in cands] == [o.kw for o in s6.genset_frontier(_f(gu["cap_kw"]))]
    assert any(
        n.startswith("whole-unit generator:") and "replayed cost" in n for n in days_on[0.1].notes
    )


def test_block6_prices_the_units_with_its_own_markup_no_new_one(
    days_on: dict[float, s6.SupplyResult],
) -> None:
    """The units enter block 6's NPC where the per-kW line did: 06's equipment price times
    block 6's soft-cost markup and its replacements and salvage at the generator's life, the
    same treatment the catalogue's line gets (block 8 adds duty, VAT and its soft costs, as
    for the line today)."""
    r = days_on[1.0]
    p = s6.values(s6.PARAMS)
    pr = s6.prices(CATALOGUE, p)
    life = _f(r.genset["life_years_used"])
    per_usd = pr.markup * s6.replacement_factor(life, 20, _f(r.discount_rate))
    capital = per_usd * _f(r.genset_units["equipment_usd"])
    assert _f(r.npc["genset_new"]) == pytest.approx(capital, rel=1e-4)
    chosen = next(c for c in r.genset_units["candidates"] if c["chosen"])
    assert chosen["capital_npc_usd"] == pytest.approx(capital, rel=1e-4)
    assert _f(r.unit_costs["npc_per_genset_kw"]) * _f(r.sizes["genset_new_kw"]) == pytest.approx(
        capital, rel=1e-4
    )


def test_the_count_is_chosen_on_the_days_and_the_full_year_checks_the_best_two(
    full_on: tuple[s6.SupplyResult, list[dict[str, Any]]],
) -> None:
    r, calls = full_on
    year = [c for c in calls if c["hours"] == 8760]
    days = [c for c in calls if c["hours"] != 8760]
    assert days and all(c["fixed_kw"] is not None and c["options"] is None for c in days)
    assert 0.0 in {c["fixed_kw"] for c in days}
    check = r.genset_units["full_year_check"]
    other = check["chosen_kw"] if check["swapped"] else check["runner_up_kw"]
    assert sorted(c["fixed_kw"] for c in year) == sorted([check["days_choice_kw"], other])
    assert len(year) == 2 and all(c["options"] is None for c in year)
    assert check["chosen_replayed_npc_usd"] <= check["runner_up_replayed_npc_usd"]
    assert check["chosen_kw"] == pytest.approx(_f(r.sizes["genset_new_kw"]))
    assert check["swapped"] is (check["chosen_kw"] != check["days_choice_kw"])
    assert check["days_choice_kw"] == 31.2 and check["chosen_kw"] == 31.2
    assert check["runner_up_kw"] == 12.0 and not check["swapped"]
    assert [c["kw"] for c in r.genset_units["candidates"] if c["chosen"]] == [31.2]
    small = next(c for c in r.genset_units["candidates"] if c["kw"] == SMALLEST)
    assert small["within_cap"] is False and small["cap_residual_kwh"] < 0
    cc = r.genset_units["close_call"]
    assert cc["basis"] == "the full year" and cc["runner_up_kw"] == 12.0
    assert cc["margin_usd"] == pytest.approx(
        check["runner_up_replayed_npc_usd"] - check["chosen_replayed_npc_usd"], abs=0.01
    )


def test_with_the_cap_wide_open_the_full_year_swaps_the_days_best_two(
    full_cap_off: tuple[s6.SupplyResult, list[dict[str, Any]]],
) -> None:
    """the ranking before block6/26, every option admitted: the days pick one 9 kVA unit
    and the full year solves it beside 9 plus 30 kVA and keeps the second, cheaper there."""
    r, calls = full_cap_off
    check = r.genset_units["full_year_check"]
    year = [c for c in calls if c["hours"] == 8760]
    assert sorted(c["fixed_kw"] for c in year) == sorted([SMALLEST, 31.2])
    assert check["days_choice_kw"] == SMALLEST and check["chosen_kw"] == 31.2
    assert check["swapped"] and check["runner_up_kw"] == SMALLEST
    assert check["runner_up_within_cap"] is True
    assert check["chosen_replayed_npc_usd"] <= check["runner_up_replayed_npc_usd"]
    assert r.genset_units["cap"]["within"] is True


def test_the_full_years_runner_up_is_solved_at_its_own_lifetimes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both full-year options are costed at their own lifetimes (block6/26): the days'
    choice at the fixed point's, `_lifetimes` of its trial in the last pass, and the
    runner-up at `_lifetimes` of its own trial in that pass. With the cap wide open the full
    year keeps the runner-up, which then prints and costs its own lives."""
    real = s6._solve
    calls: list[tuple[tuple[Any, ...], s6.Sizing]] = []
    me = threading.get_ident()  # this test's sizings only, as `_recorded`

    def rec(*a: Any, **kw: Any) -> s6.Sizing:
        x = real(*a, **kw)
        if threading.get_ident() == me:
            calls.append((a, x))
        return x

    monkeypatch.setattr(s6, "_solve", rec)
    r = s6.run_supply(_small(0.098, resolution="full", assumptions=CAP_OFF))
    at = [i for i, (a, x) in enumerate(calls) if len(a[0]) == 8760 and x.combination is not None]
    year = [calls[i] for i in at]
    last_pass = next(x for a, x in reversed(calls[: at[0]]) if x.trials)
    pr, p = year[0][0][3], year[0][0][6]
    by_kw = {round(t.combination.kw, 3): t for t in last_pass.trials if t.combination is not None}
    check = r.genset_units["full_year_check"]
    days_kw, runner_kw = check["days_choice_kw"], check["runner_up_kw"]
    assert check["swapped"] and days_kw == SMALLEST and check["chosen_kw"] == 31.2
    solved = {round(x.combination.kw, 3): a[4] for a, x in year if x.combination is not None}
    assert solved[days_kw] == s6._lifetimes(last_pass, pr, p)
    assert solved[31.2] == s6._lifetimes(by_kw[31.2], pr, p)
    assert solved[31.2] != solved[days_kw]  # the smaller unit runs longer and wears sooner
    assert solved[days_kw].genset_years < solved[31.2].genset_years
    lives = check["lifetimes"]
    assert lives["31.2"]["genset_years"] == pytest.approx(solved[31.2].genset_years, abs=1e-3)
    assert _f(r.genset["life_years_used"]) == pytest.approx(solved[31.2].genset_years, abs=1e-3)
    assert runner_kw == SMALLEST


def test_the_days_choice_past_the_cap_on_the_full_year_never_ranks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The cap holds on the full year too: where the days' choice is past it there and the runner-up
    within, the runner-up is kept, and with no eligible alternative left there is no close call to
    print."""
    within = s6.within_cap

    def past_on_the_year(x: s6.Sizing, p: Any) -> bool:
        if len(x.load) == 8760 and x.combination is not None and x.combination.kw == 31.2:
            return False
        return within(x, p)

    monkeypatch.setattr(s6, "within_cap", past_on_the_year)
    r = s6.run_supply(_small(0.098, resolution="full", assumptions=ON))
    check = r.genset_units["full_year_check"]
    assert check["days_choice_kw"] == 31.2 and check["chosen_kw"] == 12.0
    assert check["swapped"] and check["runner_up_kw"] == 31.2
    assert check["runner_up_within_cap"] is False
    assert _f(r.sizes["genset_new_kw"]) == 12.0
    assert r.genset_units["close_call"] is None


def test_the_minimum_load_rule_counts_the_full_years_diesel(
    full_on: tuple[s6.SupplyResult, list[dict[str, Any]]],
) -> None:
    """The cost, the NPC's fuel line and the emissions follow the replay."""
    r, _ = full_on
    d = r.dispatch
    g = np.asarray(d["genset_kw"], dtype=np.float64)
    soc = np.asarray(d["battery_soc_kwh"], dtype=np.float64)
    units = tuple(next(c["units_kw"] for c in r.genset_units["candidates"] if c["chosen"]))
    replay = s6.min_load_replay(
        np.asarray(d["load_kw"], dtype=np.float64),
        np.asarray(d["pv_available_kw"], dtype=np.float64),
        g,
        units,
        _f(r.sizes["battery_kwh_usable"]),
        _f(r.sizes["battery_inverter_kw"]),
        (float(soc[-1]),),
        min_load=MIN_LOAD,
    )
    ml = r.genset_units["min_load"]
    assert ml["share"].value == MIN_LOAD and ml["method"].value == s6.MIN_LOAD_REPLAY_LABEL
    # the run replays the LP's battery and inverter at full precision (block6/26), this test
    # at the three decimals the output prints, so the totals agree to a part in 100,000
    assert _f(r.fuel["litres_per_year"]) == pytest.approx(replay.litres, rel=PRINTED)
    assert _f(ml["litres_per_year"]) == _f(r.fuel["litres_per_year"])
    todays = s6.affine_litres(g, sum(units))
    assert _f(ml["litres_per_year_todays_recount"]) == pytest.approx(todays, abs=1e-3)
    shortcut = s6.min_load_litres(g, units, None, MIN_LOAD).litres
    assert _f(ml["litres_per_year_shortcut"]) == pytest.approx(shortcut, abs=1e-3)
    assert _f(ml["running_hours_per_year"]) == float((g > 1e-3 * sum(units)).sum())
    assert _f(ml["hours_lifted_per_year"]) == replay.hours_lifted
    assert replay.hours_lifted > 0  # the floor binds somewhere at this site
    assert _f(ml["spilled_kwh_per_year"]) == pytest.approx(replay.spilled_kwh, rel=PRINTED)
    assert _f(ml["kwh_per_year"]) == pytest.approx(replay.kwh, rel=PRINTED)
    load = float(np.asarray(d["load_kw"]).sum())
    assert _f(ml["unserved_share"]) == pytest.approx(replay.unserved_kwh / load, abs=PRINTED)
    lp_un = float(np.asarray(d["unserved_kw"]).sum()) / load
    assert _f(ml["unserved_share_lp"]) == pytest.approx(lp_un, abs=1e-6)
    assert _f(ml["max_unserved_share"]) == 0.02
    af = _f(r.unit_costs["annuity_factor"])
    assert _f(r.npc["fuel"]) == pytest.approx(af * replay.litres * 1.82, rel=PRINTED)
    assert _f(r.emissions["diesel_t_co2_per_year"]) == pytest.approx(
        replay.litres * 2.68 / 1000, abs=1e-3
    )


def test_the_cap_holds_on_the_run_and_pv_takes_a_removed_generators_energy(
    days_on: dict[float, s6.SupplyResult],
    days_off: dict[float, s6.SupplyResult],
    full_on: tuple[s6.SupplyResult, list[dict[str, Any]]],
) -> None:
    """Where the rule removes the generator, PV and the battery are sized again to carry its
    energy."""
    for r in (*days_on.values(), full_on[0]):
        assert _f(r.shares["unserved"]) <= 0.02 + 1e-6
    off, on = days_off[0.005], days_on[0.005]
    assert _f(on.sizes["genset_kw"]) == 0.0 and _f(on.energy_kwh["genset"]) == 0.0
    assert _f(on.sizes["pv_kwp"]) + _f(on.sizes["battery_kwh_usable"]) > _f(
        off.sizes["pv_kwp"]
    ) + _f(off.sizes["battery_kwh_usable"])


def test_the_per_kw_sensitivity_prices_the_same_units_at_the_catalogues_line() -> None:
    """`block6.genset_unit_price` per_kw: the same three units, each at the catalogue's USD 400/kW,
    so no combination is dominated."""
    units = s6.run_supply(_small(0.098, assumptions=ON))
    flat = s6.run_supply(_small(0.098, assumptions=PER_KW))
    assert _f(units.sizes["genset_new_kw"]) == 31.2
    assert _f(flat.sizes["genset_new_kw"]) == 2 * SMALLEST
    for r in (units, flat):
        small = next(c for c in r.genset_units["candidates"] if c["kw"] == SMALLEST)
        assert small["within_cap"] is False
    gu = flat.genset_units
    assert gu["price_basis"].value == "per_kw" and gu["price_basis"].tag == Tag.USER
    assert [(u["kva"], u["count"], u["usd_per_unit"]) for u in gu["combination"]] == [
        (9.0, 2, 2880.0)
    ]
    assert _f(gu["equipment_usd"]) == 5760.0
    # the rate applied is recorded, so the panel prints it rather than a fixed USD 400: a catalogue
    # edit reaches the record
    assert _f(gu["usd_per_kw"]) == 400.0 and gu["usd_per_kw"].unit == "USD/kW"
    assert "usd_per_kw" not in units.genset_units
    assert gu["bank"]["label"] == s6.MULTI_UNIT_LABEL and gu["bank"]["units"] == 2
    assert all(_whole(c["kw"]) for c in gu["candidates"])


def test_a_price_basis_or_minimum_load_out_of_range_is_refused_before_any_solve() -> None:
    def no_solve(*a: Any, **kw: Any) -> lp.Solution:
        raise AssertionError("solved before the parameters were checked")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(s6.lp, "solve", no_solve)
        with pytest.raises(ValueError, match="genset_unit_price"):
            s6.run_supply(_small(0.01, assumptions={**ON, "block6.genset_unit_price": "quote"}))
        grid = s6.SupplyConfig(configuration="grid_connected")
        with pytest.raises(ValueError, match="genset_unit_price"):
            s6.run_supply(_inputs(config=grid, assumptions={"block6.genset_unit_price": "x"}))
        with pytest.raises(ValueError, match="genset_min_load"):
            s6.run_supply(_small(0.01, assumptions={**ON, "block6.genset_min_load": 1.5}))
        for name, bad in (
            ("genset_cap_tolerance_kwh", -1.0),
            ("genset_cap_tolerance_kwh", float("inf")),
            ("genset_close_call_share", 1.0),
        ):
            with pytest.raises(ValueError, match="genset_cap_tolerance_kwh"):
                s6.run_supply(_small(0.01, assumptions={**ON, f"block6.{name}": bad}))


def _iter_values(x: Any) -> Iterator[Any]:
    if isinstance(x, dict):
        for v in x.values():
            yield from _iter_values(v)
    elif isinstance(x, list):
        for v in x:
            yield from _iter_values(v)
    else:
        yield x


def test_on_every_figure_of_the_rule_carries_its_provenance(
    days_on: dict[float, s6.SupplyResult],
) -> None:
    """Principle 2: the switch, the price basis, the capacity, the equipment price, the
    smallest unit, the cap, the ranking rule, its two prices and the minimum-load figures are
    tagged values with a unit where they have one; the combination and the candidates are
    plain rows beside them."""
    gu = days_on[0.1].genset_units
    for key in ("on", "price_basis", "kw", "equipment_usd", "smallest_unit_kw", "cap_kw"):
        assert hasattr(gu[key], "tag"), key
    for key in ("rank_by", "fuel_npc_usd_per_litre", "lost_load_npc_usd_per_kwh"):
        assert hasattr(gu[key], "tag"), key
    for key, v in gu["min_load"].items():
        assert hasattr(v, "tag"), key
    assert gu["kw"].unit == "kW" and gu["equipment_usd"].unit == "USD"
    assert _f(gu["smallest_unit_kw"]) == SMALLEST
    assert all(not hasattr(v, "tag") for v in _iter_values(gu["combination"]))
    assert all(not hasattr(v, "tag") for v in _iter_values(gu["candidates"]))


def test_with_the_flat_fuel_curve_the_rank_is_the_lps_npc() -> None:
    r = s6.run_supply(_small(0.1, assumptions={**ON, "block6.genset_fuel_curve": "flat"}))
    gu = r.genset_units
    assert gu["rank_by"].value == s6.RANK_BY_LP
    cands = gu["candidates"]
    assert all(c["replayed_npc_usd"] == c["npc_usd"] and c["litres_replay"] is None for c in cands)
    chosen = next(c for c in cands if c["chosen"])
    assert chosen["npc_usd"] == min(c["npc_usd"] for c in cands)


def test_versions() -> None:
    # B1 keys block6/41, printed only with a hydro scheme to size; group 3's 40 elsewhere
    assert s6.CODE_VERSION == "block6/50" and s6.GROUP3_OUTPUT_VERSION == "block6/40"
    assert s6.OFF_OUTPUT_VERSION == "block6/37"
    assert s6.TIE_OUTPUT_VERSION == "block6/39"


def test_the_unserved_share_names_its_dispatch_and_the_replays_sits_beside_it() -> None:
    """Each figure now carries its dispatch basis, and with a replay the replay's share is stored
    beside the sizing's, on the cap's own load."""
    r = s6.run_supply(_small(0.098, assumptions=ON))
    sizing = r.shares["unserved"]
    assert sizing.note == s6.UNSERVED_SIZING and "any load" in sizing.note
    replay = r.shares["unserved_replay"]
    assert replay.note == s6.UNSERVED_REPLAY and "reliability cap" in replay.note
    cap = r.genset_units["cap"]
    share = cap["unserved_kwh"] / (cap["cap_kwh"] / cap["cap_share"])
    assert abs(_f(replay) - share) < 1e-6
    # the replay holds the generator to its minimum load, so it never serves more
    assert _f(replay) >= _f(sizing) - 1e-9
    off = s6.run_supply(_small(0.098))
    assert "unserved_replay" not in off.shares or off.genset_units["on"].value is True


def test_a_failed_full_year_solve_never_ranks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only an optimal solve ranks; where neither solved, the days' choice stands, unranked."""
    from types import SimpleNamespace

    def solve(status: str, kw: float, npc: float) -> SimpleNamespace:
        return SimpleNamespace(sol=SimpleNamespace(status=status), kw=kw, npc=npc, replay=None)

    monkeypatch.setattr(s6, "within_cap", lambda x, p: True)
    monkeypatch.setattr(s6, "replayed_npc", lambda x, money, p: x.npc)
    monkeypatch.setattr(s6, "_kw", lambda x: x.kw)
    failed = solve("Infeasible", 33.0, 1.0)  # a failed solve's leftover objective, lowest
    runner = solve("Optimal", 16.5, 5000.0)
    kept, other = s6.full_year_keep(failed, runner, None, {})  # type: ignore[arg-type]
    assert kept is runner and other is failed
    both_fail = solve("Infeasible", 16.5, 0.5)
    kept, other = s6.full_year_keep(failed, both_fail, None, {})  # type: ignore[arg-type]
    assert kept is failed and other is both_fail
