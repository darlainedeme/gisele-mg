# 13. Field plan

What to check on a visit, in which order, with which form, and what the answers
change.

The plan is not a step of the run. It is put together each time the page, a
form or a download is asked for, from what the run stored. The days, the team
and the checks left out can then change without a new run. Steps 9 and 11 are
read on MicroGridsPy's sizing once it is stored for the view, and on the quick
sizing until then.

## What is on the list

| Part of the list | Rule |
|---|---|
| 14 fixed checks | always listed: three prerequisites, the household survey, consumption, tariff acceptance, the business survey, local prices, staff wages, payment collection, the network walk, the building sample, the operating model, and overhead or underground lines |
| Land for the PV field | a fourth prerequisite, only when step 6 found a plot too small for the PV field and power house, or none |
| Risk rows | one check for each row of step 12 that is sent to the field, highest level first. Land tenure and community acceptance are not repeated |
| Flags of earlier steps | one check for each machine whose start step 8 flagged, the planned phase of each single-phase meter where step 8 ran its unbalance check, a count of businesses where step 5 placed them from a population share, and the checks of the PV plot. A mobile-signal check exists and is off by default |

The list is not built from every proxy or default value of the study. Only the
price sheet is built from tags. It holds each capital and operating line of
step 9 whose unit price is tagged default, without tax lines and lines priced
as a share, largest amount first. The price form adds six fixed local prices
(diesel, two kinds of labour, a pole, sand and a truckload from the nearest
city).

## Order

Three things come first, because the project stops without them. They are the
land tenure of the plot, the community's acceptance and the meetings with the
district authority on the permit steps. A prerequisite cannot be left out.

The rest is ordered by how much the answer could change the result. Step 11
moves each of ten inputs to a low and a high value and recomputes the support
per connection and the present value. The larger of the two changes is the
swing of a check, in USD per connection:

$$s = \max\!\left(\left|G_{high} - G_{low}\right|,\ \frac{\left|NPV_{high} - NPV_{low}\right|}{C}\right)$$

$G$ is the support per connection (USD), $NPV$ the net present value at the
view's rate (USD) and $C$ the connected households of step 4 plus the businesses
of step 5. Every swing comes from this table. None is measured in connection
share or in metres of line.

| Check | Row of step 11 | Range of the row | Scaling of the swing |
|---|---|---|---|
| Household survey | `connections` | households, minus 20% to plus 20% | none |
| Consumption | `demand` | kWh, minus 20% to plus 20% | none |
| Tariff acceptance | `tariff` | minus 20% to plus 20% | none |
| Business survey | `demand` | kWh, minus 20% to plus 20% | times the businesses' share of the kWh |
| Local prices | `capex` | step 9's P10 to P90 | none |
| Staff wages | `opex` | minus 20% to plus 20% | none |
| Payment collection | `payment_rate` | minus 0.10 to plus 0.05 | none |
| Network walk | `capex` | step 9's P10 to P90 | times the network's share of the capital cost |

$$s_{walk} = s_{capex} \cdot \frac{K_{net}}{K}, \qquad s_{business} = s_{demand} \cdot \frac{E_{business}}{E_{business} + E_{homes}}$$

$K_{net}$ is the capital of step 9's network and connection lines and $K$ the
capital of all its lines (USD). $E_{business}$ is step 5's kWh a year. $E_{homes}$
is the connected households times their kWh per connection and month, times 12.

The swing alone sets the rank, largest first. The width of the range is shown
beside it and is not multiplied in, because the swing already spans the range.
For the household survey the width shown is step 4's band of the connection
share, (P90 - P10) / P50. That band is one figure for the whole site, not one
for each section.

Checks with no row (the building sample, the operating model, overhead or
underground, the risk rows and the flags) follow in the order of the list. The
four rows a visit cannot measure (cost of capital, cost of debt, inflation
differential and tax rate) are listed apart as desk checks, with their swing.

## How many homes to visit

The sample for a yes or no question in a section of $N$ households is

$$z = \Phi^{-1}\!\left(1 - \frac{1 - c}{2}\right), \qquad n_0 = \frac{z^2 \cdot 0.25}{e^2}, \qquad n = \frac{n_0}{1 + (n_0 - 1)/N}, \qquad k = \lceil n \rceil$$

$$\text{sample} = \begin{cases} N & k < f \text{ and } N \le f \\ f & k < f \text{ and } N > f \\ \min(k, N) & k \ge f \end{cases}$$

with $c$ the confidence (0.90), $e$ the precision (0.10, so 10 points either
way), $f$ the floor (15 households) and $\Phi^{-1}$ the normal quantile. The
0.25 is $p(1 - p)$ at $p = 0.5$. So $z = 1.645$ and $n_0 = 67.6$. A section with
15 households or fewer is surveyed in full. The floor of 15 applies only to a
larger section. As an example, a section of 12 households gives 12, one of 40
gives 26 and one of 400 gives 58.

Sections come from step 3. $N$ is the sum of the households in the section's
residential buildings that are not already served. The plan gives a number for
each section. It does not pick the households.

| Name | Value | Unit | Tag |
|---|---|---|---|
| `block11.precision` | 0.10 | share | D, assumed |
| `block11.confidence` | 0.90 | share | D, assumed |
| `block11.floor` | 15 | households per section | D, assumed |
| $p$ in the formula | 0.5 | share | hard-coded, assumed |
| `block11.interviews_per_day` | 8 | interviews per person and day | D, placeholder |
| `block11.days` | 5 | days | D until the user sets it (U) |
| `block11.team` | 4 | people | D until the user sets it (U) |
| `block11.per_diem_usd` | 40 | USD per person and day | D, placeholder |
| `block11.vehicle_usd_day` | 90 | USD per day | D, placeholder |
| `block11.trip_usd` | 250 | USD | D, placeholder |
| `block11.budget_spread` | 0.30 | share | D, placeholder |
| `block11.building_sample` | 5 | buildings per class and subtype | D, placeholder |
| `block11.corner_angle_deg` | 35 | degrees | D, assumed |
| `block11.max_points` | 120 | points | D, placeholder |

## Who to meet and where to go

Who to meet is a fixed list of nine groups, each with fixed questions. For
candidate businesses there is one row, the candidate operators, with three
questions (is there a buyer, who would operate it, what would it displace). The
plan does not write an interview for each candidate. A tenth row, the
regulator, needs a licence category that the app does not pass.

The businesses to interview are every row of step 5's list of loads, whatever
its status. Businesses found on the ground and candidates the study placed are
listed together. The first two ranked candidates are added only when step 5
gives its candidates as a list.

The points to visit are a list, not a route.

| Point | Rule | Most |
|---|---|---|
| Plots | the chosen plot and the first three candidate plots other than it | 4 |
| Route points | junctions of three or more legs, line ends, and corners that turn by more than 35 degrees | 60 (half of `max_points`), junctions first |
| Unreachable buildings | the buildings step 8 could not reach, in its order | 20 (a sixth of `max_points`) |
| Existing lines | the middle of each mapped line | 10, hard-coded |
| Businesses | each business with a position | all |
| Building sample | 5 homes, shops and public buildings of each class and subtype, the first 5 when sorted by a hash of the building's id | 5 each |

The building sample is not chosen by how sure the classification is, and no
random number is used. Tree cover, water, steep ground and the length of
service drops are not read. The question at each route point asks the team to
look for them. The points download as GeoJSON and as GPX waypoints, with no
track.

The homes of the building sample are given as points in the default view
(`GISELE_VIEW` unset or `granular`). In the release view
(`GISELE_VIEW=release`) each of them, and any other point within 3 m of a
home's centre, is replaced by the home's 100 m cell, with how many homes to
visit there and a rule for picking them from the cell's road side.

## Schedule and budget

Day 1 holds the visits to the community leader and the district. The community
meeting is on day 2 unless the user leaves it out. The survey days run from
day 2 to the day before the last, or over every day of a visit shorter than 3
days. Each holds

$$\text{capacity} = T \cdot r$$

interviews, with $T$ the team (people) and $r$ the interviews per person and
day, so 32 at the defaults. The survey is not spread across sections by sample
size. The days are filled section by section, in the order of the sections,
then with the businesses. What does not fit stays out, and a note says how many
interviews are left. The last day holds the network walk, the building sample
and the price sheet.

The budget, in USD, with $D$ the days, $d$ the per diem, $v$ the vehicle per
day and $t$ the return trip:

$$B = T \cdot D \cdot d + D \cdot v + t, \qquad \text{range} = B\,(1 \pm 0.30)$$

The per diem, the vehicle and the trip are placeholders. No country rate is
read.

## Forms

Four forms are written as XLSForm workbooks for KoboToolbox and ODK, in English
and Portuguese and in no other language. They cover the households, the
businesses, interviews with key people and a sheet of local prices. Every form
opens with a consent text. The household form shows the study's offer and draws
one of four ways to pay the connection price on the phone at the interview: at
once, or over 3, 6 or 12 months.

The forms are not offered as CSV. The CSV downloads are the empty templates of
the files that come back, and the price template comes filled with the lines of
the price sheet. The test suite converts each form with pyxform. A download is
not checked again.

## What comes back

A file that comes back is a CSV. On upload it is checked against its schema. A
file that fails is not stored, and its problems come back by row and column. A
file that passes is stored for the site. Nothing changes in the study until the
user starts a new run from the stored files. The first run stays as it was.

| File | Goes into | Read by the new run |
|---|---|---|
| Household survey | step 4's surveyed households | yes |
| Business survey | step 5's business list, tagged measured | yes |
| Price quotes | step 9's catalogue, as quotes tagged measured | yes |
| GPS points and observations | stored | no |
| Key-informant answers | stored | no |

A household answer carries the id of its home's 100 m cell. The answers of a
cell go to its homes in a fixed order, the homes of the building sample first.
A home that said yes connects, one that said no stays out, and the rest stay
modelled. A quote in local currency is converted at the country table's
exchange rate.

## Results

The ranked checks with their swing and width, the sample for each section, who
to meet, the businesses, the points, the price sheet, four decisions to take on
site, the schedule and the budget.

## Limits

- The plan is computed on request and is not stored with the run.
- The order depends on which sizing is read. It can change when MicroGridsPy's
  result arrives.
- There is no route search and no order of visit for the points.
- $p$ is fixed at 0.5 and the precision holds for each section. There is no
  design effect, no allowance for refusals and no precision for the whole site.
- The sample is not even across the site. A small section is sampled at a
  higher rate than a large one: in the example above, 65% of 40 households
  against about 15% of 400. The app's Community page says sections let a team
  sample homes evenly across the whole site.
- The households of a section are the ones step 3 gives each building, not a
  count on the ground.
- The schedule takes every member of the team as an interviewer and has no
  travel time.
- Interviews per day, per diem, vehicle, trip, the budget range, the size of
  the building sample and the most points are placeholders.
- The app passes no licence category and no existing generator, so the
  regulator's row and the question of keeping a generator never appear.
- Three of the five kinds of file that come back change a new run. GPS points
  and key-informant answers are stored, and no step reads them yet.
- The way to pay is drawn on the phone, outside the run's seed.
- Until the server is set to the release view, sampled homes leave the tool as
  points.

## Code

- `packages/core/src/gisele/core/block11/plan.py`: `build_plan`, `sample_size`,
  `z_of`, `_items`, `risk_items`, `context_items`, `rank`,
  `swing_per_connection`, `range_width`, `informants`, `route_points`,
  `building_sample`, `points`, `to_cells`, `prices`, `schedule`, `budget`,
  `gpx`.
- `packages/core/src/gisele/core/block11/cells.py`: `HomeCells`, `rule`.
  `packages/core/src/gisele/core/block11/forms.py`: the four forms.
  `packages/core/src/gisele/core/block11/returns.py`: `validate`,
  `household_answers`, `template`.
- `packages/api/src/gisele/api/fieldplan.py`: `inputs`, `form_rows`,
  `check_xlsform`, `rerun_params`. `packages/api/src/gisele/api/release.py`:
  `mode`. `packages/api/src/gisele/api/engine.py`: `engine_of`.
- `packages/core/src/gisele/core/block9/model.py`: `_tornado` (the rows the
  swings come from).

## References

- KoboToolbox and ODK XLSForm, https://xlsform.org
