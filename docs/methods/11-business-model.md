# 11. Business model

What tariff covers the costs, whether people can pay it, how much public support
closes the gap, what a lender would see, and whether the grid or solar home
systems would have been cheaper.

## Two views and their rates

The step runs once for each view (see [README.md](README.md)). The two views do
not share their yearly cash flows. They differ in more than the discount rate.

| What differs | Planner | Investor |
|---|---|---|
| Discount rate | social rate | cost of capital (WACC) |
| Operating model that leads | public | local private developer (`private_local`) |
| VAT and import duty on capital | not paid (`block8.planner_tax_exempt`, on by default) | paid |
| Corporate tax | none under the public model | paid |
| Debt | none under the public model | one loan, see "Money over time" |
| Value of the assets left after the last year | counted (`block9.residual_value`, on) | left out (`block9.residual_value_investor`, off) |
| Connection cost cap of the Network step | off under the public model | on, USD 1,500 per connection (`block7.connection_cost_cap_usd`) |
| Plant of the Supply step | sized at the planner's rate | sized at the investor's rate |

Tax, debt and the connection cost cap follow the operating model, not the view
itself. A user who sets `block9.operating_model` sets it for both views.

All rates are real and per year.

| Parameter | Value | Unit | Tag |
|---|---|---|---|
| `finance.social_rate_real` | 0.06 | per year, real | D, placeholder |
| `finance.wacc_real` | empty | per year, real | U when filled |
| `country.wacc_real` | empty for every country | per year, real | P when filled |
| `finance.debt_share` | 0.6 | share | D, placeholder |
| `finance.cost_of_debt_real` | 0.08 | per year, real | D, placeholder |
| `finance.cost_of_equity_real` | 0.22 | per year, real | D, placeholder |
| `finance.corporate_tax_rate` | 0.30 | share | D, placeholder |
| `country.corporate_tax_rate` | 0.32 for Mozambique, empty for the other five countries | share | P |
| `finance.project_years` | 20 | years | D |

The planner's rate is `finance.social_rate_real`, one default for every country.
The country table has no social rate column.

The investor's rate is the first of these that exists:

1. The user's `finance.wacc_real`.
2. The country table's `wacc_real`, with its source in `wacc_source`. Both
   columns are empty for every country, so this never applies today.
3. The WACC computed from its components:

$$WACC = D\,k_d\,(1-t) + (1-D)\,k_e$$

with $D$ the debt share, $k_d$ the real cost of debt per year, $k_e$ the real
cost of equity per year and $t$ the corporate tax rate.

With the defaults the WACC is 12.16% at the default tax rate of 30%, and 12.06%
at a tax rate of 32%. Only the tax rate can come from the country table today.
Debt share, cost of debt and cost of equity are the same placeholders in every
country. A rate computed this way is tagged default, and its note says it is a
placeholder until a published country rate is entered.

The loan is in hard currency by default (`finance.debt_currency`). A loan in
local currency needs the country table's `local_lending_rate_real`, which is
empty for every country, so the request is refused with a note and the loan
stays in hard currency. A hedged loan adds `finance.hedge_cost_points` (0.05, a
placeholder with no source) to the debt rate.

### Other rates on the same design

A separate step, `block9_rates`, values the stored design again at other real
rates. Nothing is sized again. Plant, network, demand and costs stay as the run
settled them, at the affordable tariff and at the offer. Each row sets both the
cost of capital and the social rate to its own rate, then solves the
cost-covering tariff, the tariff shortfall and the project's net present value
again.

| Row | Rate | Unit | Tag |
|---|---|---|---|
| Planner | 0.06 | per year, real | D |
| Flat rate | 0.10 | per year, real | D |
| Investor | 0.1206 | per year, real | D |
| Stress case | 0.156 | per year, real | D |
| Your country rate | `ws10.country_rate_real`, empty by default | per year, real | U |

The four fixed rows are what-if rates, chosen to span public finance to a high
private return. They are not estimates of any country's cost of capital. The
Investor row is the default WACC at a tax rate of 32% and does not follow the
run's own tax rate.

No country rate is shipped. A user who has a published rate for the country
types it in `ws10.country_rate_real` with its source. It adds a fifth row to this
table and moves nothing else. The switch `ws10.rate_scenarios_enabled` is on by
default.

## Money over time

The accounts run year by year from year 0 to year 20. They cover sales,
collection, operation, replacements, debt, tax and inflation. Four operating
models are computed side by side: public, community, a local private developer
and a private portfolio.

Each year is built in nominal local currency and in nominal US dollars, then
deflated to real US dollars at year-0 prices. Net present value and rate of
return are taken on the real US dollar flows at the real rate. No nominal
discount rate is computed in either currency.

$$\pi_l = (1+\pi_u)(1+\delta) - 1$$

$$fx_y = fx_0 \left(\frac{1+\pi_l}{1+\pi_u}\right)^{y} (1+x)^{y}$$

with $\pi_u$ US dollar inflation per year, $\delta$ the country's inflation above
the dollar's per year (`country.inflation_differential`), $\pi_l$ local inflation
per year, $fx_y$ the exchange rate in year $y$ in local currency per US dollar,
and $x$ a real depreciation per year, 0 in the central case. Tariffs follow the
local price index by default (`block9.tariff_indexation`).

The project's cash flow in year $y$ is

$$P_y = EBITDA_y - K_y - R_y - \Delta WC_y - tax^{u}_y + G_y$$

with $EBITDA_y$ revenue less operating and collection costs, $K_y$ capital
spending, $R_y$ replacements, $\Delta WC_y$ the change in working capital,
$tax^{u}_y$ corporate tax before interest and $G_y$ grants received, all in the
money of year $y$. Where the view counts it, the value of the assets left is
added in the last year. Each asset is worth its purchase cost times the share of
its life left, on a straight line.

Tax is the rate times EBITDA less straight-line depreciation. Losses are carried
forward and never back. The equity flow adds the loan drawn in year 0, pays the
debt service, and pays tax after interest.

| Parameter | Value | Unit | Tag |
|---|---|---|---|
| `block9.inflation_usd` | 0.0235 | per year | P |
| `block9.debt_tenor_years` | 10 | years | D, placeholder |
| `block9.debt_grace_years` | 2 | years | D, placeholder |
| `block9.dscr_covenant` | 1.3 | ratio | D, placeholder |
| `block9.working_capital_share` | 0.0 | share of sales | D |
| tax depreciation | the country table's, else 8 | years | D, assumed |
| tax loss carry forward | the country table's, else 5 | years | D, assumed |

The loan is `finance.debt_share` of the year-0 capital, net of any upfront
capital grant. It is drawn in year 0, pays interest only through the grace years,
then a level annuity to the end of the tenor. Debt share, cost of debt, tenor,
grace and cover ratio are fixed defaults. The country table carries none of
them. The loan's rate is the only nominal rate in the model:

$$k_n = (1+k_d)(1+\pi_u) - 1$$

with $k_n$ the nominal US dollar rate per year.

The cash available for debt service is

$$CFADS_y = EBITDA_y - tax_y - R_y - \Delta WC_y$$

with $tax_y$ corporate tax after interest. Capital spent after year 0 is not
deducted, and the value of the assets left is never in it.

The cover ratio of 1.3 does not size or cap the loan. The step only lists the
years in which $CFADS_y$ over debt service falls below it.

Working capital is `block9.working_capital_share` times sales. The share is 0 by
default, so no working capital enters a default run.

## The tariffs at one design

For one design the step gives four tariffs: the offer, the cost-covering tariff,
the affordable tariff and the regulator's tariff.

**The cost-covering tariff** is the household tariff $T^*$, the other classes in
proportion, at which the project's net present value is zero:

$$\sum_{y=0}^{H} \frac{P_y(T^*)}{(1+r)^{y}} = 0$$

with $P_y$ in real US dollars, $H$ the 20 project years, and $r$ the real rate
per year of the operating model: the social rate under the public model, the
cost of capital under the others.

The code solves it by bisection. The bracket starts at 0 to 0.5 USD/kWh. Its
upper end doubles while the net present value is negative. Above USD 100 per kWh
the solve gives up and reports that no tariff covers the cost. The bisection
stops when the bracket is $10^{-12}$ USD/kWh wide, or after 200 halvings, and
the answer is the upper end.

Demand is held during this solve. The solver has a branch that takes a demand
function, but no caller uses it. The response of demand to price is handled in
the tariff search below.

The code and the stored results call this tariff `cost_reflective`. The app
calls it the cost-covering tariff.

**The affordable tariff** is, by default, the highest tariff at which a standard
package costs the site's median household no more than a set share of what it
consumes in a month:

$$T_a = \frac{s\,c_{50}}{k/12}$$

with $s$ = `block9.affordability_share` (0.05, a placeholder threshold), $c_{50}$
the median household's monthly consumption in US dollars, from the Context step,
and $k$ = `block9.affordability_package_kwh_year` (365 kWh a year). Both numbers
come from ESMAP's Multi-Tier Framework, read here against consumption. The same
rule at the 20th and the 80th percentile household gives two sensitivity lines.

A second rule, the take-up rule, is kept as a third sensitivity line. It is the
highest tariff on the Demand step's take-up curve at which median take-up is
still at least `block9.affordable_share_of_offer` (0.9) of the take-up at the
offer. It becomes the affordable tariff only when the site has no usable
consumption figure, or when `block9.affordability_rule` is set to `take_up`.

The affordable tariff is the target that public support is sized for. The code
has no default of the kind "the tariff at which half the households connect".

**The regulator's tariff** is the yearly revenue requirement over billed sales:
operating cost, plus straight-line depreciation over
`block9.regulatory_life_years` (20), plus an allowed return on the asset base net
of every grant. Corporate tax is not in the requirement.

**The tariff cap is reported, not enforced.** The step looks for a
`tariff_cap_usd_kwh` column in the country table. The shipped table has none.
Where the table gives the tariff mini-grids charge today
(`country.minigrid_tariff_usd_kwh`, filled for one country), that tariff stands
in as the cap, and the result says so. Elsewhere there is no cap. One flag says
whether the offer is above the cap, and another whether the cost-covering tariff
is. Nothing is clipped.

## The tariff search

A higher tariff means fewer customers, and fewer customers mean a higher tariff.
So the study repeats itself at different tariffs until the tariff it charges is
the tariff it needs.

One pass at a tariff runs demand, productive use, the network, the plant, the
costs and this step. The network's route is not drawn again and its lines are
not sized again. Branches nobody uses are cut. During the search the plant is
sized on representative days. The final pass uses the full year.

The first pass is at the offer. The offer is the user's tariff. Without one it
is the tariff mini-grids charge in the country, else the utility's standard
residential tariff, else USD 0.15 per kWh (hard-coded, assumed).

| Name | Value | Unit | Tag |
|---|---|---|---|
| `loop.max_passes` | 8 | passes after the first | D |
| `loop.tolerance_usd_kwh` | 0.002 | USD/kWh | D |
| `loop.tolerance_share` | 0.01 | share of the tariff | D |
| `loop.priced_out_share` | 0.01 | share of households | D |
| `loop.tie_share` | 0.1 | share of the smallest grant | D |
| `min_tariff`, the floor | 0.01 | USD/kWh | D, assumed (hard-coded) |
| `max_tariff`, the last-resort ceiling | 10 | USD/kWh | D, assumed (hard-coded) |
| `min_step` and `max_step` | 0.5 and 4 | multiples of the plain step | D, assumed (hard-coded) |
| grid of the least-support search | 8 | tariffs | D, assumed (hard-coded) |
| refinement steps in each valley | 8 | steps | D, assumed (hard-coded) |

The ceiling is the lowest tariff on the take-up curve at which median take-up is
under `loop.priced_out_share`. If the curve never falls that low, it is the top
of the curve. Without a curve it is `max_tariff`. It is never above `max_tariff`
and never below the offer.

### Stopping rules

Write $T$ for the tariff of a pass, $T^*(T)$ for the cost-covering tariff at the
demand found at $T$, and $g = T^*(T) - T$ for the gap, all in USD/kWh. The
tolerance is

$$tol(T) = \max(0.002,\ 0.01\,T)$$

After each pass the rules are read in this order.

1. No tariff covers the cost at this demand. The search ends: never meet.
2. $|g| \le tol(T)$ and median take-up is under 1%. The search ends: never
   meet, households are priced out.
3. $|g| \le tol(T)$, and both $T$ and $T^*(T)$ lie strictly between the floor and
   the ceiling. The search ends: a fixed point.
4. $g > 0$ and median take-up is under 1%. The search ends: never meet,
   households are priced out.
5. $g \ge 0$ at the ceiling. The search ends: never meet, above the ceiling.
6. $g \le 0$ at the floor. The search ends: every tariff covers the cost.

The search does not stop at the country's cap. A tariff above the cap is
flagged, as described above.

### The next tariff

- When two passes next to each other in tariff have gaps of opposite sign, they
  bracket the answer. The next tariff is the false position
  $T = T_b - g_b\,(T_b - T_a)/(g_b - g_a)$. If it falls in the outer 10% of the
  bracket at either end, the midpoint is taken instead.
- Without a bracket, the second pass is at the plain step, $T + g$.
- From the third pass on, without a bracket, the step is a secant through the
  last two passes when the gap falls as the tariff rises. Its length is held
  between 0.5 and 4 times $|g|$.
- When the gap does not fall as the tariff rises and the cost still needs more,
  the next tariff is the ceiling.
- No pass is run above the ceiling or below the floor.

### Pass limits

The search runs at most 8 passes after the first. If by then two passes bracket
the answer, it gets up to 8 more, inside the bracket only. So the limit is 16
passes after the first. The search also stops when the next tariff has already
been tried. A search that stops on a limit is reported as never meet, with the
reason "not converged".

### At a fixed point

The final pass sizes the plant on the full year. If the full year's need then
lies outside the tolerance of the tariff, one more full-year pass runs at a
tariff from the same secant rule. It is not repeated, and the result says so
when it still lies outside the tolerance. The design at the reported point is
stored for the Bankability page.

### When price and take-up never meet

The stored results call this case "price and uptake never meet". The app shows
it as "no price covers the cost".

The search then looks for the tariff that needs the smallest grant per
connection (see "Public support").

1. The offer is run again on representative days, like the other passes.
2. The bound is the affordable tariff, when it lies inside the range from floor
   to ceiling by more than the tolerance at each end.
3. A grid of 8 tariffs is laid from floor to ceiling, evenly spaced in their
   logarithm, ends included, with the affordable tariff added. A grid tariff
   within half the tolerance of one already tried is skipped.
4. In each valley of the curve whose lowest grant is within twice
   `loop.tie_share` of the smallest, 3 valleys at most, up to 8 golden-section
   steps refine the lowest point. Each step goes into the wider side of the
   lowest pass, at 0.382 of its width. The steps stop when the neighbours of the
   lowest pass lie within the tolerance.
5. Only passes count where at least 1% of households connect and the grant can
   be computed.
6. The headline is the smallest grant among the tariffs at or below the bound.
   With no bound, or with no counted pass at or below it, the whole range is the
   headline.
7. The best tariff is sized again on the full year. When the offer lies in the
   headline's range, the best tariff is kept only if its full-year grant is
   smaller than the offer's. Otherwise the offer is the answer.
8. The rest of the range, above the bound, is searched by a background step
   after the verdict. Its smallest grant is shown as a second line.

The result says that no single tariff stands out when any of these holds: the
smallest grant is at an end of its range, another valley's lowest grant is within
`loop.tie_share` (10%) of the smallest, or 3 or more counted passes all lie
within that share.

A run in fixed-offer mode skips the search and reports the gap at the offer
only.

## Public support

### The gap in two accounts

At a given tariff the gap is split in two accounts, both valued at the view's
rate.

1. The operating account sets revenue against the running costs: operation,
   collection, replacements and tax. If its present value is negative, the
   operating subsidy is the payment per kWh, on every kWh sold in every year,
   that brings it to zero.
2. The capital account then takes the grant as a share of all capital spending,
   paid as the capital is spent, that brings the net present value to zero. The
   share lies between 0 and 1. It is not only an upfront grant.

If even a grant of all the capital leaves the net present value below zero, the
result says "not reachable" and gives no grant figure.

The headline is the grant per connection:

$$G = \frac{\sigma \sum_{y} K_y (1+r)^{-y} + o \sum_{y} E_y (1+r)^{-y}}{N_5}$$

with $\sigma$ the capital grant share, $K_y$ the capital spending of year $y$ in
real US dollars (replacements are not in it), $o$ the operating subsidy in USD
per kWh, $E_y$ the kWh sold in year $y$, $r$ the view's real rate and $N_5$ the
connections of year 5. This is the quantity the tariff search minimises. It is
computed at the offer, at the affordable tariff, at the regulator's tariff and at
the cost-covering tariff.

The tariff shortfall is kept beside it as a separate figure
(`subsidy_pv_per_connection_usd`). It is never the headline and never minimised:

$$S = \frac{(T^* - T)\sum_{y} E^{m}_y (1+r)^{-y}}{N_5}$$

with $E^{m}_y$ the kWh sold whose tariff moves with the household tariff:
households, productive users, and public facilities when their tariff follows
it.

### The instrument table

The table is built at the affordable tariff and takes one of three forms.

- The affordable tariff already pays for the system. The table says support is
  not needed.
- The affordable tariff does not cover the running costs. The table then has one
  row only: the operating subsidy per kWh with the capital grant share on top.
  No single instrument is sized. A flag says whether that support brings the net
  present value at the cost of capital to zero.
- Otherwise three instruments are sized, each alone, to bring the net present
  value at the cost of capital to zero.

| Instrument | Unit | Range searched |
|---|---|---|
| Capital grant | share of the year-0 capital | 0 to 1 |
| Results-based grant | USD per new connection | 0 to 50,000 |
| Tariff buy-down | USD per kWh sold for `block9.buy_down_years` (5) years | 0 to 20 |

Pairs are sized too: half of the first instrument's amount alone, with the
second sized to close the rest. Each row gives its public cost, the present
value at the social rate, in US dollars, per connection of year 5 and as a share
of the year-0 capital. Rows are sorted by public cost. An instrument that cannot
close the gap inside its range is listed as not reaching.

Two more instruments are named and not priced: a connection-fee subsidy and a
cross-subsidy between customer classes. The cash-flow model has a field for a
fee subsidy, but nothing sets it.

### Toggles

Six toggles can be switched on (`block9.toggles`, none by default). Each one
changes a cash flow or a rate, never both. The result always shows all six as a
cumulative waterfall in the order below, and marks every step as a placeholder.

| Toggle | What it changes | Parameter | Value | Tag |
|---|---|---|---|---|
| `rbf` | adds a grant per new connection | `country.rbf_usd_per_connection`, else `block9.rbf_placeholder_usd` | the country's rate, else 400 USD per connection | D, the 400 is a placeholder |
| `vgf` | adds an upfront grant on the year-0 capital | `block9.vgf_share` | 0.2 | D, placeholder |
| `concessional` | puts part of the debt at a lower rate | `block9.concessional_share`, `block9.concessional_rate_real` | 0.5 and 0.01 | D, placeholder |
| `guarantee` | cuts the debt rate | `block9.guarantee_spread_cut` | 0.015 | D, placeholder |
| `hedge` | cuts the debt rate | `block9.hedge_fx_cut` | 0.02 | D, placeholder |
| `arrival_rule` | cuts the cost of equity | `block9.arrival_rule_cut` | 0.02 | D, placeholder |

The results-based rate is the country table's where it has one (three of the six
countries). Elsewhere the USD 400 placeholder is used, and the result says so.

The `arrival_rule` toggle only lowers the cost of capital, by the cut times the
equity share. It adds no compensation cash flow. Compensation is computed in the
grid-arrival scenario (see "Alternatives"), whichever toggles are on.

Under the public model the four rate toggles change nothing.

### Range

`block9.draws` (200) draws give P10, P50 and P90 of the net present value, the
capital gap per connection and the operating subsidy. Each draw takes one of the
Demand step's household draws, a capital cost inside the Costs step's band, a
payment rate within 0.05 of the central one, and a cost of capital within 2
points of the central one. Under the planner's view the draw of the cost of
capital moves nothing, because that view values at the social rate. Draws in
which the support is not reachable are counted and shown beside the band.

## Bankability

### What the step stores

For each view the step stores these metrics:

- Net present value at the cost of capital, at the social rate and at the view's
  rate.
- Project and equity rate of return, real.
- The lowest and the average debt service cover ratio, and the list of years
  below `block9.dscr_covenant`.
- The loan life cover ratio.
- The payback year, on the undiscounted project flow.
- The levelised cost of supply and the average tariff, at the view's rate.

For the four operating models side by side it stores the gap in two accounts,
the net present value and the cost-covering tariff.

The step has no hurdle rate and makes no pass or fail test. Nothing in the tool
says "bankable" or "not bankable".

### Sections computed on request

The Bankability page asks for eight more sections. They are computed on request
from the designs the run stored at the affordable tariff and, where the search
found a fixed point, at the cost-covering tariff. They exist for the investor's
view only. They are not part of the run's stored outputs, and a request changes
nothing in the run. Nothing is sized or dispatched again.

| Section | What it gives |
|---|---|
| A | Returns before support: project rate of return, net present value at the cost of capital and at each hurdle, simple and discounted payback |
| B | The support that brings the net present value to zero at each hurdle, by the two-account rule above |
| C | Whether the site covers its running costs: sales over running costs, margin, revenue per connection and month, and the revenue per connection that would break even |
| D | The loan the site's own cash flow before support can carry |
| E | The funded structure: the grant of B at the cost of capital, then D's loan, then equity |
| F | Sources and uses, and the cash need month by month until the grant is paid |
| G | Stresses, one change at a time |
| H | How far book value and a year of sales would cover D's loan if the grid arrived |

| Parameter | Value | Unit | Tag |
|---|---|---|---|
| `bankability.hurdles_nominal` | 0.11, 0.15 and 0.20 | per year, nominal USD | P |
| `bankability.dscr_sizing` | 2.0 | ratio | P |
| `bankability.tenor_years` | 10 | years | P |
| `bankability.debt_rate_real` | empty, takes `finance.cost_of_debt_real` | per year, real | D, placeholder |
| `bankability.debt_currency` | hard | | D |
| `bankability.gearing_cap` | 0.70 | share of the year-0 capital | P |
| `bankability.build_months` | 12 | months | D, assumed |
| `bankability.grant_first_share` | 0.40 | share of the grant | P |
| `bankability.grant_second_months` | 3 | months after commissioning | P |
| `bankability.approval_lag_months` | 6 for Mozambique, 0 elsewhere | months | D, the length is assumed |
| `bankability.bridge_rate` | 0.175 | per year, nominal | P |
| `bankability.stress_demand` | -0.25 | share of kWh sold | P |
| `bankability.stress_tariff` | -0.25 | share of the tariff | P |
| `bankability.stress_om` | 0.25 | share of the operating cost | P |
| `bankability.stress_collection` | -0.10 | share of the payment rates | D, assumed |
| `bankability.devaluation_steps` | 0.10, 0.20 and 0.30 | share of the exchange rate | P |
| `bankability.devaluation_year` | 1 | year | D, assumed |
| `bankability.small_loan_share` | 0.10 | share of the year-0 capital | D, assumed |
| `bankability.arrival_revenue_months` | 12 | months | P |

The user can change five loan terms on the page: cover ratio (1 to 10), tenor (1
to 40 years), real rate (-0.5 to 1), currency and gearing cap (0 to 1). These
change the answer on the page only. Nothing is stored.

**Hurdles.** The three hurdles are not a test on the equity return. Each sets
the discount rate of B's support rule and of a net present value. A hurdle $h$
in nominal US dollars is used at its real value, $(1+h)/(1+\pi_u) - 1$. Where
the running costs are not covered, B's row gives the operating subsidy and no
grant figure.

**The loan of D.** Each year from 1 to the tenor, the permitted debt service is
the cash available for debt service before support, floored at zero, over
`bankability.dscr_sizing`. There is no grace period. The loan is the present
value of that service at the loan's nominal rate, capped at
`bankability.gearing_cap` times the year-0 capital. The result says which of the
two limits binds. The loan is sized on this one site's own cash flow, with no
draws. The result labels it the site's share of a portfolio facility, but no
other site enters the sizing. Pooling across sites exists only in the optional
portfolio structure (`block9.finance_structure` set to `portfolio`), which is
off by default.

**Grant timing in E and F.** E's equity return assumes the grant is paid as the
capital is spent. F alone models a grant paid after commissioning. In F the
capital is spent evenly over the build, the loan is drawn in the last month of
the build, 40% of the grant is paid at commissioning plus the approval lag, and
the rest 3 months later. Equity is spent first and bridge capital at
`bankability.bridge_rate` covers the rest. F then shows the equity return net of
the bridge cost, beside E's. Where the grant and the loan pay at least 99% of
the build, no equity return is given.

**Stresses in G.** Each stress rescales the stored revenue or costs. Fuel does
not fall when demand does, which makes the demand stress conservative. The
devaluation steps are run twice: once with the tariff never following, and once
with the tariff catching up at the next tariff review. The second case is
skipped when the tariff is indexed to the US dollar.

**Cover in H.** For each year the loan of D is outstanding, the cover is net
book value plus 12 months of sales, over the loan balance. A second ratio uses
12 months of EBITDA, floored at zero, in place of sales. It is a constructed
test built on Mozambique's grid-arrival rule. On a run in another country it is
shown as an illustration.

**Self-check.** The page rebuilds the grant per connection from the stored
design and compares it with the stored headline. The two must agree within USD
0.011.

**Gap between the views.** The page also splits the gap between the planner's
and the investor's grant per connection, and between their cost-covering
tariffs, into five factors: the cost of capital, corporate tax, VAT and duty,
the operator's staff, and how customers pay. The split is a Shapley split over
every order of the factors. A factor under 5% of the gap is listed as minor.

The answer also carries a list of what was not assessed: track record, audited
accounts, permits and the concession, an environmental and social management
system, verified metered data, guarantees, insurance and the cost of a currency
hedge.

## Alternatives

### Grid extension

The grid and the mini-grid serve the same customers with the same energy through
the same low-voltage network. By default both are valued at the view's own rate
(`block9.grid_comparison_same_basis`, on). The utility's rate
(`block9.utility_rate_real`, 0.08, a placeholder) is read only when that switch
is off.

The mini-grid's net present cost is

$$NPC_{mg} = \sum_{y=0}^{H} \frac{K_y + O_y + R_y}{(1+r)^{y}} + \sum_{y=1}^{H} \frac{E_y\,\frac{u}{1-u}\,v}{(1+r)^{y}}$$

with $O_y$ the operating cost of year $y$, $u$ the share of demand the plant
does not serve (from the Supply step) and $v$ the cost of lost load in USD per
kWh (`block6.cost_of_lost_load_usd_kwh`, 1.0, a placeholder). The second term is
there only while the switch above is on.

The grid's net present cost without its medium-voltage (MV) line is

$$NPC_0 = N + X + \sum_{y=1}^{H} \frac{E_y\,c\,(1+\ell)}{(1+r)^{y}} + h\,\bar{p}\,v\,A$$

with $N$ the capital cost of the low-voltage network and connections in US
dollars, $X$ the transformer in US dollars, $c$ the utility's cost of supply in
USD per kWh, $\ell$ the loss share, $h$ the outage hours per year, $\bar{p}$ the
mean load in kW (mean yearly kWh over 8,760) and
$A = \sum_{y=1}^{H} (1+r)^{-y}$.

The MV line costs, per km of priced route and with its upkeep,

$$c_{km} = m\,\tau\,(1 + o\,A)$$

and the distance at which the grid and the mini-grid cost the same is

$$d^* = \frac{NPC_{mg} - NPC_0}{c_{km}\,\rho}$$

in km of straight line from the edge of the site, with $\rho$ the km of priced
route per km of straight line. $\rho$ is the headline route's own ratio, or
`block9.grid_detour_factor` where no route was found.

| Symbol | Parameter | Value | Unit | Tag |
|---|---|---|---|---|
| $m$ | `catalogue.grid_mv_line_33kv` | 25,698.89 (low 22,026.43, high 40,373.15) | USD/km | D, sourced |
| $\tau$ | `catalogue.grid_terrain_multiplier` | 1.0 (low 1.0, high 1.6) | factor | D, a documented choice |
| $o$ | `catalogue.grid_line_om` | 2 | % of capital per year | D, placeholder |
| $X$ | `catalogue.grid_transformer` | 70 | USD/kVA | D, placeholder |
| $c$ | `catalogue.grid_cost_of_supply` | 0.10 | USD/kWh | D, placeholder |
| $\ell$ | `catalogue.grid_td_losses` | 15 | % | D, placeholder |
| $h$ | `catalogue.grid_outage_hours` | 500 | hours per year | D, placeholder |
| | `catalogue.new_substation_hv_mv` | 2,230,000 | USD each | D, placeholder |
| | `block9.grid_detour_factor` | 1.3 | ratio | D, placeholder |
| | `block9.grid_offroad_multiplier` | 1.5 | ratio | D, placeholder |
| | power factor and transformer loading | 0.9 and 0.8 | ratio | D, assumed (hard-coded) |

- **Transformer.** It is priced per kVA, not by rating. Its size is the peak in
  kW over the power factor and the loading.
- **Losses.** One flat share on all the energy, not a loss computed on the new
  line.
- **Reliability.** One number of outage hours a year, from the cost catalogue,
  times the mean load. There is no outage profile and no country value.
- **MV line.** Always the 33 kV row.
- **Terrain.** One catalogue factor, 1.0 at its central value. There is no cost
  surface. The route itself only knows road from off-road.
- **A negative $d^*$** means the mini-grid costs less than the grid even with no
  MV line at all. The verdict then says the mini-grid costs less at any
  distance for this demand.

**The route.** A separate step finds the MV route from the power house to the
grid. It runs one shortest-path search (Dijkstra) on the road graph. An off-road
leg counts 1.5 times its length. The route may attach anywhere on the target
line. The priced length is the road metres plus 1.5 times the off-road metres.
Water is not an obstacle. Where no road helps, the route is the straight line.
Where the step found no route at all, the straight line times the detour factor
is priced, and the result says so.

**Which distance.** The headline is always the mapped connection point from the
Context step: today's for a design of today, or the one mapped by the as-of year
for a back-cast. The predicted line of gridfinder is a second layer read beside
the headline. It never becomes the headline. When it is nearer than the mapped
line, the result carries a warning sentence. A published distance typed by the
user (`block9.grid_distances_named`) is a named sensitivity. A high-voltage
corridor is priced with a new substation.

**The band.** The break-even distance has a low and a high end. They are not
P10 and P90 of draws. No draws are made. The low end sets the mini-grid's low
cost against the MV row's high price, and the high end the reverse. The
mini-grid's low and high scale the present value of its capital by the Costs
step's P10 and P90 over P50. Terrain stays at its central value in the band. Its
low and high are run as a sensitivity of their own, and the MV row's high times
terrain's high is shown as a labelled stress, not as a band.

Each layer's priced route is read against the band in km of route: above the
high end "mini-grid", below the low end "grid", inside "too close to call".

**The verdict.** It names the grid or the mini-grid at the headline distance.
There is no three-way winner. The cost of solar home systems is printed beside
the two.

**The table.** It has six rows: low-voltage network and connections, supply, net
present cost, cost per connection, levelised cost per kWh served, and hours
without supply a year. Each row holds a label and three amounts. The rows carry
no source or tag of their own. Sources and tags are on the parameters.

### Solar home systems

In the comparison the solar home system is one kit per household, not a system
matched to the service.

| Parameter | Value | Unit | Tag |
|---|---|---|---|
| `catalogue.shs_kit_50` | 199.10 | USD per kit | D, sourced |
| `catalogue.shs_kit_100` | 587.05 | USD per kit | D, sourced |
| `catalogue.shs_kit_200` | 900 | USD per kit | D, placeholder |
| `catalogue.life_shs` | 5 | years | D, placeholder |
| `catalogue.shs_payg_uplift` | 1.9946 | ratio | D, sourced |

The kit is the one whose label (50, 100 or 200) is nearest the service level of
the household at the 50th percentile, in watts. The label is watts of panel and
the service level is watts of load, so nothing checks that the kit delivers the
service. The code calls it a proxy. A new kit is bought every
`catalogue.life_shs` years:

$$C_{shs} = \sum_{j \in \{0,\,L,\,2L,\,\dots\},\ j < H} \frac{k}{(1+r)^{j}}$$

with $k$ the kit price in US dollars, $L$ the kit life in years, $r$ the view's
real rate and $C_{shs}$ in US dollars per household. The comparison gives no
levelised cost per kWh for kits. An optional switch, `block9.shs_eligibility`
(off), replaces the pick with a check against product records.

A view by service level exists only in the benchmarks. For each service level it
sets the monthly cost of a kit, spread over its life at the cost of capital, and
the monthly pay-as-you-go payment, against the mini-grid bill at the
cost-covering tariff.

### Grid arrival

Grid arrival is one fixed scenario, not a forecast.

| Parameter | Value | Unit | Tag |
|---|---|---|---|
| `block9.arrival_year` | 10 | year | D, placeholder |
| `block9.arrival_probability` | 0.2 | share | D, placeholder |
| `block9.price_arrival_rules` | off | switch | D |

The Context step does not compute a grid-arrival class yet, so nothing from it
is read here.

After the arrival year sales, operation and replacements stop. The compensation
is paid in the arrival year, the loan balance is repaid in that year, and no
value of the assets left is counted. The step gives the net present value at the
view's rate without arrival, with arrival under the country's rule, and with
arrival and no compensation. It also gives the weighted value

$$NPV_w = (1-p)\,NPV_{without} + p\,NPV_{with}$$

with $p$ the arrival probability, and the value of the rule, which is the value
with compensation less the value with none.

The rule is the country table's (`country.grid_arrival_compensation`).

- `book_value`: the capital and replacements not yet depreciated at the end of
  the arrival year, on a straight line, capital over 20 years and each
  replacement over its own life.
- `nigeria`: the higher of indexed historical cost net of depreciation and
  depreciated replacement cost. If the grid arrives by year 5, 12 months of
  revenue and 5% of the year-0 capital are added. If it arrives by year 10, 12
  months of revenue are added.
- `npv_difference`: priced only when `block9.price_arrival_rules` is on, with a
  placeholder reading. Otherwise it pays nothing.
- `none` or empty: nothing.

The value with arrival can be higher than the value without. This happens when
the project loses money in operation and the rule pays book value: arrival ends
the losses and pays for the assets.

## Results

- The four tariffs of each view, with the two cap flags.
- The search's verdict, every pass with its tariff, need, take-up and grant, and
  the least-support curve where price and take-up never meet.
- The grant per connection with its two parts, and the tariff shortfall beside
  it.
- The instrument table, the toggle waterfall and the P10, P50 and P90 bands.
- The yearly accounts in both currencies and the metrics.
- The four operating models side by side.
- The table at other rates.
- The comparison with the grid: break-even distance, its band, the route, the
  two layers and the six-row table, with the kit cost per household.
- The grid-arrival scenario.
- On request, the Bankability sections.

## Limits

- The two discount rates are placeholders, the same for every country. No
  country cost of capital is shipped.
- Debt share, cost of debt, cost of equity, tenor, grace and cover ratio are
  placeholders. The collection rates, the toggle amounts and the affordability
  share are placeholders too.
- The floor, the ceiling of last resort, the step limits and the grid size of
  the tariff search are hard-coded.
- The tariff cap is a flag. No tariff is held under it.
- The cover ratio of 1.3 is reported and sizes nothing.
- The affordable tariff rests on a wealth map and a national survey, not on a
  survey of the village.
- The grid's cost of supply, losses, outage hours, upkeep and transformer price
  are placeholders. The catalogue's connection fee for the grid
  (`catalogue.grid_connection_fee`) is not read.
- The break-even band is built from catalogue lows and highs, not from draws.
- The grid-arrival year and probability are placeholders, and the arrival class
  of the Context step is not built yet.
- The kit of the solar home system comparison is a proxy picked by its label.
- The connection-fee subsidy and the cross-subsidy between classes are not
  priced.
- The Bankability sections rescale stored cash flows. Several of their inputs
  are assumed with no source: the build time, the length of the approval lag,
  the collection stress, the devaluation year and the small-loan share.
- The app's glossary calls the capital gap "the upfront grant". The code pays
  that grant on every year's capital, as it is spent.
- The app's Bankability text says the site's debt "sits in a portfolio". The
  code sizes that loan on the one site's own cash flow.
- The same text says the grant "comes after the money is spent". Only section F
  models that. Section E's equity return assumes the grant is paid as the
  capital is spent.
- The app's glossary defines the cash available for debt service as what is left
  "after running costs, tax and reinvestment". The code deducts replacements,
  and not the capital spent after year 0.
- The app's glossary says the solar home system is compared "at the same service
  level". The code picks a proxy kit and checks no service. The Business page
  itself says "lower service, a proxy kit".

## Code

- `packages/core/src/gisele/core/finance.py`: `components`, `wacc`,
  `discount_rate`.
- `packages/core/src/gisele/core/block9/rate_scenarios.py`: `rate_scenarios`.
  `packages/api/src/gisele/api/rate_scenarios.py`: `block9_rates`.
- `packages/core/src/gisele/core/block9/cashflow.py`: `annual`, `debt_schedule`,
  `metrics`, `solve_tariff`, `regulator_tariff`, `subsidy`, `gap_split`.
- `packages/core/src/gisele/core/block9/model.py`: `run_business`,
  `consumption_tariffs`, `affordable_tariff`.
- `packages/core/src/gisele/core/block9/residual.py`: `residual`.
- `packages/core/src/gisele/core/block9/loop.py`: `run_loop`, `next_tariff`,
  `detailed_tariff`, `grid_tariffs`, `least_subsidy`.
- `packages/api/src/gisele/api/affordability.py`: `run_pass`,
  `priced_out_tariff`. `packages/api/src/gisele/api/runner.py`:
  `default_offer_for`, `run_discount_rate`, `block9_inputs`.
- `packages/api/src/gisele/api/network_run.py`: `lead_models`.
  `packages/core/src/gisele/core/block7/network.py`: `resolved`.
- `packages/core/src/gisele/core/bankability.py`: `column`, `debt`, `financed`,
  `cash_gap`, `stresses`, `arrival_cover`, `lens_gap`.
  `packages/api/src/gisele/api/bankability.py`: `answer`.
- `packages/core/src/gisele/core/block9/grid.py`: `compare`, `layer_reading`.
  `packages/core/src/gisele/core/block9/route.py`: `route_to_grid`.
  `packages/api/src/gisele/api/grid_route.py`.
- `packages/core/src/gisele/core/block9/spv.py`: `pool`.
- Prices in `packages/data/src/gisele/data/tables/cost_catalogue_v9.csv` and
  `cost_catalogue_06_revised.csv`, country values in `country_table_v0.csv`.

## References

- Bhatia, M. and Angelou, N. (2015). *Beyond Connections: Energy Access Redefined*. ESMAP Technical Report 008/15.
- ESMAP (2022). *Mini Grids for Half a Billion People*. World Bank.
- CrossBoundary (2021), for repayment of appliance credit.
- CrossBoundary Energy Access (2020). *Open-Sourcing Infrastructure Finance for Mini-Grids*.
- IMF (2026). *World Economic Outlook*, April 2026, for US dollar inflation.
- World Bank, Poverty and Inequality Platform and World Development Indicators.
