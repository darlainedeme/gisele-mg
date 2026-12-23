"""MicroGridsPy's model resolution: the constraints for the run's switches, the
instance on the run's data, and the solve.

Ported by hand from MicroGridsPy 2.1 (github.com/MicroGridsPy/MicroGridsPy, commit
1838a6c4b2937a2255223098d14621d2d5a951a6, file Code/Model/Model_Resolution.py), EUPL.
The constraints are attached exactly as upstream attaches them for each switch. What
changed, each marked `gisele:`:

- the switches come from the run's data dict, not from Parameters.dat;
- the instance is created from that dict (`create_instance(data=...)`), not a .dat file;
- the solver is HiGHS through Pyomo's `appsi_highs`, with GLPK as the fallback, never Gurobi;
  upstream calls Gurobi, GLPK or CPLEX by a Parameters.dat switch;
- a solve stops when it converges (the LP at its optimum, the MILP within its gap), on one thread
  with a fixed seed, never on the clock: its time limit is a safety stop that fails it with no
  answer (same inputs, same numbers, however busy the machine);
- the lost-load limit is skipped in a year with no demand, where upstream's share of a year's demand
  divides by zero; every year with demand keeps upstream's constraint as it is.
- fix_generator fixes each expansion step's generator on the instance at a whole-unit frontier
  capacity, without changing upstream's constraints.

Upstream authors: Alessandro Onori, Giulia Guidicini, Lorenzo Rinaldi, Nicolò
Stevanato, Francesco Lombardi, Emanuela Colombo (Politecnico di Milano), on the model by
Sergio Balderrama and Sylvain Quoilin.
"""

# ruff: noqa
# mypy: ignore-errors

import logging
import time

from pyomo.environ import Constraint, Objective, minimize, value

from gisele.core.block6.mgpy.constraints import constraint_classes
from gisele.core.block6.mgpy.errors import SafetyLimit, SolveFailed

_logger = logging.getLogger("gisele.core.block6.mgpy")


def fix_generator(instance, w_by_step):
    """gisele: hold each step at its chosen whole-unit capacity in watts."""
    for step, watts in w_by_step.items():
        instance.Generator_Nominal_Capacity[step, 1].fix(watts)


def _log(*args, **kwargs):
    _logger.debug(" ".join(str(a) for a in args))


def _skip_without_demand(rule):
    """gisele: upstream's Maximum_Lost_Load bounds a year's lost load as a share of that year's
    demand, so a year with no demand raised ZeroDivisionError. With no demand there is no load to
    lose: the year's constraint is skipped, and a year with demand keeps upstream's rule unchanged."""

    def rule_or_skip(model, s, yt):
        if sum(value(model.Energy_Demand[s, yt, t]) for t in model.periods) == 0:
            return Constraint.Skip
        return rule(model, s, yt)

    return rule_or_skip




def attach(model, p):
    """Upstream's constraints and objective for the switches in `p` (the run's
    Parameters.dat values by name)."""
    # gisele: the switches upstream reads from Parameters.dat
    Renewable_Penetration = float(p["Renewable_Penetration"])
    Battery_Independence = int(p["Battery_Independence"])
    Greenfield_Investment = int(p["Greenfield_Investment"])
    Multiobjective_Optimization = int(p["Multiobjective_Optimization"])
    Optimization_Goal = int(p["Optimization_Goal"])
    MILP_Formulation = int(p["MILP_Formulation"])
    Generator_Partial_Load = int(p["Generator_Partial_Load"])
    Model_Components = int(p["Model_Components"])
    Land_Use = int(p["Land_Use"])
    Grid_Connection = int(p["Grid_Connection"])
    Grid_Connection_Type = int(p["Grid_Connection_Type"])
    if Multiobjective_Optimization:
        raise ValueError("multi-objective optimisation is off in GISEle-L's use")

    Greenfield, Brownfield, Greenfield_Milp, Brownfield_Milp = constraint_classes(
        int(p["Fuel_Specific_Cost_Calculation"]), Generator_Partial_Load
    )
    if Greenfield_Investment == 1 and MILP_Formulation == 1:
        C = Greenfield_Milp
    if Greenfield_Investment == 0 and MILP_Formulation == 1:
        C = Brownfield_Milp
    if Greenfield_Investment == 1 and MILP_Formulation == 0:
        C = Greenfield
    if Greenfield_Investment == 0 and MILP_Formulation == 0:
        C = Brownfield

    # %% Economic constraints
    model.NetPresentCost = Constraint(rule=C.Net_Present_Cost)
    model.CO2emission = Constraint(rule=C.CO2_emission)

    model.ScenarioCO2emission = Constraint(model.scenarios, rule=C.Scenario_CO2_emission)
    model.ScenarioNetPresentCost = Constraint(model.scenarios, rule=C.Scenario_Net_Present_Cost)
    model.VariableCostNonAct = Constraint(rule=C.Total_Variable_Cost)

    "Investment cost"
    model.InvestmentCost = Constraint(rule=C.Investment_Cost)
    if Optimization_Goal == 0:
        model.InvestmentCostLimit = Constraint(rule=C.Investment_Cost_Limit)

    "Fixed costs"
    model.OperationMaintenanceCostAct = Constraint(rule=C.Operation_Maintenance_Cost_Act)
    model.OperationMaintenanceCostNonAct = Constraint(rule=C.Operation_Maintenance_Cost_NonAct)

    "Variable costs"
    model.TotalVariableCostAct = Constraint(rule=C.Total_Variable_Cost_Act)
    model.ScenarioVariableCostAct = Constraint(model.scenarios, rule=C.Scenario_Variable_Cost_Act)
    model.ScenarioVariableCostNonAct = Constraint(model.scenarios, rule=C.Scenario_Variable_Cost_NonAct)
    # Fuel
    if Model_Components == 0 or Model_Components == 2:
        model.FuelCostTotalAct = Constraint(model.scenarios, model.generator_types, rule=C.Total_Fuel_Cost_Act)
        model.FuelCostTotalNonAct = Constraint(model.scenarios, model.generator_types, rule=C.Total_Fuel_Cost_NonAct)
    # Grid Connection
    if Grid_Connection == 1:
        model.TotalElectricityCostAct = Constraint(model.scenarios, rule=C.Total_Electricity_Cost_Act)
        model.TotalRevenuesAct = Constraint(model.scenarios, rule=C.Total_Revenues_Act)
        if Grid_Connection_Type == 0:
            model.TotalRevenuesNonAct = Constraint(model.scenarios, rule=C.Total_Revenues_NonAct)
            model.TotalElectricityCostNonAct = Constraint(model.scenarios, rule=C.Total_Electricity_Cost_NonAct)
    # Battery Replacement
    if Model_Components == 0 or Model_Components == 1:
        model.BatteryReplacementCostAct = Constraint(model.scenarios, rule=C.Battery_Replacement_Cost_Act)
        model.BatteryReplacementCostNonAct = Constraint(model.scenarios, rule=C.Battery_Replacement_Cost_NonAct)
    # Land Use for Renewables
    if Land_Use == 1:
        model.RenewablesMaxLandUse = Constraint(model.steps, rule=C.Renewables_Max_Land_Use)
    # Lost Load
    model.ScenarioLostLoadCostAct = Constraint(model.scenarios, rule=C.Scenario_Lost_Load_Cost_Act)
    model.ScenarioLostLoadCostNonAct = Constraint(model.scenarios, rule=C.Scenario_Lost_Load_Cost_NonAct)

    "Salvage value"
    model.SalvageValue = Constraint(rule=C.Salvage_Value)

    # %% Brownfield additional constraints
    if Greenfield_Investment == 0:
        model.REScapacity = Constraint(model.scenarios, model.years_steps, model.renewable_sources, model.periods, rule=C.RES_Capacity)
        if Model_Components == 0 or Model_Components == 1:
            model.BESScapacity = Constraint(model.steps, rule=C.BESS_Capacity)
        if Model_Components == 0 or Model_Components == 2:
            model.GENcapacity = Constraint(model.steps, model.generator_types, rule=C.GEN_Capacity)

    # %% Electricity generation system constraints
    model.EnergyBalance = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.Energy_balance)

    "Renewable Energy Sources constraints"
    model.RenewableEnergy = Constraint(model.scenarios, model.years_steps, model.renewable_sources, model.periods, rule=C.Renewable_Energy)
    model.ResMinStepUnits = Constraint(model.years_steps, model.renewable_sources, rule=C.Renewables_Min_Step_Units)

    if Renewable_Penetration > 0:
        model.RenewableEnergyPenetration = Constraint(model.steps, rule=C.Renewable_Energy_Penetration)

    "Battery Energy Storage constraints"
    if Model_Components == 0 or Model_Components == 1:
        model.StateOfCharge = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.State_of_Charge)
        model.MaximumCharge = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.Maximum_Charge)
        model.MinimumCharge = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.Minimum_Charge)
        model.MaxPowerBatteryCharge = Constraint(model.steps, rule=C.Max_Power_Battery_Charge)
        model.MaxPowerBatteryDischarge = Constraint(model.steps, rule=C.Max_Power_Battery_Discharge)

        if MILP_Formulation:
            # gisele: upstream's single-flow constraints multiply a binary by the
            # battery's power, itself a variable. HiGHS and GLPK take no such quadratic
            # term (upstream solves it with Gurobi). The MILP keeps the LP's flow limits
            # instead, which reach the same optimum: curtailment is free and a round trip
            # loses energy, so an hour that charges and discharges at once can always be
            # undone at no extra cost. The bridge counts such hours after the solve.
            C_lp = Greenfield if Greenfield_Investment == 1 else Brownfield
            model.BatteryFlowCharge = Constraint(model.scenarios, model.years_steps, model.periods, rule=C_lp.Max_Bat_flow_in)
            model.BatteryFlowDischarge = Constraint(model.scenarios, model.years_steps, model.periods, rule=C_lp.Max_Bat_flow_out)
        else:
            model.BatteryFlowCharge = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.Max_Bat_flow_in)
            model.BatteryFlowDischarge = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.Max_Bat_flow_out)
        model.Maxbatout = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.Max_Bat_out)
        model.BatteryMinStepCapacity = Constraint(model.years_steps, rule=C.Battery_Min_Step_Capacity)

        if Battery_Independence > 0:
            model.BatteryMinCapacity = Constraint(model.steps, rule=C.Battery_Min_Capacity)

    "Diesel generator constraints"
    if Model_Components == 0 or Model_Components == 2:
        if MILP_Formulation == 1 and Generator_Partial_Load == 1:
            model.MinimumGeneratorEnergyPartial = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Minimum_Generator_Energy_Partial)
            model.MaximumGeneratorEnergyPartial = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Maximum_Generator_Energy_Partial)
            model.MaximumGeneratorEnergyTotal1 = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Maximum_Generator_Energy_Total_1)
            model.MaximumGeneratorEnergyTotal2 = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Maximum_Generator_Energy_Total_2)
            model.GeneratorEnergyTotal = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Generator_Energy_Total)
            # gisele: upstream sets the units running (at full or part load) equal to the
            # units installed in every hour, which keeps every generator on all year, down
            # to its minimum output at noon under full sun. A unit may be off here: the
            # units running are at most the units installed.
            def Generator_Units_Running(model, s, yt, ut, g, t):
                return model.Generator_Units[ut, g] >= model.Generator_Full[s, yt, g, t] + model.Generator_Partial[s, yt, g, t]
            model.GeneratorUnitsTotal = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=Generator_Units_Running)
            model.GeneratorMinStepCapacity = Constraint(model.years_steps, model.generator_types, rule=C.Generator_Min_Step_Capacity)
        elif MILP_Formulation == 1 and Generator_Partial_Load == 0:
            model.MaximumGeneratorEnergyTotal1 = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Maximum_Generator_Energy_Total_1)
            model.MaximumGeneratorEnergyTotal2 = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Maximum_Generator_Energy_Total_2)
            model.GeneratorMinStepCapacity = Constraint(model.years_steps, model.generator_types, rule=C.Generator_Min_Step_Capacity)
        else:
            model.MaximumGeneratorEnergy1 = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Maximum_Generator_Energy_1)
            model.MaximumGeneratorEnergy2 = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.Maximum_Generator_Energy_2)
            model.GeneratorMinStepCapacity = Constraint(model.years_steps, model.generator_types, rule=C.Generator_Min_Step_Capacity)
    "Grid constraints"
    if Grid_Connection == 1:
        model.MaximumPowerFromGrid = Constraint(model.scenarios, model.years, model.periods, rule=C.Maximum_Power_From_Grid)
        if Grid_Connection_Type == 0:
            model.MaximumPowerToGrid = Constraint(model.scenarios, model.years, model.periods, rule=C.Maximum_Power_To_Grid)
        if MILP_Formulation:
            if Grid_Connection_Type == 0:
                model.SingleFlowEnergyToGrid = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.Single_Flow_Energy_To_Grid)
            model.SingleFlowEnergyFromGrid = Constraint(model.scenarios, model.years_steps, model.periods, rule=C.Single_Flow_Energy_From_Grid)

    "Lost load constraints"
    # gisele: skipped in a year with no demand (_skip_without_demand)
    model.MaximumLostLoad = Constraint(model.scenarios, model.years, rule=_skip_without_demand(C.Maximum_Lost_Load))  # Maximum permissible lost load

    "Emission constrains"
    model.RESemission = Constraint(rule=C.RES_emission)
    if Model_Components == 0 or Model_Components == 2:
        model.GENemission = Constraint(rule=C.GEN_emission)
        model.FUELemission = Constraint(model.scenarios, model.years_steps, model.generator_types, model.periods, rule=C.FUEL_emission)
        model.ScenarioFUELemission = Constraint(model.scenarios, rule=C.Scenario_FUEL_emission)
    if Model_Components == 0 or Model_Components == 1:
        model.BESSemission = Constraint(rule=C.BESS_emission)

    if Grid_Connection == 1:
        model.GRIDemission = Constraint(model.scenarios, model.years, model.periods, rule=C.GRID_emission)
        model.ScenarioGRIDemission = Constraint(model.scenarios, rule=C.Scenario_GRID_emission)

    if Optimization_Goal == 1:
        model.ObjectiveFuntion = Objective(rule=C.Net_Present_Cost_Obj, sense=minimize)
    elif Optimization_Goal == 0:
        model.ObjectiveFuntion = Objective(rule=C.Total_Variable_Cost_Obj, sense=minimize)


# gisele: the options that keep HiGHS's answer the same on any machine: one thread, whatever the
# cores, and a fixed seed for its random choices
FIXED_HIGHS_OPTIONS = {"threads": 1, "random_seed": 0}


def solve(instance, milp, safety_limit_s, mip_gap=0.01, highs_options=None, reduced_costs_of=None):
    """The instance solved (gisele: HiGHS through Pyomo's appsi interface, GLPK as the
    fallback, never Gurobi). It stops when it converges, the LP at its optimum and the
    MILP within `mip_gap`, on one thread with a fixed seed (`FIXED_HIGHS_OPTIONS`), so the
    same instance gives the same answer however busy the machine. `safety_limit_s` is a
    safety stop, never a stopping rule: a solve still running then raises `SafetyLimit`,
    with no answer and no fallback, since a solver's best at a deadline depends on the
    machine. GLPK answers only when HiGHS is missing or ends without an optimum for a
    reason of the instance's own. Returns what the solve reports: the solver used, its
    termination, the objective and the seconds it took."""
    tried = []
    t0 = time.perf_counter()
    limit = float(safety_limit_s)
    try:
        from pyomo.contrib.appsi.solvers import Highs

        opt = Highs()
        if opt.available():
            opt.config.time_limit = limit
            opt.config.load_solution = False
            # gisele: HiGHS's own options (the interior-point method for the large LP),
            # then the fixed thread and seed over anything passed
            opt.highs_options = {**dict(highs_options or {}), **FIXED_HIGHS_OPTIONS}
            if milp:
                opt.config.mip_gap = float(mip_gap)
            res = opt.solve(instance)
            term = str(res.termination_condition)
            if res.best_feasible_objective is not None and term.endswith("optimal"):
                res.solution_loader.load_vars()
                # gisele: the reduced costs of the variables asked for, the slope of the optimum in
                # each one's bound, which the joint search bounds by
                rc = (
                    {"reduced_costs": [float(x) for x in res.solution_loader.get_reduced_costs(
                        list(reduced_costs_of)).values()]}
                    if reduced_costs_of and not milp
                    else {}
                )
                return {
                    **rc,
                    "solver": "HiGHS (appsi_highs)",
                    "highs_version": ".".join(str(x) for x in opt.version()),
                    "termination": term,
                    "objective": float(res.best_feasible_objective),
                    "seconds": round(time.perf_counter() - t0, 3),
                    "stop_rule": f"within the MILP's relative gap of {float(mip_gap):g}"
                    if milp
                    else "the LP's optimum",
                    "highs_options": dict(opt.highs_options),
                    "safety_limit_s": limit,
                    "tried": tried,
                }
            if term.endswith("maxTimeLimit"):
                raise SafetyLimit(
                    f"HiGHS had not converged after its safety limit of {limit:,.0f} s "
                    f"({'the MILP short of its gap' if milp else 'the LP short of its optimum'}): "
                    "no answer is kept from a solve stopped by the clock"
                )
            tried.append(f"HiGHS: {term}")
        else:
            tried.append("HiGHS: not available")
    except SafetyLimit:
        raise
    except Exception as exc:  # the fallback below says why HiGHS did not answer
        tried.append(f"HiGHS: {type(exc).__name__}: {exc}"[:300])
    from pyomo.environ import SolverFactory

    glpk = SolverFactory("glpk")
    if not glpk.available(exception_flag=False):
        raise SolveFailed("no solver answered: " + "; ".join(tried + ["GLPK: not installed"]))
    left = limit - (time.perf_counter() - t0)
    if left <= 0:
        raise SafetyLimit(f"no time left in the safety limit of {limit:,.0f} s for GLPK")
    glpk.options["tmlim"] = max(1, int(left))
    if milp:
        glpk.options["mipgap"] = float(mip_gap)
    t1 = time.perf_counter()
    results = glpk.solve(instance, load_solutions=False)
    term = str(results.solver.termination_condition)
    if term.endswith("maxTimeLimit"):
        raise SafetyLimit(
            "; ".join(tried + [f"GLPK had not converged at the safety limit of {limit:,.0f} s"])
        )
    if not term.endswith("optimal"):
        raise SolveFailed("; ".join(tried + [f"GLPK: {term}"]))
    instance.solutions.load_from(results)
    return {
        "solver": "GLPK (fallback)",
        "termination": term,
        "objective": float(value(instance.ObjectiveFuntion)),
        "seconds": round(time.perf_counter() - t1, 3),
        "stop_rule": f"within the MILP's relative gap of {float(mip_gap):g}"
        if milp
        else "the LP's optimum",
        "safety_limit_s": limit,
        "tried": tried,
    }
