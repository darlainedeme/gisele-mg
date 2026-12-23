# 4. Demand

Who connects at the offered price, at which service level, and what that adds up
to in each hour of each year.

Tags in the tables: M measured, P proxy, D default, U user. Parameter names are
the keys of the parameter register, without the `block3.` prefix unless another
block is named.

## The offer

The offer has a tariff, a connection fee and a set of service levels.

| Power | Energy a week | Energy a month | Archetype tier |
|---:|---:|---:|---:|
| 25 W | 0.7 kWh | 3.03 kWh | 1 |
| 50 W | 1.4 kWh | 6.07 kWh | 2 |
| 100 W | 3.5 kWh | 15.17 kWh | 3 |
| 200 W | 7 kWh | 30.33 kWh | 4 |
| 500 W | 14 kWh | 60.67 kWh | 5 |

The lowest level follows the Multi-Tier Framework's tier 1 and the next ones the
tier 2 and tier 3 floors. The menu has five levels and is a placeholder until
operators' published menus are compiled.

Energy is converted as coded, with $E_w$ the weekly energy of a level in kWh:

$$E_{month} = E_w \cdot \frac{52}{12}, \qquad E_{year} = 12\,E_{month}, \qquad E_{day} = \frac{E_{month}}{365/12}$$

So 0.7 kWh a week is 0.0997 kWh a day, not 0.1.

When the user enters no offer, the default one is used and tagged D:

| Name | Value | Unit | Tag |
|---|---|---|---|
| tariff | the country table's mini-grid tariff. The utility's standard tariff only when the table has no mini-grid tariff. 0.15 when it has neither | USD per kWh | D |
| connection fee | 0 | USD | D |
| `wiring_usd` | 145 at 2025 prices, a placeholder (the basis quotes about 115 from a survey in rural Tanzania) | USD per connection | D |
| `wiring_payer` | household. With "subsidised", `wiring_subsidy_share` is 0.5, a placeholder | | D |
| instalments | none, the household pays cash | | D |

A household weighs its willingness to pay for a connection against the
effective price, which is the fee plus the wiring it pays itself.

## Wealth score

Each residential building has a wealth score $s$ between 0 and 1. In this step
it moves the monthly budget and nothing else by default.

The score joins two ranks. $p_{cell}$ is the rank of the building's cell of the
relative wealth index among the country's cells, weighted by people. $q$ is the
mid rank of the building's footprint (or of its homestead's roofed area) among
the residential buildings of the same index cell, inside the drawn polygon or
not. The two are joined by a Gaussian copula:

$$z = \rho\,\Phi^{-1}(p_{cell}) + \sqrt{1-\rho^2}\;\Phi^{-1}(q)$$

with $\Phi^{-1}$ the inverse normal distribution and $\rho^2$ the share of
wealth variance that lies between index cells (`block1.wealth_between_share`,
0.5, D, a placeholder). The score $s$ is the percentile of $z$ among the
country's rural people.

A building with no index cell within two cells falls back to the rank of its
footprint within the site. The run prints a warning, because that rank depends
on the polygon drawn. Without the index at all, every building uses the
fallback.

The relative wealth index is licensed CC BY-NC 4.0. It is read from the
Humanitarian Data Exchange with a hash check, kept in a private cache and never
republished.

## Who connects

The study draws each household 200 times (`draws`, with `seed` 20260924). A
draw holds four things:

- the number of households in the building: one more with probability 0.15
  and one fewer with the same probability (`households_jitter`), except where
  the count is fixed (a homestead, or a household that was surveyed),
- the service level the household would like,
- its place $u$ on the connection curve, a uniform number,
- its monthly budget.

The adoption ramp and the growth rates are fixed per scenario, not drawn.

**The level it would like** is drawn from fixed regional shares. There is no
table of synthetic households and no appliance set per household, and the
wealth score does not enter this draw.

| Region | 25 W | 50 W | 100 W | 200 W | 500 W | Tag |
|---|---:|---:|---:|---:|---:|---|
| Eastern and Southern Africa | 0.49 | 0.28 | 0.17 | 0.05 | 0.01 | D |
| Western and Central Africa | 0.11 | 0.66 | 0.17 | 0.05 | 0.01 | D |

The 77% on the two lowest levels has a published source. Its split between
them is fitted to AMDA's regional figures (see the monthly budget below). The
17, 5 and 1% above are a placeholder.

**It connects** when both hold:

$$WTP_{conn} \ge \text{fee} + \text{wiring share}, \qquad WTP_{month} \ge \text{price of the lowest level}$$

and it takes the highest level, up to the one it wants, that it can pay for.
The monthly price of a level is its monthly energy times the tariff.

**Willingness to pay for a connection** follows the experiment of Lee, Miguel
and Wolfram in Kenya, fitted as a logistic curve in the log of the price:

$$P(\text{connect at } p) = \frac{a}{1 + \exp\left[k\,(\ln(p + c) - \mu)\right]}$$

with $p$ the effective price in 2025 US dollars. A household at place $u$ on
the curve connects up to the price

$$WTP_{conn}(u) = \exp\left[\mu + \frac{\ln(a/u - 1)}{k}\right] - c$$

| Name | Symbol | Value | Unit | Tag |
|---|---|---|---|---|
| `conn_top` | $a$ | 0.95 | share at a price of zero | D |
| `conn_log_slope` | $k$ | 3.2556 | | D |
| `conn_offset_usd` | $c$ | 13.59924 | USD 2025 | D |
| `conn_log_mu` | $\mu$ | 5.17452882 | log USD 2025 | D |
| `plateau` | | 0.80 | share of households | D |
| `wealth_link_rho` | | 0 | | D |

The curve is fitted to four points of the experiment at its 2014 prices (95%
at USD 0, 24% at 171, 7% at 284 and 1% at 398). The fit returns 94.98, 24.10,
6.22 and 2.24%, a largest miss of 1.24 points. Prices are carried to 2025 with
a factor of 1.359924, so the 2014 offset of USD 10 becomes 13.6 and half of the
take-up at a price of zero is reached at about USD 163 (USD 120 at 2014
prices).

The same curve is used at every site. Households with $u$ at or above the
plateau never connect, so take-up is capped at 80% of the households in reach.

The wealth score does not move the connection payment by default.
`wealth_link_rho` is 0, which leaves $u$ as drawn. A positive value gives
wealthier households a lower $u$. The value 0.3 offered as an option is an
assumption with no source.

**The monthly budget** is lognormal around a regional median and rises with the
wealth score:

$$WTP_{month} = m \cdot e^{\beta\,(s - 0.5)} \cdot e^{\sigma\,\varepsilon} \cdot r$$

with $\varepsilon$ a standard normal draw. The result is kept between
`monthly_min_usd` (USD 0.5283) and `monthly_max_usd` (USD 52.83).

| Name | Symbol | Value | Unit | Tag |
|---|---|---|---|---|
| `low.monthly_median_usd` | $m$ | 4.955 (Eastern and Southern), 4.998 (Western and Central) | USD 2025 a month | D |
| `central.monthly_median_usd` | $m$ | 8.178, 8.241 | USD 2025 a month | D |
| `high.monthly_median_usd` | $m$ | 12.394, 12.489 | USD 2025 a month | D |
| `wealth_slope` | $\beta$ | 0.8, assumed, no source (a factor of 0.67 for the poorest to 1.49 for the richest) | | D |
| `monthly_sigma` | $\sigma$ | 0.6, assumed, no source | | D |
| `realisation_factor` | $r$ | 1.0 | | D |

The central median is fitted so that, at AMDA's regional tariff, connected
households use and pay what AMDA reports for rural mini-grid customers. For
Eastern and Southern Africa the targets are a revenue of USD 2.5 a user a month
at USD 0.40 per kWh, at 2023 prices. For Western and Central Africa they are
USD 2.0 at USD 0.25. The fitted medians at 2023 prices are 4.69, 7.74 and 11.73
(Eastern and Southern) and 4.73, 7.80 and 11.82 (Western and Central). They are
multiplied by 1.056583 for 2025 prices. The low and high medians keep fixed
ratios to the central one.

Only the monthly budget is calibrated on what mini-grid customers pay. The
connection curve comes from the experiment in Kenya alone. Where the fee and
the wiring are high, that curve decides who connects.

**Instalments.** With instalments the code decides twice, once for cash and
once financed. The financed household pays `upfront_share_with_instalments`
(0.2) at once and the rest in equal monthly payments, which are taken out of
the budget before any electricity is bought. It takes the instalments only if
it then keeps at least the energy it would have had paying cash.
`instalment_wtp_multiplier` is 1.0, so instalments do not raise the willingness
to pay for the connection (1.5 is an older value kept as a sensitivity). The
share of financed value that is never repaid is a parameter of the business
model, `block9.instalment_default`, 18%.

**Tenants.** A tenant's willingness to pay for the connection is multiplied by
`landlord_factor` (0.7, an assumption). `tenant_share` is 0, so no household is
a tenant in a default run.

**Buildings already served** are left out of the residential customers. By
default the whole community is treated as unelectrified, so none is left out.

## Take-up curve, affordable tariff and the tariff loop

The step repeats the decision at 12 tariffs (USD 0.02 to 1.50 per kWh, with
the offer's fee) and at 11 fees (USD 0 to 300, with the offer's tariff). That
gives the two take-up curves of the page, each with its P10 to P90 band.

The affordable tariff of the business model is not read from this curve by
default. The default rule (`block9.affordability_rule` = consumption) is the
highest tariff at which 365 kWh a year costs no more than 5% of the monthly
consumption of the site's median household (`block9.affordability_share`, D, a
placeholder). Household consumption is read from the country's consumption
survey at each building's wealth percentile (page 2). The curve rule is kept as
a sensitivity line, and as the fallback where no consumption figure can be
read: the highest tariff at which P50 take-up is still at least 90% of take-up
at the offer (`block9.affordable_share_of_offer`, 0.9, D).

When the tariff is solved by the loop of page 11, each pass runs this whole
step again at the pass's tariff, without the curve, and then productive use,
the network, supply, costs and the business model. The first pass is the run
itself at the offer. At most 8 passes follow (`loop.max_passes`).

## Over the years

The decision above gives the final number of connections $C$ and their
energy $E$ in kWh a year. In year $y$:

$$C(y) = C \cdot r(y) \cdot h(y), \qquad E(y) = E \cdot f(y), \qquad f(y) = (1+g)^{\min(y-1,\;n_g)} \cdot r(y) \cdot h(y)$$

| Name | Symbol | Value | Unit | Tag |
|---|---|---|---|---|
| `adoption_ramp` | $r(y)$ | 0.60, 0.85, then 1.00 | share of the final connections | D |
| `central.growth` | $g$ | 0 (0.08 in the table, held at 0 by `growth_calibrated`) | per year | D |
| `low.growth` | $g$ | 0 | per year | D |
| `high.growth` | $g$ | 0.20 | per year | D |
| `growth_years` | $n_g$ | 5 | years | D |
| household index | $h(y)$ | from the population projection | | P |
| `horizon_years` | | 20 | years | D |

Connections reach 60%, 85% and 100% of the final number in the first three
years.

Use per connection doesn't grow in the central case, because AMDA's averages
already mix young and old sites. The switch `growth_calibrated` (on) holds the
central growth at 0. A growth of 8% a year to year 6 is kept as a named "high
demand" sensitivity. It is an assumed midpoint with no source. So in a default
run demand grows with the number of households only.

The household index $h(y)$ follows the province's projected rural population
(INE for Mozambique, World Bank or UN figures elsewhere). It multiplies
households, connections and energy. It adds no new buildings. The parameter
`migration_rate` is declared and read by nothing.

## Hour by hour

The energy comes from the decision above: each connected household uses the
energy of its level. RAMP gives only the timing.

Each level takes the shape of the RAMP archetype of its tier, for the site's
latitude zone. The tier follows the level's power: under 50 W tier 1, under
100 W tier 2, under 200 W tier 3, under 500 W tier 4, and tier 5 from 500 W. No
household has an appliance list of its own. The shapes are in local solar time.

RAMP does not run during a study. The archetypes were generated once and are
read from a stored library. If the library cannot be reached, the run uses
placeholder shapes and says so.

The hourly year (8,760 values) is stored for the whole site only, for each
year, at P10, P50 and P90. Each is the residential year of the draw at that
percentile of residential energy, times $f(y)$, plus the public buildings. It
carries no coincidence factor. For each section of the site the run stores the
daily kWh only.

The yearly peak is a separate figure, and only there is a coincidence factor
applied:

$$P_{peak}(y) = P_{res} \cdot f(y) \cdot c(n) + P_{public}$$

with $P_{res}$ the residential peak of the draw in kW, $P_{public}$ the public
buildings' peak in kW, and $c(n)$ a coincidence factor that depends on the
number of connections $n$: 1.6 at 20 or fewer, 1.0 from 200, and linear in
$\ln n$ between. The factor is a placeholder.

The reported peak with reserve is

$$P_{reported} = P_{peak} \cdot \frac{1 + m_s}{1 - \ell}$$

with $m_s$ the `safety_margin` (0.10, D, a placeholder) and $\ell$ the
`technical_losses` (0.10, D). Both multiply this reported peak only. The energy
and the hourly year are stored before the margin. Supply serves the margin only
when `block6.serve_safety_margin` is on, and it is off by default. Supply can
also lift the households' hourly load by the coincidence factor
(`block6.power_floor_coincidence`), off by default as well.

## Public buildings

By default four kinds of public building are counted: schools, health units,
administrative buildings and religious buildings.

| Kind | Energy | Unit | Tag |
|---|---:|---|---|
| school | 4.0 | kWh a day | D, placeholder |
| health unit | 6.0 | kWh a day | D, placeholder |
| administrative | 3.0 | kWh a day | D, placeholder |
| religious | 1.0 | kWh a day | D, placeholder |

The value is multiplied by 1.0 for a small footprint, 1.5 for a medium one and
2.0 for a large one. A school on an official list scales with its classrooms
against four. A listed health unit of one of six classes of health post and
health centre takes a published daily energy for its class instead (1.9 to
35.4 kWh a day, from WHO and IRENA tables, each with a low or medium
confidence label). Schools and health units take their own RAMP archetypes.
Administrative and religious buildings have none and use a placeholder day.

Water points, markets and the other mapped facilities enter only with
`all_public_facilities` on. It is off by default.

Electric cooking and a critical-load screen are separate cases, both off by
default. With `ecooking` on, one case at a time adds its daily energy over a
24 hour template for the share of connected households the user enters (0
until entered):

| Case | Energy | Unit | Tag |
|---|---:|---|---|
| pressure cooker beside other fuels | 0.155 | kWh a person a day | P |
| full electric cooking, mixed menu | 1.6 (bounds 1 to 3 assumed) | kWh a household a day | P |
| measured partial use | 0.3235 | kWh a household a day | P |

The cooker's input power is taken as 1 kW (P). With `critical_screen` on, each
health unit's load carries a critical share and supply reports how much of it
falls in hours of shortage.

## Results

The page gives P10, P50 and P90 of connections, energy and peak, the average day
by type of customer, and demand by 100 m square. A square with few homes doesn't
show figures in release mode.

The run stores the yearly table and the rows by building inside the step's JSON
output. Three Parquet files hold the hourly year, the draws and the households.

Two outputs are named but not computed yet: the extra demand of buildings
already served, and a split of connections and service level by sex of the head
of household.

## Limits

- The connection curve comes from one country and one experiment, at prices
  higher than most mini-grid offers. It is the same at every site.
- The wiring cost, USD 145, is a placeholder with a large effect on who
  connects.
- The service menu, the shares of desired levels above 50 W, `wealth_slope`,
  `monthly_sigma`, `landlord_factor`, the coincidence factor, the safety margin
  and the four public energies are placeholders or assumptions with no source.
- The wealth score moves the monthly budget only. The link to the connection
  payment exists and is off.
- Growth per connection is 0. The 8% sensitivity has no source.
- `migration_rate` is declared and not used. No new buildings are added over
  the years.
- The hourly year is for the whole site. Sections carry daily kWh only.
- The safety margin and the losses change the reported peak, not the energy
  that supply serves, unless `block6.serve_safety_margin` is switched on.
- RAMP is not run per site. A stored library gives the timing.
- The run's warning says the default offer is "the national domestic tariff".
  The code takes the country's mini-grid tariff first and the utility's
  standard tariff only when there is none.
- The note shown with the shapes lists tiers for 50, 100, 200 and 500 W. The
  code has five levels, and the 25 W level takes tier 1.
- The app's Demand page says the take-up curve and its band are based on what
  mini-grid customers in the region pay. The code calibrates only the monthly
  budget that way. The fee side comes from the experiment in Kenya.
- The app's Context page says the wealth read never depends on the polygon.
  That holds for a building with an index cell within two cells. The fallback
  rank depends on the polygon.
- The app's Context page says wealth sets what households can pay to connect
  and each month. By default it moves the monthly budget only.
- Nothing here has been checked against bills from a Mozambican mini-grid.

## Code

Paths are from the repository root.

- `packages/core/src/gisele/core/block3/model.py`: parameters (`PARAMS`,
  `BUNDLES`, `DEFAULT_BLOCKS`), `Offer`, `DefaultHouseholdSource.draw`,
  `connection_takeup`, `wtp_at_quantile`, `wealth_linked_quantiles`,
  `draw_monthly_wtp`, `decide`, `bundle_params`.
- `packages/core/src/gisele/core/block3/demand.py`: `run_demand`,
  `_wealth_scores`, `_decide_draws`, `TARIFF_GRID`, `FEE_GRID`.
- `packages/core/src/gisele/core/block3/profiles.py`: `tier_for_power`,
  `latitude_zone`, `coincidence`, `listed_kwh_day`, `Archetypes`.
- `packages/core/src/gisele/core/block3/facilities.py`: `energy`, for
  `all_public_facilities`.
- `packages/core/src/gisele/core/wealth.py`: `mid_ranks`, `scores`.
- `packages/data/src/gisele/data/wealth.py`: `site_inputs`.
- `packages/data/src/gisele/data/population_growth.py`: `index`.
- `packages/data/src/gisele/data/archetypes.py`: `RampAdapter.fetch`.
- `packages/api/src/gisele/api/runner.py`: `default_offer_for`, `_block3`,
  `_profile_8760`, `safety_margin`.
- `packages/core/src/gisele/core/block9/model.py`: `consumption_tariffs`, and
  the parameters `affordability_rule`, `affordability_share`,
  `affordable_share_of_offer`, `instalment_default`.
- `packages/api/src/gisele/api/affordability.py`: `run_pass`.
- `packages/core/src/gisele/core/block6/supply.py`: the switches
  `serve_safety_margin` and `power_floor_coincidence`.
- `library/block3_calibration.py`, `library/block3_who_connects.py`: the fits
  of the monthly medians and of the connection curve.

## References

- AMDA and Odyssey (2024). *Benchmarking Africa's Minigrids Report 2024*.
- Bhatia, M. and Angelou, N. (2015). *Beyond Connections: Energy Access Redefined*. ESMAP Technical Report 008/15.
- Leach, M. et al. (2019), for the energy of cooking with electric pressure cookers.
- Lee, K., Miguel, E. and Wolfram, C. (2020). Experimental evidence on the economics of rural electrification. *Journal of Political Economy* 128(4). doi 10.1086/705417
- Lombardi, F. et al. (2019). Generating high-resolution multi-energy load profiles for remote areas with an open-source stochastic model. *Energy* 177, 433-444. doi 10.1016/j.energy.2019.04.097
- Stevanato, N. (2026). Load-demand archetypes for rural users in Sub-Saharan Africa, v1.0.0. doi 10.5281/zenodo.22832973
