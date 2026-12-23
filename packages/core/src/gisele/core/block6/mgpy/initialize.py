"""MicroGridsPy's initialisation functions, for one run's inputs.

Ported by hand from MicroGridsPy 2.1 (github.com/MicroGridsPy/MicroGridsPy, commit
1838a6c4b2937a2255223098d14621d2d5a951a6, file Code/Model/Initialize.py), EUPL. Upstream
reads Parameters.dat, Demand.csv and RES_Time_Series.csv when the module is imported and
keeps what it reads in module globals, which one server running many sites cannot do.
Here the same code runs inside `initializers(inputs)`, on the values the run hands in,
and returns the initialisers `Model_Creation` attaches to the parameters. The function
bodies are upstream's, with four changes, each marked `gisele:`:

- the values upstream parses from Parameters.dat with regular expressions come from the
  run's parameter dict (upstream truncates a decimal to its integer part where it reads
  one with a digits-only pattern, which the dict does not need);
- the demand and the renewable series come from the run, never from a CSV; MicroGridsPy's own demand
  archetypes and its NASA POWER fetch stay off, so the run is deterministic and needs no key;
- the demand is looked up in a dict built once rather than in the pandas frame at every
  period (the same values, 175,200 lookups for a 20-year hourly run);
- grid connection is off in GISEle-L's use: a run that turns it on is refused rather than reading a
  grid-availability file.

Upstream authors: Alessandro Onori, Giulia Guidicini, Lorenzo Rinaldi, Nicolò
Stevanato, Francesco Lombardi, Emanuela Colombo (Politecnico di Milano), on the model by
Sergio Balderrama and Sylvain Quoilin.
"""

# ruff: noqa
# mypy: ignore-errors

import logging
from types import SimpleNamespace

import pandas as pd

_logger = logging.getLogger("gisele.core.block6.mgpy")


def _log(*args, **kwargs):
    _logger.debug(" ".join(str(a) for a in args))


def initializers(inputs):
    """The initialisers for one run. `inputs` holds `params`, the values upstream reads
    from Parameters.dat (by parameter name, indexed ones as {index: value}), `demand`, the
    energy demand in Wh per period by year for each scenario ({(scenario, year): [..]}),
    and `res`, the energy of one unit of each renewable source in Wh per period for each
    scenario ({(scenario, source): [..]})."""
    p = inputs["params"]

    # gisele: the values upstream parses from Parameters.dat
    n_scenarios = int(p["Scenarios"])
    n_years = int(p["Years"])
    n_periods = int(p["Periods"])
    n_generators = int(p["Generator_Types"])
    step_duration = int(p["Step_Duration"])
    min_last_step_duration = int(p["Min_Last_Step_Duration"])
    Battery_Independence = int(p["Battery_Independence"])
    Renewable_Penetration = float(p["Renewable_Penetration"])
    Greenfield_Investment = int(p["Greenfield_Investment"])
    Multiobjective_Optimization = int(p["Multiobjective_Optimization"])
    Optimization_Goal = int(p["Optimization_Goal"])
    MILP_Formulation = int(p["MILP_Formulation"])
    Generator_Partial_Load = int(p["Generator_Partial_Load"])
    Plot_Max_Cost = int(p["Plot_Max_Cost"])
    RE_Supply_Calculation = int(p["RE_Supply_Calculation"])
    Demand_Profile_Generation = int(p["Demand_Profile_Generation"])
    Fuel_Specific_Cost_Calculation = int(p["Fuel_Specific_Cost_Calculation"])
    Fuel_Specific_Cost_Import = int(p["Fuel_Specific_Cost_Import"])
    Grid_Connection = int(p["Grid_Connection"])
    Grid_Availability_Simulation = int(p["Grid_Availability_Simulation"])
    year_grid_connection = int(p["Year_Grid_Connection"])
    Model_Components = int(p["Model_Components"])
    WACC_Calculation = int(p["WACC_Calculation"])
    cost_of_equity = float(p["cost_of_equity"])
    cost_of_debt = float(p["cost_of_debt"])
    tax = float(p["tax"])
    equity_share = float(p["equity_share"])
    debt_share = float(p["debt_share"])
    Discount_Rate_default = float(p["Real_Discount_Rate"])
    Fuel_Specific_Start_Cost = [float(p["Fuel_Specific_Start_Cost"][g]) for g in range(1, n_generators + 1)]
    Fuel_Specific_Cost_Rate = [float(p["Fuel_Specific_Cost_Rate"][g]) for g in range(1, n_generators + 1)]

    if Demand_Profile_Generation or RE_Supply_Calculation:
        # gisele: the run hands in its demand and its renewable series
        raise ValueError("MicroGridsPy's demand archetypes and NASA POWER fetch stay off")
    if Grid_Connection:
        raise ValueError("grid connection is off in GISEle-L's use of MicroGridsPy")

    scenario = [i for i in range(1, n_scenarios + 1)]
    year = [i for i in range(1, n_years + 1)]
    period = [i for i in range(1, n_periods + 1)]
    generator = [i for i in range(1, n_generators + 1)]

    # %% This section imports the demand (gisele: from the run, not Demand.csv)

    Demand = pd.DataFrame(
        {
            str((s - 1) * n_years + y): list(inputs["demand"][(s, y)])
            for s in scenario
            for y in year
        },
        index=pd.RangeIndex(1, n_periods + 1),
    )

    # Validate DataFrame dimensions against expected years and periods
    expected_columns = len(year) * len(scenario)
    expected_rows = len(period)
    if Demand.shape[1] < expected_columns:
        raise ValueError(f"Number of columns in the demand ({Demand.shape[1]}) is less than the expected number of years ({expected_columns})")
    if Demand.shape[0] < expected_rows:
        raise ValueError(f"Number of rows in the demand ({Demand.shape[0]}) is less than the expected number of periods ({expected_rows})")

    Electric_Energy_Demand_Series = pd.Series(dtype=float)
    # Iterate over actual column names in the DataFrame
    for col in Demand.columns:
        dum = Demand[col].reset_index(drop=True)
        Electric_Energy_Demand_Series = pd.concat([Electric_Energy_Demand_Series, dum])

    frame = [scenario, year, period]
    index = pd.MultiIndex.from_product(frame, names=['scenario', 'year', 'period'])
    Electric_Energy_Demand = pd.DataFrame(Electric_Energy_Demand_Series)
    Electric_Energy_Demand.index = index

    Electric_Energy_Demand_2 = pd.DataFrame()
    for s in scenario:
        Electric_Energy_Demand_Series_2 = pd.Series(dtype=float)
        for y in year:
            column_name = f'{(s-1)*len(year) + y}'
            if column_name in Demand.columns:
                dum_2 = Demand[column_name].dropna().reset_index(drop=True)
                Electric_Energy_Demand_Series_2 = pd.concat([Electric_Energy_Demand_Series_2, dum_2], ignore_index=True)
        Electric_Energy_Demand_2[s] = Electric_Energy_Demand_Series_2

    index_2 = pd.RangeIndex(1, len(year) * len(period) + 1)
    Electric_Energy_Demand_2.index = index_2

    # gisele: one dict lookup per period instead of a pandas lookup (the same values)
    _demand = {key: float(v) for key, v in Electric_Energy_Demand[0].items()}

    "Electric Demand"
    def Initialize_Demand(model, s, y, t):
        """Initializes electric demand based on the scenario, year, and period."""
        return _demand[(s, y, t)]

    # %% This section imports the renewables time series (gisele: from the run)

    Renewable_Energy = pd.DataFrame(
        {
            (s - 1) * int(p["RES_Sources"]) + r: list(inputs["res"][(s, r)])
            for s in scenario
            for r in range(1, int(p["RES_Sources"]) + 1)
        },
        index=pd.RangeIndex(1, n_periods + 1),
    )

    def Initialize_RES_Energy(model, s, r, t):
        """Initializes renewable energy supply based on the specified scenario, resource, and time period."""
        column = (s - 1) * model.RES_Sources + r
        return float(Renewable_Energy.iloc[t - 1, column - 1])

    # %% This section defines the number of investment steps as well as assigns each year to its corresponding step

    def Initialize_Upgrades_Number(model):
        """Calculates the number of upgrades for the given model."""
        if n_years % step_duration == 0:
            n_upgrades = n_years/step_duration
            return n_upgrades

        else:
            n_upgrades = 1
            for y in range(1, n_years + 1):
                if y % step_duration == 0 and n_years - y > min_last_step_duration:
                    n_upgrades += 1
            return int(n_upgrades)

    def Initialize_YearUpgrade_Tuples(model):
        """Initializes year-upgrade tuples for the model."""
        upgrade_years_list = [1 for i in range(len(model.steps))]
        s_dur = model.Step_Duration
        for i in range(1, len(model.steps)):
            upgrade_years_list[i] = upgrade_years_list[i-1] + s_dur
        yu_tuples_list = [0 for i in model.years]
        if model.Steps_Number == 1:
            for y in model.years:
                yu_tuples_list[y-1] = (y, 1)
        else:
            for y in model.years:
                for i in range(len(upgrade_years_list)-1):
                    if y >= upgrade_years_list[i] and y < upgrade_years_list[i+1]:
                        yu_tuples_list[y-1] = (y, model.steps[i+1])
                    elif y >= upgrade_years_list[-1]:
                        yu_tuples_list[y-1] = (y, len(model.steps))
        _log('\nTime horizon (year,investment-step): ' + str(yu_tuples_list))
        return yu_tuples_list

    # %% This section initializes economic parameters related to the project

    def Initialize_Discount_Rate(model):
        """Calculates and initializes the discount rate for the model."""
        if WACC_Calculation:
            if equity_share == 0:
                discount_rate = cost_of_debt*(1-tax)
            else:
                # Definition of Leverage (L): risk perceived by investors, or viceversa as the attractiveness of the investment to external debtors.
                L = debt_share/equity_share
                discount_rate = cost_of_debt*(1-tax)*L/(1+L) + cost_of_equity*1/(1+L)
                _log("Weighted Average Cost of Capital calculation completed")
        else:
            discount_rate = Discount_Rate_default
        return discount_rate

    # %% This section initializes parameters related to the battery bank

    def Initialize_Battery_Unit_Repl_Cost(model):
        """Initializes the unit replacement cost of the battery based on the model parameters."""
        Unitary_Battery_Cost = model.Battery_Specific_Investment_Cost - model.Battery_Specific_Electronic_Investment_Cost
        return Unitary_Battery_Cost/(model.Battery_Cycles*2*(model.Battery_Depth_of_Discharge))

    def Initialize_Battery_Minimum_Capacity(model, ut):
        """Calculates the minimum capacity required for the battery bank based on the model's demand profile and battery independence criteria."""
        if model.Battery_Independence == 0:
            return 0
        else:
            Periods = model.Battery_Independence*24
            Len = int(model.Periods*model.Years/Periods)
            Grouper = 1
            index = 1
            for i in range(1, Len+1):
                for j in range(1, Periods+1):
                    Electric_Energy_Demand_2.loc[index, 'Grouper'] = Grouper
                    index += 1
                Grouper += 1

            upgrade_years_list = [1 for i in range(len(model.steps))]

            for u in range(1, len(model.steps)):
                upgrade_years_list[u] = upgrade_years_list[u-1] + model.Step_Duration
            if model.Steps_Number == 1:
                Electric_Energy_Demand_Upgrade = Electric_Energy_Demand_2
            else:
                if ut == 1:
                    start = 0
                    Electric_Energy_Demand_Upgrade = Electric_Energy_Demand_2.loc[start: model.Periods*(upgrade_years_list[ut]-1), :]
                elif ut == len(model.steps):
                    start = model.Periods*(upgrade_years_list[ut-1] - 1)+1
                    Electric_Energy_Demand_Upgrade = Electric_Energy_Demand_2.loc[start:, :]
                else:
                    start = model.Periods*(upgrade_years_list[ut-1] - 1)+1
                    Electric_Energy_Demand_Upgrade = Electric_Energy_Demand_2.loc[start: model.Periods*(upgrade_years_list[ut]-1), :]

            Period_Energy = Electric_Energy_Demand_Upgrade.groupby(['Grouper']).sum()
            Period_Average_Energy = Period_Energy.mean()
            Available_Energy = sum(Period_Average_Energy[s]*model.Scenario_Weight[s] for s in model.scenarios)

            return Available_Energy/(model.Battery_Depth_of_Discharge)

    # %% This section initializes parameters related to generators and fuels

    def Initialize_Fuel_Specific_Cost(model, g, y):
        """Initializes the specific cost of fuel for a generator type and a specific year."""
        if Fuel_Specific_Cost_Calculation == 1 and Fuel_Specific_Cost_Import == 1:
            # gisele: the run hands in the yearly price instead of a CSV
            return float(p["Fuel_Specific_Cost_Table"][(g, y)])
        elif Fuel_Specific_Cost_Calculation == 1 and Fuel_Specific_Cost_Import == 0:
            years = range(1, n_years+1)
            fuel_cost_dict = {}
            for gen_type in range(n_generators):
                previous_cost = Fuel_Specific_Start_Cost[gen_type]
                for year_ in years:
                    if year_ == 1:
                        cost = previous_cost
                    else:
                        cost = previous_cost * (1 + Fuel_Specific_Cost_Rate[gen_type])
                    fuel_cost_dict[(gen_type + 1, year_)] = cost
                    previous_cost = cost
            return fuel_cost_dict[(g, y)]

    def Initialize_Fuel_Specific_Cost_1(model, g):
        """Initializes the starting specific cost of fuel for a generator type."""
        return model.Fuel_Specific_Start_Cost[g]

    def Initialize_Generator_Marginal_Cost(model, g, y):
        """Initializes the marginal cost of operation for a generator type when the fuel cost varies annually."""
        if Fuel_Specific_Cost_Calculation == 1:
            return model.Fuel_Specific_Cost[g, y]/(model.Fuel_LHV[g]*model.Generator_Efficiency[g])
        else:
            None

    def Initialize_Generator_Marginal_Cost_1(model, g):
        """Calculates the marginal cost of operation for a generator type with a fixed fuel cost."""
        if Fuel_Specific_Cost_Calculation == 0:
            return model.Fuel_Specific_Cost_1[g]/(model.Fuel_LHV[g]*model.Generator_Efficiency[g])
        else:
            None

    def Initialize_Generator_Start_Cost(model, g, y):
        """Initializes the start-up cost of a generator for a given year (dynamic fuel cost, MILP)."""
        if Fuel_Specific_Cost_Calculation == 1 and MILP_Formulation == 1:
            return model.Generator_Marginal_Cost[g, y]*model.Generator_Nominal_Capacity_milp[g]*model.Generator_pgen[g]
        else:
            None

    def Initialize_Generator_Start_Cost_1(model, g):
        """Initializes the start-up cost of a generator with fixed fuel cost, MILP and partial load."""
        if Fuel_Specific_Cost_Calculation == 0 and MILP_Formulation == 1 and Generator_Partial_Load == 1:
            return model.Generator_Marginal_Cost_1[g]*model.Generator_Nominal_Capacity_milp[g]*model.Generator_pgen[g]
        else:
            None

    def Initialize_Generator_Marginal_Cost_milp(model, g, y):
        """Calculates the marginal cost for a generator under MILP formulation for dynamic fuel cost scenarios."""
        if Fuel_Specific_Cost_Calculation == 1 and MILP_Formulation == 1:
            return ((model.Generator_Marginal_Cost[g, y]*model.Generator_Nominal_Capacity_milp[g])-model.Generator_Start_Cost[g, y])/model.Generator_Nominal_Capacity_milp[g]
        else:
            None

    def Initialize_Generator_Marginal_Cost_milp_1(model, g):
        """Determines the marginal cost for a generator with fixed fuel costs and MILP formulation."""
        if Fuel_Specific_Cost_Calculation == 0 and MILP_Formulation == 1 and Generator_Partial_Load == 1:
            return ((model.Generator_Marginal_Cost_1[g]*model.Generator_Nominal_Capacity_milp[g])-model.Generator_Start_Cost_1[g])/model.Generator_Nominal_Capacity_milp[g]
        else:
            None

    # %% This section initializes parameters related to grid connection (gisele: off)

    def Initialize_Grid_Availability(model, s, y, t):
        """Initializes the grid availability: none, grid connection is off."""
        return 0

    return SimpleNamespace(
        **{name: fn for name, fn in locals().items() if name.startswith("Initialize_")}
    )
