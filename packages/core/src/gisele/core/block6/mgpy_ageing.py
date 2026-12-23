"""Asset ageing constraints applied by the bridge only while asset ageing is on."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np

from gisele.core.block6 import ageing


def attach(instance: Any, spec: Mapping[str, Any]) -> None:
    """Keep new nameplate sizes in investment; fade each cohort in the dispatch."""
    from pyomo.environ import value

    m = instance
    milp = bool(value(m.MILP_Formulation))
    units = m.RES_Units_milp if milp else m.RES_Units
    starts: dict[int, int] = {}
    for y, u in m.years_steps:
        starts.setdefault(int(u), int(y))

    def cells(u: int) -> Any:
        return (
            m.Battery_Units[u] * m.Battery_Nominal_Capacity_milp
            if milp
            else m.Battery_Nominal_Capacity[u]
        )

    for y, u in m.years_steps:
        pv = 0
        usable = 0
        for cohort, start in starts.items():
            if start > y:
                continue
            pv_add = units[cohort, 1] - (units[cohort - 1, 1] if cohort > 1 else 0)
            bat_add = cells(cohort) - (cells(cohort - 1) if cohort > 1 else 0)
            factor = float(spec.get("pv_factor", ageing.pv_factor(y - start)))
            health = float(
                spec.get(
                    "battery_factor",
                    spec.get("health", {})
                    .get(str(y), {})
                    .get(str(start), ageing.soh(y - start + 1, 0.0)),
                )
            )
            pv += pv_add * factor
            usable += bat_add * health
        for s in m.scenarios:
            for t in m.periods:
                m.RenewableEnergy[s, y, u, 1, t].set_value(
                    m.RES_Energy_Production[s, y, 1, t]
                    == m.RES_Unit_Energy_Production[s, 1, t] * m.RES_Inverter_Efficiency[1] * pv
                )
                m.MaximumCharge[s, y, u, t].set_value(m.Battery_SOC[s, y, t] <= usable)
                # Cyclic annual SOC prevents a replacement or expansion from donating
                # stored energy. Available capacity is the cohort's end-year SOH.
                previous = m.Battery_SOC[s, y, m.Periods] if t == 1 else m.Battery_SOC[s, y, t - 1]
                m.StateOfCharge[s, y, u, t].set_value(
                    m.Battery_SOC[s, y, t]
                    == previous
                    - m.Battery_Outflow[s, y, t] / m.Battery_Discharge_Battery_Efficiency
                    + m.Battery_Inflow[s, y, t] * m.Battery_Charge_Battery_Efficiency
                )


def ledger(main: Mapping[str, Any], scale: float, calendar: float, cycles: float) -> dict[str, Any]:
    starts: dict[int, int] = {}
    for y, u in main["years_steps"]:
        starts.setdefault(int(u), int(y))
    bat_add = {}
    pv_add = {}
    prev_bat = prev_pv = 0.0
    for u in sorted(starts):
        bat = float(main["battery_wh"][u]) / 1000.0
        pv = float(main["pv_units"][u])
        bat_add[starts[u]] = max(bat - prev_bat, 0.0)
        pv_add[starts[u]] = max(pv - prev_pv, 0.0)
        prev_bat, prev_pv = bat, pv
    discharge = [float(np.sum(row)) * scale / 1000.0 for row in main["series"]["discharge"]]
    # MicroGridsPy models the project's years, the last block 8's horizon: no replacement at its
    # end, where block 8 buys none
    result = ageing.battery_cohorts(
        bat_add, discharge, calendar=calendar, cycles=cycles, horizon=len(discharge)
    )
    result["pv_cohorts"] = [
        {
            "year": y,
            "from_year": start,
            "age": y - start,
            "kwp": kwp,
            "factor": ageing.pv_factor(y - start),
        }
        for y in range(1, len(discharge) + 1)
        for start, kwp in pv_add.items()
        if start <= y
    ]
    return result


def health(result: Mapping[str, Any]) -> dict[str, dict[str, float]]:
    return {
        str(row["year"]): {str(c["from_year"]): c["soh"] for c in row["cohorts"]}
        for row in result["annual"]
    }


def final_spec(result: Mapping[str, Any]) -> dict[str, float]:
    last = result["annual"][-1]
    cells = sum(c["kwh"] for c in last["cohorts"])
    pv = [r for r in result["pv_cohorts"] if r["year"] == last["year"]]
    kwp = sum(r["kwp"] for r in pv)
    return {
        "pv_factor": sum(r["kwp"] * r["factor"] for r in pv) / kwp if kwp > 1e-9 else 1.0,
        "battery_factor": last["usable_kwh"] / cells if cells > 1e-9 else 1.0,
    }
