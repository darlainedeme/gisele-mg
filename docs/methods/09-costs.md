# 9. Costs

What everything costs to buy, build, run and replace over the project, line by
line.

## Lines

Every capital line is a row of the cost catalogue times a quantity: the plant
sizes of step 7, the network's bill of quantities of step 8, the connections of
steps 4 and 5 and the plot of step 6. A row has a low, a central and a high
price, a unit, a flag that says whether the item is imported or bought locally,
a status (sourced or placeholder), its source and its tag. Lives are rows of
their own. A line with no quantity is dropped.

The capital bill has six groups: generation and storage, power house and site,
distribution network, connections, soft costs, and VAT and import duty.
Operating costs and replacements are listed apart, year by year.

### Where a price comes from

A line takes the user's quote or edit where there is one, and the catalogue's
value otherwise. The code names a longer order (user quote, country row,
regional row, global default), but the catalogue holds no country rows. One
regional table exists (`cost_catalogue_moz_2025.csv`, 8 rows, for Mozambique).
It is off by default (`catalogue.regional` is `generic`). Switched on for a site
in that country, its rows replace the generic ones and are tagged proxy (P).

| Layer | What it does | Tag |
|---|---|---|
| `cost_catalogue_v9.csv` | 112 rows, 108 of them with status placeholder | D |
| `catalogue.mode`, default `revised_recalibrated` | 42 rows of `cost_catalogue_06_revised.csv` replace the low, central and high and set the status to sourced | D |
| `catalogue.<id>`, the user's value | replaces the central value | U for an edit, M for a quote |

### Price year

No price is escalated to the run year. The output says so in its `escalation`
field, which reads "identity". Of the 42 revised rows, 36 state 2025 US dollars,
5 are ratios and one has no unit. The other rows state no price year. All are
used as they are.

### The generator

The generator has no price curve by size class. Step 7 sizes it in whole units
of commercial sizes by default (`block6.genset_units`, on) and hands over the
equipment price of those units, which this step uses as a fixed price. The unit
prices are placeholders (`block6.genset_unit_price`). With whole units off, the
line is the catalogue's flat `genset` rate, USD 400 per kW (250 to 600), also a
placeholder.

### Soft costs and contingency

Soft costs are shares of the hardware, by year. $H_y$ is all hardware bought in
year $y$, $W_y$ the house wiring paid by the operator or a subsidy, $T_y$ the
lines priced as an installed total (the access track, a sourced
medium-voltage line) and $I_y$ every line whose price already includes
installation. $\sigma$ is the catalogue's percentage divided by 100. All
amounts are in USD.

$$S^{des}_y = \sigma_{des}(H_y - W_y - T_y), \quad S^{dev}_y = \sigma_{dev}(H_y - W_y - T_y), \quad S^{spare}_y = \sigma_{spare}(H_y - W_y - T_y)$$

$$S^{lab}_y = \sigma_{lab}(H_y - W_y - I_y), \qquad S^{tr}_y = \sigma_{tr}(H_y - W_y - I_y)$$

$$C_y = \sigma_{cont}\,(H_y + S_y - W_y - T_y)$$

$S_y$ is the sum of the soft lines without the contingency, which is $C_y$. A
wind turbine's installed price leaves freight out, so it stays in the base of
the transport share.

| Line | Central (low to high) | Unit | Tag |
|---|---|---|---|
| `design_engineering` | 4.0695 (2 to 8) | % of hardware | D, an assumed split of ESMAP's (2022) management share |
| `project_development` | 4.8834 (2 to 10) | % of hardware | D, the same assumed split |
| `installation_labour` | 17.1472 (10 to 25) | % of hardware | D, from ESMAP (2022) |
| `transport_share` | 6.9803 (3 to 12) | % of hardware | D, from ESMAP (2022) |
| `spare_parts` | 2 (1 to 4) | % of hardware | D, placeholder |
| `contingency` | 10 (5 to 15) | % of hardware and soft costs | D, placeholder |
| `permitting` | 0 | USD per site, in year 0 | D, assumed |
| `community_engagement` | 0 | USD per site, in year 0 | D, assumed |
| Land rights | 5/53 | share of project development | R, from SEforALL and BNEF (2020) |
| Environmental assessment | 14/53 | share of project development | R, from SEforALL and BNEF (2020) |
| Warehousing | 2 | % of the base of `transport_share` | R, from SEforALL and BNEF (2020) |

Transport is this one flat share of the hardware. It does not read weights,
distances or a route. The only cost that grows with distance is the access
track, priced per km from the plot to the nearest mapped road.

Permitting and community engagement are catalogue rows added once per site, not
country values or sums by settlement size. Both are 0 in the default catalogue,
because the code takes licences and community work to be inside the design and
development shares. The legacy mode `current_v5_0147` has placeholder sums of
USD 2,000 and USD 3,000. The last three lines of the table are added while
`development_lines` is on, which is the default.

## Over the years

The project runs 20 years (`finance.project_years`). Meters, the outside meter
box, commercial installations and house wiring are bought the year before their
customers connect. Service drops follow the houses where the run counts houses
by year, and the connections otherwise. Everything else is bought in year 0,
unless step 7 buys the plant in steps.

### Replacements

Equipment is replaced at the end of its life, at $t_0 + k L$ for each $k$ that
falls before the end of the project. None falls in the last year. Inverters and
meters use the catalogue's life of 10 years, meters cohort by cohort. The
battery is replaced in the years step 7's state-of-health record gives, and the
generator at the life step 7 gives it. A replacement costs the component again
with its installation labour, import duty on the hardware and VAT.

The replacement reserve is the level monthly saving whose present value equals
the replacements'. With $R_j$ the replacement in year $y_j$ (USD), $r_s$ the
savings rate, $r_m = (1 + r_s)^{1/12} - 1$ and 240 the months of the project:

$$M = \frac{r_m \sum_j R_j\,(1 + r_s)^{-y_j}}{1 - (1 + r_m)^{-240}}$$

$r_s$ is `block8.savings_rate_real`, 0.03 a year in real terms, tag D. It is a
placeholder, not a country value. The reserve is reported beside the operating
costs and is not added to them.

### Operating costs

| Line | Rule | Catalogue value | Times the calibration factor |
|---|---|---|---|
| Staff: technician, sales, guard, manager | full-time staff by role, times the monthly rate, times 12 | rows `staff_*` | no |
| Fuel | step 7's litres each year times the diesel price | step 7's price | no |
| PV maintenance, `om_pv` | share of the PV capital a year | 1% | yes |
| Battery maintenance, `om_battery` | share of the battery capital a year | 2% | yes |
| Generator maintenance, `om_genset` | per running hour | USD 1 | yes |
| Network maintenance, `om_network` | share of the network capital a year | 2% | yes |
| Insurance, `insurance` | share of the capital installed by the start of the year | 1% | yes |
| Land lease, `land_lease` | hectares of the fenced plot | USD 500 per hectare a year | yes |
| Communication, `communication` | a month, times 12, times the site size | USD 50 | yes |
| Site transport, `transport_opex` | a month, times 12, times the site size | USD 150 | yes |
| Collection fees | zero here. Step 11 computes them on revenue | not applied here | no |

The percentages and dollar values in this table are placeholders, tag D.
Insurance and site transport are not priced from tonnage, distance or travel
time. There is no line for licence or regulatory fees.

The site size is $\min(n_y / 209,\ 1)$, with $n_y$ the connections in year $y$
and 209 the connections of AMDA's average site (`block8.typical_connections`).

The calibration factor `block8.opex_calibration` is 0.168005 in the default
catalogue mode (0.147 in the legacy mode, 1 in `revised_uncalibrated`). It was
solved once, on a typical site of 209 connections, as the factor on every line
other than fuel, staff included, that brings the site's operating cost to
USD 27.47 for each connection and year. That is AMDA's USD 26 in 2025 dollars.
A run applies the factor to the eight lines marked above and pays staff in
full, so a typical site costs more to run than the benchmark. A line the user
quoted or edited takes neither the factor nor the site size.

Staff by role $r$, with $(a_r, b_r)$ the staffing table's full-time staff per
site and per 1,000 connections, and $w_r$ the monthly rate in USD:

$$FTE_{r,y} = a_r \min\!\left(\frac{n_y}{209},\ 1\right) + b_r\,\frac{n_y}{1000}, \qquad Staff_{r,y} = 12\, w_r\, FTE_{r,y}$$

The staffing table `block8.staffing` is a placeholder, tag D.

| Operating model | Technician | Sales | Guard | Manager |
|---|---|---|---|---|
| `public` | 1.0, 1.0 | 0.5, 1.0 | 1.0, 0 | 0.25, 0 |
| `community`, `private_local` | 1.0, 1.0 | 1.0, 2.0 | 1.0, 0 | 0.5, 0 |
| `private_portfolio` | 0.5, 1.0 | 0.5, 2.0 | 1.0, 0 | 0.1, 0 |

The wage floor applies only when the run's currency is the one of the floor
table, which is hard-coded for Mozambique (MZN). There the rate is

$$w_r = \max\!\left(w^{cat}_r,\ \frac{1.04\, m_r}{fx}\right)$$

with $m_r$ the sector's monthly minimum wage (MZN 10,366 for the technician and
the manager, 10,845 for sales, 8,690 for the guard), 1.04 the employer's 4%
social security and $fx$ the country table's MZN per USD. For any other
currency, and for a rate the user entered, staff are paid the catalogue rate
with no floor.

## Two views

The planner's view leaves out VAT and import duty, which are transfers inside
the country. This is a default: `block8.planner_tax_exempt` is on, and it turns
`block8.tax_exempt` on for the planner's view. Switched off, both views pay.
The investor's view pays both. Step 11 also removes the tax share from the
capital and replacement costs of its public operating model.

The rates are the country table's `vat_rate` and `import_duty_rate`, tag D.
Only one of its six rows has them: Mozambique, with VAT 0.16, import duty 0.075
and no solar exemption. A site in a country without a tax row pays neither, and
the output says so.

Duty falls on the hardware part of each imported line. VAT falls on every
hardware line, every soft line, the contingency and the duty. With $\tau_d$ and
$\tau_v$ the two rates, $A_{\ell,y}$ the amount of hardware line $\ell$ in year $y$,
$h_\ell$ its hardware part (1, or $1/(1 + \sigma_{lab} + \sigma_{tr})$ for a
price that includes installation) and $\kappa$ the share that still pays duty
(1 unless the user sets `block8.local_content_share`):

$$D_y = \tau_d \sum_{\ell\ \text{imported}} \kappa\, h_\ell\, A_{\ell,y}, \qquad V_y = \tau_v \Big(\sum_{\ell} A_{\ell,y} + S_y + C_y + D_y\Big)$$

$$K_y = H_y + S_y + C_y + D_y + V_y$$

Where the country's solar exemption is on, PV modules, both inverters, the
battery and its management system pay neither tax.

The two views also differ in staffing. Each uses the operating model that leads
under it: `public` for the planner, `private_local` for the investor. No
country default is read. A user's choice of operating model in step 11 applies
to both views.

## Range

The capital bill is built 200 times (`block8.draws`) on drawn prices, seeded
from the run's seed. In each draw every catalogue category (generation,
storage, site, network, connections, soft and so on) gets one random number
$u$ between 0 and 1, and all its lines move together. Transport and contingency
each have their own number. This is a rule, not an estimated correlation. A
line turns $u$ into a price on its own triangle, with $a$ the low, $c$ the
central and $b$ the high:

$$p(u) = \begin{cases} a + \sqrt{u\,(b-a)(c-a)} & u < \dfrac{c-a}{b-a} \\[2mm] b - \sqrt{(1-u)(b-a)(b-c)} & \text{otherwise} \end{cases}$$

| Line | Low and high | Parameter | Tag |
|---|---|---|---|
| Catalogue line | its own low and high | | D |
| Line the user edited | central plus or minus 20% | `block8.spread_user_edit`, 0.2 | D, placeholder |
| Line the user quoted | central plus or minus 5% | `block8.spread_quote`, 0.05 | D, assumed |

The page shows P10, P50 and P90. The central figure is the bill at central
prices, not the P50.

## Results

Capital by line, by group and by year with its range, operating costs by line
and year, the replacements with their years, and the reserve. The headlines are
the total capital, the capital of year 0, capital per connection in year 5,
capital per kWp, the operating cost per connection and month in year 5 with and
without the reserve, and the levelised cost of service at the view's discount
rate $r$, with $O_y$ the operating cost, $R_y$ the replacements and $E_y$ the
kWh sold in year $y$:

$$LCOS = \frac{\sum_{y=0}^{20} (K_y + O_y + R_y)(1+r)^{-y}}{\sum_{y=1}^{20} E_y\,(1+r)^{-y}}$$

Published figures from AMDA and ESMAP are printed beside the headlines.

## Limits

- Most prices are placeholders: 108 of the 112 rows of the base table, before
  the 42 revised rows replace theirs. Every line is tagged default unless the
  user edits it. The parameter list says which rows are which. A quote from a
  supplier in the country is worth more than any of them.
- There are no country prices, and the one regional table is off by default.
  The app's Costs page describes the order user rate, country rate, regional
  rate, global fallback. The code resolves a line to the user's value or the
  global default.
- Prices are not escalated or converted to one price year.
- Transport is a flat share with no tonnage, distance or route. The catalogue
  holds rates per tonne-kilometre and a port handling row
  (`transport_rate`, `freight_road_paved`, `port_handling` and others). No code
  reads them.
- The 200 draws cover capital only. Operating costs and replacements are
  computed once, on central prices. Tax rates are not drawn. Lines with a fixed
  price (the whole-unit generator, motor-start equipment, house wiring) do not
  vary.
- The tax rows are one country's. The table of tax rows by product code
  (`tax_hs_v0.csv`) is empty, so no line has its own rate.
- The wage floor is hard-coded for one currency.
- The calibration factor is a constant in the code. A run does not solve it
  again.
- A soft-cost line shows all hardware as its quantity, while its share is
  applied to the smaller base given above.
- The staffing table, the power house areas, the fence margin, the savings
  rate, the meter box and the feeder protection allowance are named
  placeholders in the code.

## Code

- `packages/core/src/gisele/core/block8/costing.py`: `run_costs`, with `_lines`
  (the capital lines), `_capex` (soft costs, contingency, duty and VAT),
  `_phasing`, `_bounds` and `_draw_values` (the range), `staff_rate` and
  `staff_costs`, `size_scale`, `opex_factors`, `mode_defaults`,
  `_replacement_years` and `reserve_monthly`.
- `packages/core/src/gisele/core/costs.py`: `parse_catalogue`, `apply_mode`,
  `apply_edits`. `packages/core/src/gisele/core/costs_regional.py`:
  `apply_regional`.
- `packages/api/src/gisele/api/runner.py`: `cost_catalogue`,
  `regional_catalogue`, `_country_taxes`, `lead_defaults`.
  `packages/api/src/gisele/api/network_run.py`: `lead_models`.
- `packages/core/src/gisele/core/block9/model.py`: `_setup` (taxes taken out
  for the public model).
- Prices in `packages/data/src/gisele/data/tables/`: `cost_catalogue_v9.csv`,
  `cost_catalogue_06_revised.csv`, `cost_catalogue_moz_2025.csv`. Tax rates and
  exchange rates in `country_table_v0.csv`.

## References

- AMDA and Odyssey (2024). *Benchmarking Africa's Minigrids Report 2024*.
- ESMAP (2022). *Mini Grids for Half a Billion People*. World Bank.
- SEforALL and BNEF (2020). *State of the Global Mini-grids Market Report 2020*.
- Each row of the catalogue cites its own source.
