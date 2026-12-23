# 7. Supply

The plant that meets the demand at the lowest cost over 20 years, from solar
panels, batteries, a diesel generator and, where the place allows, wind,
biomass and hydro.

## Two engines

A quick linear program sizes the plant first, and again in every pass of the
tariff loop of step 11. MicroGridsPy 2.1 then sizes the plant once, after the
loop, at the tariff the study settled on. Its plant is the one the pages and
the report show.

The two plants can differ. Figures that still come from the quick sizing say
so where they are shown. In the report's decision page, the figures at the
affordable tariff are the quick sizing's and the design rows are
MicroGridsPy's, and each row is labelled with the engine that sized it.

The run setting `supply_engine` chooses which engine runs where:

| `supply_engine` | What runs |
|---|---|
| `preview` (the default) | the quick sizing in the loop, then MicroGridsPy once after it |
| `preview_only` | the quick sizing alone |
| `mgpy` | MicroGridsPy inside the loop too, but only when the wind, biomass and hydro readings are all off. With any of them on, the quick sizing runs in the loop |

### The quick sizing

It is a linear program on one design year. It minimises the net present cost
over the project:

$$\min\ \sum_t k_t\,x_t + \sum_h w_h\,(k_g\,g_h + k_u\,u_h)$$

with $x_t$ the size of component $t$ (solar field in kWp, battery in usable
kWh, battery inverter and generator in kW), $k_t$ its net present cost per
unit in USD (purchase, replacements less salvage, and fixed operation and
maintenance over the project), $g_h$ the generator's output and $u_h$ the
unserved energy in hour $h$ in kWh, $w_h$ the number of hours of the year that
hour $h$ stands for, and $k_g$ and $k_u$ the net present cost in USD of one kWh
a year of generator output (fuel and running maintenance) and of unserved
energy. It is subject to an hourly balance, a battery with 95% efficiency each
way and a C-rate of 0.5, and unserved energy of 2% at most.

The code writes the program as a sparse matrix and solves it with HiGHS through
the `highspy` package. It uses no modelling library. A Pyomo copy of the same
program exists only in a test, which checks that the two give the same answer.
The program runs on 24 representative days inside the loops and on the full
8,760 hours at the end.

Hydro, wind and biomass are chosen in turn, in that order, each with the
earlier choices held:

1. Hydro. A scheme enters only when the user confirmed it, its bill is complete and it is cheaper than the plant without it. It is then held at its rating.
2. Wind. Whole turbines of one class at a time, up to 100 kW in total, on the wind at the power-house plot.
3. Biomass. Whole gasifier and biogas generators, with the wind choice held.

Wind is sized whenever the wind reading is on and step 6 hands a reading in. A
turbine class enters only when the mean speed at its hub is at least 4.5 m/s.
The site's 5.5 m/s flag from step 6 only adds a note. It does not decide
whether wind is sized.

- The generator comes in the sizes one can buy, and burns 0.0357 litres per rated kW each running hour plus 0.2933 litres per kWh.
- The inverter covers the peak, and the solar field may be 1.2 times the inverter.
- Panels lose output each year and the battery is replaced at 80% of its health. The plant is sized for year 20.
- A second step after year 10 can add equipment when demand grows.

| Name | Value | Unit | Tag | Note |
|---|---|---|---|---|
| `block6.max_unserved_share` | 0.02 | share of energy | D | placeholder |
| `block6.cost_of_lost_load_usd_kwh` | 1.0 | USD/kWh | D | placeholder |
| `block6.battery_eta_charge`, `block6.battery_eta_discharge` | 0.95 | ratio | D | placeholder |
| `block6.battery_c_rate` | 0.5 | kW per kWh | D | placeholder |
| `block6.pv_dc_ac_ratio` | 1.2 | ratio | D | placeholder |
| `block6.genset_fuel_curve` | affine | | D | 0.0357 l per rated kW and running hour plus 0.2933 l/kWh |
| `block6.genset_min_load` | 0.30 | share of a unit's rating | D | provisional |
| `block6.genset_max_life_years` | 15 | years | D | placeholder |
| `block6.second_plant_step_year` | 10 | project year | D | |
| `block6.representative_days` | 24 | days | D | |
| `block6.fuel_sensitivity` | 0.3 | share | D | placeholder |
| `block6.wind_max_kw` | 100 | kW | D | placeholder |

### MicroGridsPy

The engine is a port of MicroGridsPy 2.1 to run without its interface. It has
the same demand, resources, prices and rates as the quick sizing, and it decides
how much to build in steps of five years (`mgpy.step_duration_years`, a
placeholder).

By default MicroGridsPy chooses wind, biomass and hydro itself, together with
the solar field, the battery and the generator (`mgpy.sources` is `joint`). It
works in three moves:

1. It solves with every wind class and biomass generator as a free size, once without hydro and once with each admitted hydro scheme.
2. It lists the whole-machine choices on either side of each free size, in every combination, and adds the quick sizing's own choice as one more candidate.
3. It solves each candidate, from the cheapest up, and keeps the cheapest.

With `mgpy.sources` set to `held` (not the default), wind, biomass and hydro
stay at what the quick sizing chose and MicroGridsPy sizes only the rest.

The last year is then checked on its 8,760 hours with the sizes fixed.

A run takes a few minutes. It happens once for the planner and once for the
investor, whose costs of money differ.

## Results

Sizes, the first year hour by hour, a typical week for each month, unserved
energy, fuel, CO₂ and replacements. The page also shows what changes when diesel
costs 30% more or less, and when panels or batteries cost the low or high price
of the catalogue.

## Limits

- The cost of unserved energy (USD 1 per kWh) and the 2% cap are placeholders. So are the battery efficiency, the C-rate, the ratio of solar field to inverter and the wind cap.
- The two engines differ on purpose. MicroGridsPy sees every year at once and the quick one sees a design year. The plant shown is MicroGridsPy's, while the tariff loop ran on the quick sizing.
- The quick sizing picks hydro, wind and biomass one after the other, so it can miss a mix that a joint choice would find. MicroGridsPy's joint choice covers this for the plant that is shown.
- A stored note on wind in the run's output says the turbines are held at the quick sizing's count at every step. That describes the `held` setting. Under the default, `joint`, MicroGridsPy chooses the count.
- A hydro scheme never enters on modelled flow alone. The user has to confirm it.

## Code

- `packages/core/src/gisele/core/block6/lp.py`: `solve`, `representative_days`
- `packages/core/src/gisele/core/block6/supply.py`: `run_supply`, `hydro_plan`, `wind_plan`, `biomass_plan`
- `packages/core/src/gisele/core/block6/wind_supply.py`, `biomass_supply.py`, `hydro_supply.py`: what each source hands the sizing, and its parameters
- `packages/core/src/gisele/core/block6/mgpy_bridge.py`: the inputs and parameters of the MicroGridsPy run
- `packages/core/src/gisele/core/block6/mgpy_joint.py`: `run_joint`
- `packages/core/src/gisele/core/block6/mgpy/`: the MicroGridsPy port, with `scripts/port_mgpy.py` to rebuild it from upstream
- `packages/api/src/gisele/api/runner.py`: `supply_engine`, `mgpy_after`, `size_supply`, `wind_inputs`
- `tests/core/test_block6.py`: `test_matrix_lp_equals_the_pyomo_port`

## References

- MicroGridsPy 2.1 by Nicolò Stevanato, Alessandro Onori, Riccardo Mereu, Emanuela Colombo and contributors, on the original model by Sergio Balderrama and Sylvain Quoilin. https://github.com/MicroGridsPy/MicroGridsPy
- HiGHS, https://highs.dev
