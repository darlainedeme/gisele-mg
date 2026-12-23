# 5. Productive use

The businesses that would buy electricity, the ones already there and the ones
the place could support.

Three groups make up the productive users of a default run:

1. the businesses found on the map or pinned by the user,
2. small businesses added until a count per 100 households is met, half of them
   run from homes,
3. machines sized from a local resource (a mill, a pump, a cold room), one unit
   for each activity that passes the screen.

Tags in the tables: M measured, P proxy, D default, U user. Parameter names are
the keys of the parameter register, without the `block4.` prefix unless another
block is named. A name in capitals is a constant in the code, and
`units_per_1000_households` is a column of the activity catalogue.

## How many

Two figures exist and they do different jobs. The count per 100 households
sets the total. The figures per 1,000 households, one for each activity, only
split that total between activities. Neither applies to the machines.

| Name | Value | Unit | Tag |
|---|---|---|---|
| `productive_users_per_100_households` | 5 low, 8 central, 15 high | users per 100 households | P |
| `household_entrepreneur_share` | 0.5 | share of the users | P |
| target year (`TARGET_YEAR`, hard-coded) | 5 | year | D |
| `logistic_years` | 3 | years | D |
| units of each machine (`UNITS_PER_CANDIDATE`, hard-coded) | 1, a placeholder | units | D |

The count is one total. It includes the businesses found on the map and the
businesses run from homes. It is the same for every kind of settlement, because
no study gives it by size. The low value comes from a national building census,
the central one from one published village count and the high one from AMDA's
benchmark. Counting the businesses is one of the first jobs of the field visit.

The number of businesses to add in year $y$ is

$$A(y) = \max\left(0,\; H(y)\,\frac{\rho}{100} - F\right) \quad \text{for } y \ge 5$$

$$A(y) = A(5)\cdot L(y) \quad \text{for } y < 5, \qquad L(y) = \frac{1}{1 + e^{-k\,(y - T/2)}}, \quad k = \frac{\ln 19}{T/2}$$

with $H(y)$ the households of the place in year $y$, $\rho$ the count per 100
households, $F$ the number of businesses found, and $T$ the `logistic_years`.
$L$ reaches 95% in year $T$. Each result is rounded half up to whole users.
Businesses found are kept even where they exceed the count.

$H(y)$ counts every household present, connected or not. Where the demand
step has a household index (the default), $H(y)$ is today's households in every
year, so the places and their mix are fixed. Each added business, each found
business and each home business then stands for as many as the year's index
says, and its load is multiplied by it. Machines stay at one.

Half of the users run from homes. Each year the number asked for is

$$N_{home}(y) = 0.5\,\big(F + A(y)\big)$$

rounded half up. They are taken only from the added places of a shop-like
activity (shop, phone charging, tailoring, hair salon or barber, mobile money),
in the order of placement. Where those places are fewer, the number stops at
their count. The half comes from one national building census, in which about
half of rural productive buildings are homes with a shop.

A home business has no meter of its own and no load of its own activity. It
draws the day of a small business of the older type table, and that load is
spread over the connected households.

The machines stand beside this total. Each activity that passes takes one
unit, in every year and in every scenario. One unit is a placeholder. It is not
a count from crop output, so a place with ten times the crop still gets one
machine. The irrigation pump is the one exception: its case gives a number of
pumps, and one pump is placed on each building within 1,000 m of the field
edge, nearest first, up to that number.

A third figure, `density_per_100_households` (12 users per 100 connected
households), belongs to an older count. It has no effect unless the run option
`productive_v2` is off.

## Which ones, and where

### Businesses found on the map

Businesses found in the data come first. A business the user pins or lists
from a survey is taken as given. The others are the unserved commercial and
industrial buildings and the markets of the map. They use an older table of 16
types whose powers and daily energies are all marked placeholder. The type is
read in this order: a mill tag, an industrial building (the type of a mapped
place inside it, else small manufacturing), an entertainment tag, a market tag
(the stalls as one shop load), a mapped place inside the footprint, any other
building tag (a shop).

Where the map carries none of these, the type is not observed. It is drawn in
each draw from fixed sector shares (shop 0.40, bar or restaurant 0.12, phone
charging 0.10, hair salon 0.10, tailoring 0.10, guest house 0.04, a placeholder
split). The energy of these types is scaled by one factor so that their mean
equals AMDA's commercial use per user, 13.1 kWh a month in Eastern and Southern
Africa and 39.8 in Western and Central Africa.

### Screening

The catalogue holds 37 activities. 32 of them have criteria and are screened.
The other five are never proposed: the mine (entered by the user only), the
telecom tower, the school ICT room, street lighting and the vaccine fridge.

Each criterion reads one feature of the site, such as crops within reach,
distance to a road or a market, perennial water, cattle and the number of
households. It is turned into a value from 0 to 1 by one of three functions:

$$\text{ramp}(x) = \min\left(1, \max\left(0, \frac{x-a}{b-a}\right)\right), \qquad \text{decay}(x) = 0.5^{\,x/a}$$

or a step table, which also reads yes or no features. $x$ is the feature, $a$
and $b$ the bounds of the criterion (for the decay, $a$ is the distance or
travel time at which the value halves). An unknown feature takes the value, and passes or
fails its gate, as the criterion states for that case.

Criteria are averaged by their weights inside three parts (resource, market,
demand). The parts are added with the weights of the activity's group, taken
over the parts the activity has. A criterion of a fourth kind, a constraint
(the protected area, and the truck road of the sawmill), only gates and does
not enter the score.

| Group | Resource | Market | Demand | Tag |
|---|---:|---:|---:|---|
| village (5 activities) | 0.30 | 0.10 | 0.60 | D, assumed |
| surplus (8) | 0.45 | 0.35 | 0.20 | D, assumed |
| local (18) | 0.10 | 0.20 | 0.70 | D, assumed |
| guest house, a group of its own (1) | 0.20 | 0.50 | 0.30 | D, assumed |

An activity that fails a gate scores zero. Every screened activity has one gate
in common: at most 0.99 of the site inside a protected area. Sixteen have only
that one. The others, at their central values:

| Activity | Gate | Tag |
|---|---|---|
| hammer mill, cassava grater, rice huller, grain dryer, thresher or sheller | at least 150 households | D |
| cold room, ice maker, fish dryer | fishable water within 5 km, and a town of 50,000 people within 8 hours | D |
| feed mill | at least 60 t of maize a year to process (the tonnage in reach times the share processed locally) | D |
| oil expeller | at least 60 t of oilseed a year to process, on the same rule | D |
| milk chiller | at least 8 cattle per km2 within 5 km, and a town of 50,000 people within 4 hours | D |
| irrigation pump | cropland share near water at least 0.1, slope at most 8%, perennial water within 1,000 m | D |
| water kiosk | nearest water point at least 500 m away | D |
| sawmill | tree cover share within 10 km at least 0.3, and road access score at least 0.7 | D |
| phone charging | mobile coverage at least 0.4 | D |
| mobile-money agent | mobile coverage at least 0.8 | D |

The screen always reads the central values, in every scenario. The same score
is drawn again 200 times with random weights (a Dirichlet distribution around
the defaults, concentration 20, fixed seed) to see how often the ranking holds.
That is a report and changes nothing.

The screen does two different things:

- **Activities with a figure per 1,000 households** (17 small businesses such
  as shops, salons and tailoring). Only the gates matter. An activity that
  passes takes part in the split below, and its score does not change its
  number of seats.
- **Activities without one** (20 activities, of which 15 are screened: the
  hammer mill, cassava grater, rice huller, oil expeller, grain dryer, thresher
  or sheller, feed mill, cold room, ice maker, fish dryer, milk chiller,
  irrigation pump, water kiosk, sawmill and guest house). A candidate enters
  the run only when it passes its gates and scores at least 0.75
  (`STRONG_SCORE`, hard-coded, a default), has a load, and the site has no
  found business of the same activity. This page calls them the machines.

### Splitting the count

The added businesses are split among the activities that pass, using the
figures per 1,000 households as weights. The split is a highest-averages seat
allocation (D'Hondt), not a proportional share. Seats are given one at a time.
Each seat goes to the activity with the highest

$$\frac{w_a}{s_a + 1}$$

with $w_a$ the weight of activity $a$ and $s_a$ the seats it already holds.
Ties go to the first activity id in alphabetical order. $s_a$ starts at the
number of businesses of that activity found on the map, so a type the place
already has gets fewer new ones.

| Activity | `units_per_1000_households` (low, central, high) | Tag |
|---|---|---|
| shop | 25, 75, 175 | D, assumed |
| phone charging | 5, 15, 35 | D, assumed |
| tailoring | 6, 12, 24 | D, assumed |
| carpentry | 5, 10, 20 | D, assumed |
| hair salon or barber | 4, 8, 16 | D, assumed |
| bar or restaurant | 1, 2, 4 | D, assumed |
| welding, cinema or TV hall, chest freezer, egg incubator, poultry brooder, soap making, bakery, agro-input shop, mobile-money agent | 1, 2, 5 each | D, assumed |

No published source gives businesses per 1,000 households for any activity.
The values for tailoring, carpentry, hair salons and bars are kept from village
counts in one country study of PRODUSE, halved and doubled for low and high.
The shop and phone charging values are derived from AMDA's commercial users per
100 households. The rest are set at one for every 500 households, an
assumption.

Small weights can take no seat at all. As an example, with weights of 75, 12
and 10 and five seats, the first activity takes all five, because 75 divided by
5 is still above 12. A proportional share would have given it about four.

Hair salon and barber are one activity. The brick press has a weight in the
catalogue (1, 2, 5) but is taken out of the split and follows its own rule
below.

### Placing

Small businesses are placed on a suitability surface, one for each activity,
on cells of 100 m (the cell doubles until the grid holds at most 40,000 cells):

$$C(\text{cell}) = S(\text{cell}) \cdot L(\text{cell})$$

$S$ is the activity's score with road access and distance to water read at the
cell. $L$ is the activity's placement rule read at the cell, scaled from 0 at
the worst cell of the site to 1 at the best. Every rule of the surface is a
placeholder.

A building takes the value of its nearest cell. The buildings that can take a
business are the unserved homes and commercial buildings that have no found
business and no machine. For each seat, the activity takes its free building
with the highest value, ties going to the first building id. A building takes
one added business. A user with no building left is reported as not placed and
adds no demand. So siting is a ranking with an id tie-break. It is not an
optimisation and not a random draw.

Machines are placed by the rule of their activity:

| Rule | Activities | Where |
|---|---:|---|
| roadside | 13 | the commercial building nearest the main road (any building where none is commercial), ties to the first building id |
| market cluster | 11 | the commercial building with the most commercial neighbours within 150 m |
| landing site | 3 | a landing, pier or fish-market tag within 1 km, else the point of the outline nearest fishable water |
| field edge | 2 | the point of the outline nearest perennial water |
| centre of gravity | 3 | the centre of the households weighted by building footprint, moved to the nearest road and out of any no-go area |

The roadside rule does not look at the activity. So every roadside machine of
a site lands on the same building. A point that is not a building is served
from the nearest building the network can reach. The user can drag any
candidate, and the business case does not depend on the point.

### Brick presses

Brick presses follow their own rule when `productive_fixes_bp2` is on (the
default). The new houses around the place give a demand for blocks, and a press
is placed only where that demand is large enough.

$$D = N \cdot \omega \cdot B, \qquad B = p \cdot h \cdot (1 - o) \cdot b$$

$$K = r \cdot t \cdot d \cdot M, \qquad n = \begin{cases} 0 & D/K < \tau \\ \min\left(\lceil D/K \rceil,\ n_{max}\right) & \text{otherwise} \end{cases}$$

$D$ is the demand in blocks a year, $N$ the new houses a year, $\omega$ the
share of them with block walls, $B$ the blocks a house needs, $p$ the perimeter
of a house in m, $K$ the blocks one press makes in a dry season of $M$ months
and $n$ the presses needed. Presses already found are taken off $n$.

| Name | Symbol | Value | Unit | Tag |
|---|---|---|---|---|
| `brick_press_kw` | | 7.5 | kW, three-phase | P |
| `brick_press_blocks_per_hour` | $r$ | 187.5 | blocks an hour | P |
| `brick_press_shift_h` | $t$ | 8 | hours a day | P |
| `brick_working_days_month` | $d$ | 22 | days a month | D, placeholder |
| `brick_press_trigger` | $\tau$ | 0.3 | share of one press's season | D, placeholder |
| `brick_press_cap` | $n_{max}$ | 2 | presses a site | D, placeholder |
| `brick_market_ring_m` | | 2,000 | m around the outline | D, placeholder |
| `brick_wall_height_m` | $h$ | 2.4 | m | D, placeholder |
| `brick_openings_share` | $o$ | 0.15 | share of wall area | D, placeholder |
| `brick_blocks_per_m2` | $b$ | 33.33 | blocks per m2 of wall | P |
| `brick_wall_share` | $\omega$ | 0.05, 0.10, 0.25 | share of new houses | D, placeholder |
| `brick_press_load_factor` | | 0.5, 0.7, 0.9 | share of rated power | D, placeholder, no source |
| `brick_road_m` | | 100 | m to a road trucks can use | D, placeholder |

$N$ is the new buildings a year around the place, divided by the buildings
per household of the site. The new buildings are the trend (the least-squares
slope, never below 0) of the yearly building counts of 2018 to 2023 over the
ring, which is the outline widened by 2,000 m. Where the footprints first seen
inside the outline in those years are fewer than the outline's own trend, the
ring's trend is scaled down by that ratio. Without those counts, the new buildings are the households the demand
step adds a year times the buildings per household. With neither, no press is
placed. The perimeter is that of a rectangle with sides in the ratio 1.2 and
the area of the median home (30 m2 where unknown).

With `productive_sources_bp3` on (the default), $\omega$ is read from a table
by province of the share of households with cement block walls (P, a stock of
existing houses used for new ones). Where the province is not in the table the
table's national rural share, 0.069, is used. The three placeholder values
apply only with that switch off.

A press is placed on a building within 100 m of a road trucks can use, the one
with the highest suitability value, ties to the first building id. It works in
the dry season only, from the first month of the main harvest to the month
before planting. Where no seasonal calendar covers the place, no press is
placed. The placed presses make their share of the blocks demanded, at most
their season's capacity. The energy for each block is 7.5 kW divided by 187.5
blocks an hour, times the load factor. Like the machines, presses stand beside
the count.

The catalogue row of the brick press gives 9 kW. The rule above gives 7.5 kW,
and the rule is the one used while `productive_fixes_bp2` is on. The 9 kW value
is read only with that switch off, when the press goes back into the split.

## The load

**Rating.** The rated power of a candidate is the central catalogue value of
its activity. It is not sized to the site. A found business keeps the rating of
the older type table. A catalogue activity is three-phase where its row says
so. A found business is three-phase where its type says so or its rating is
5 kW or more (`three_phase_kw`).

**Energy.** Only the energy can follow the site. Four machines take a crop
tonnage: the hammer mill, the cassava grater, the rice huller and the thresher
or sheller. Their yearly energy is the tonnage $Q$ of the business case below
times the electricity for each tonne. Six more activities have a case of their
own with one bound read at the site: the oil expeller (oilseed in reach), the
ice maker and the fish dryer (the catch of the place's boats, counted from its
households), the milk chiller (cattle around the place), the irrigation pump
(cropland within 1 km of perennial water) and the water kiosk (households).
The cold room takes a fixed daily energy.

Every other activity takes, in this order, an observed monthly energy from the
catalogue, the catalogue's daily energy, or rated power times hours, duty cycle
and working days. That includes the feed mill, the grain dryer and the sawmill,
whose energy has no tonnage bound.

**Hourly shape.** Each activity has a stored day of 24 shares that add to 1.
The run multiplies it by the daily energy. The shapes were generated once with
RAMP, at one-minute steps over a year, and stored with the generator's version
and seed. RAMP does not run during a study. With `productive_fixes_bp2` on, an
hour above the rated power is cut to it and the excess moved to the other open
hours. Energy that does not fit is dropped and reported.

**Days and seasons.** A machine that works 300 days a year would otherwise
have its working day repeated on all 365. With `machine_working_days` on (the
default), the day in the load is scaled to the year's average, so the year's
energy is that of the case. With `productive_seasonality` on (the default),
monthly factors with a mean of 1 move that energy through the year. A mill or a huller runs at its off-season
factor (0.825 central) outside the main harvest months. A sheller or a dryer
runs in the harvest months only. An irrigation pump runs on the days of its
case (150 central) that end before planting. The months come from FEWS NET's
calendar for the site's province. Where that calendar has no planting months,
the pump uses the calendar of one central province as a proxy. Without harvest
months the other loads stay flat through the year.

**Price.** `elasticity` is 0, so businesses do not respond to the tariff in a
default run. A named scenario sets it to -0.5 (range -1.0 to -0.2). No
estimate for small businesses was found, so the value is assumed. The count of
businesses follows all households, not the connected ones, so it does not move
with the tariff either.

## Into the design

- **Network.** Each business and each machine is a customer on its own meter
  at its building, and is always connected. With
  `block7.coincident_design_load` on (the default) each load enters at its own
  value in the hour of the year's highest total load, from its daily shape. A
  second case, the hour of the highest productive load, must pass too, and
  there a transformer also carries its largest machine at running power (70%
  of rating, `block7.productive_load_factor`). A load that is shut in the
  design hour keeps 0.001 kW. With the switch off, every load stands at 70% of
  its rating on top of the households' evening peak.
- **Supply.** The productive day (P50) is repeated through the year and added
  to the hourly year of households and public buildings. With seasonality on,
  the loads that follow the harvest are scaled by month, and each year's energy
  is unchanged.
- **Billing.** `block9.productive_tariff_ratio` is 1.0. Businesses pay the
  household tariff unless the user enters another ratio.
- **Home businesses** add load to the connected households and add no
  connection.
- **Irrigation pumps** have a meter each in the network, the costs and the
  load. They are not counted as connections in figures per connection.

## Motor start

The check is part of productive use as a method. It runs in the network step,
and its results are shown on the Network page (page 8), not on the Productive
use page.

Every machine with a motor is checked at its pole on the finished design. The
start draws

$$S = \frac{m \cdot P_m}{\eta \cdot \cos\varphi}$$

in kVA, with $P_m$ the motor in kW, $m$ the multiple of the rated current,
$\eta$ the efficiency and $\cos\varphi$ the running power factor. The dip at
the pole, as a share of nominal voltage, is

$$\Delta v = k_l \,\frac{1000\,S\,(R\cos\varphi_s + X\sin\varphi_s)}{V^2} \;+\; k_t\, u_k\, \frac{S}{S_t}\,(0.555\cos\varphi_s + 0.832\sin\varphi_s)$$

with $R$ and $X$ the resistance and reactance of the line from the source to
the pole in ohm, $V$ 400 V, $\cos\varphi_s$ the power factor at start, $u_k$
and $S_t$ the short-circuit impedance and the kVA of the transformer (the
second term applies only behind a transformer). $k_l$ is 1 and $k_t$ is 1 for
a three-phase machine or behind a single-phase transformer. They are 6 and 3
for a single-phase machine on a three-phase line.

A start passes when the dip is within the limit, the voltage at the pole before
the start (at the P50 load) minus the dip stays above the minimum, and the
start plus the site's peak stays within the surge of the battery inverter.

| Name | Symbol | Value | Unit | Tag |
|---|---|---|---|---|
| `block7.motor_start_multiplier` | $m$ | 6.0 | x rated current, direct on line | D, placeholder |
| `block7.soft_starter_multiplier` | $m$ | 3.0 | x rated current | D, placeholder |
| `block7.vfd_multiplier` | $m$ | 1.2 | x rated current | D, placeholder |
| `block7.motor_start_pf` | $\cos\varphi_s$ | 0.35 (0.95 with a drive, hard-coded) | | D, placeholder |
| `block7.motor_efficiency` | $\eta$ | 0.85 | share | D, placeholder |
| `block7.power_factor_productive` | $\cos\varphi$ | 0.8 | | D, placeholder |
| `block7.motor_dip_limit` | | 0.10 | share | D, placeholder |
| `block7.motor_min_start_pu` | | 0.80 | per unit | D, placeholder |
| `block7.inverter_surge_factor` | | 2.0 | x inverter rating | D, placeholder |
| `block7.transformer_uk` | $u_k$ | 0.04 | share | D, placeholder |
| `block7.soft_starter_usd_per_kw` | | 35 | USD per kW | D, placeholder |
| `block7.vfd_usd_per_kw` | | 90 | USD per kW | D, placeholder |

**The motor checked.** The older type table is read first. It gives the
largest motor of nine types: milling 11 kW, oil pressing 5.5, drying and
threshing 3.0, carpentry 2.2, cold storage 3.0, milk chilling 2.5, irrigation
pumping 2.2, water pumping 1.5 and small manufacturing 1.5. Then fifteen
catalogue activities are taken as driven by a motor of their rated power.
Carpentry is in the first table, so a carpentry workshop is checked at 2.2 kW
although its catalogue rating is 2.5 kW. A brick press placed by its rule is
checked at 7.5 kW.

**The fix.** With `block7.motor_start_fixes` on (the default) there is no
fixed order. A machine that fails takes the cheapest priced option that
passes, the smaller dip winning a tie:

- a three-phase machine: a soft starter, or a variable-speed drive,
- a single-phase machine: a three-phase motor with a drive on its single-phase
  connection, or a single-phase soft starter, or a three-phase motor on a
  three-phase connection where the line carries three phases (USD 170 for the
  meter step, hard-coded, plus two more wires on the drop).

Prices come from a table of listed units (`motor_equipment_v1.csv`). For a
three-phase machine, a soft starter with no listed unit of its size and every
drive take the per-kW values above, which are assumed. For a single-phase
machine, an option with no listed price is never picked. The cost goes into the
bill of quantities and the capital cost, in the year before the machine runs. A
machine that nothing starts is left out of the costs. A fix that passes with
less than 2 points of dip to spare is marked. Every flagged machine is also a
line of the field plan.

With the switch off, the older rule applies: direct on line, then soft starter,
then drive. The first that passes is reported with a price at the per-kW
values, and that price is not added to the capital cost.

## Low, central and high

A run computes one scenario. It is central unless the run asks for low or
high alone. The scenario changes three things here:

| What | Low | Central | High |
|---|---:|---:|---:|
| users per 100 households | 5 | 8 | 15 |
| weights per 1,000 households | low column | central column | high column |
| brick press load factor | 0.5 | 0.7 | 0.9 |

The screen, the ratings, the energies and the business cases read the central
catalogue values in every scenario. Machines stay at one unit each. The share
of new houses with block walls differs by scenario (0.05, 0.10, 0.25) only with
`productive_sources_bp3` off. With it on, the province value is used in all
three.

"What exists today only" (found businesses alone) and "None" are values of the
run option `productive_v2`. Each is a separate run that the user launches. A
default run does not compute them as a band.

`candidates_realised` (off by default) is another way to count. It turns the
count per 100 households off and keeps only the best 0, 1 or 2 machines (low,
central, high), ranked by score. A kept machine runs at 0.3 (central) or 0.6
(high) of its variable energy in years 1 to 3 and in full from year 4. These
are assumed scenario constants, not measured rates.

## The business case

For the hammer mill, the cassava grater, the rice huller and the thresher or
sheller:

$$Q = \min(Q_{cap},\ Q_{sup}), \qquad Q_{cap} = \frac{c \cdot h \cdot d}{1000}, \qquad Q_{sup} = T \cdot s$$

in tonnes a year, with $c$ the throughput in kg an hour, $h$ the hours a day,
$d$ the days a year, $T$ the crop within 10 km in tonnes a year and $s$ the
share processed locally. Where the crop is unknown, the capacity alone sets
$Q$.

For the hammer mill alone a third bound is added, the local demand: the
households of the place, at most 250 for one mill, times 0.36 t of staple a
household a year, times the share that is milled, 0.5 (central catalogue
values). The grater, the huller and the sheller have no demand bound, because
no sourced figure was found for them.

$$E = Q \cdot e, \qquad \text{payback in months} = \frac{12 \cdot K}{1000\,Q\,f - E \cdot t - L - M}$$

with $E$ the energy in kWh a year, $e$ the electricity for each tonne in kWh,
$K$ the capital cost in USD, $f$ the fee in USD per kg, $t$ the tariff in USD
per kWh, $L$ the labour (5% of revenue by default) and $M$ the upkeep (2% of
the capital cost a year by default). No payback is given when the margin is not
positive. The fee is never tuned to make a case pass.

Services such as welding or a salon show their bill and the generator spend it
would replace, and no profit.

The case is priced at the tariff the run charges businesses. That is the tariff
of the planner's view after the tariff loop, times the productive tariff ratio,
or the offer tariff times that ratio before the loop has run. The page sets
four other tariffs beside it: the investor's view, AMDA's commercial average
(USD 0.38 per kWh), a day tariff at a quarter of the central one, and diesel
parity for a mill.

## Results

The Productive use page shows what exists today (the mapped businesses), what
kind of place this is, what it could support (the candidates and the activity
map), the business cases, uptake and load (users and energy by year, with home
businesses shown apart), and the range of outcomes.

The range of outcomes is the P10, P50 and P90 of the draws of the run's own
scenario. Low, central and high are not shown side by side.

The motor-start results are on the Network page, under Checks.

The share of energy sold to businesses depends on the tariff at which it is
read. Business energy is the same at every tariff by default, and household
energy falls as the tariff rises. A run holds a first pass at the offer tariff
and a final point after the tariff loop. The sizes, costs and tariff a run
reports are those of the final point. The business share differs between the
two points, so a quoted share must say which one it is.

## Limits

- The count per 100 households, the half run from homes and the weights
  between activities are proxies or assumptions, tagged so.
- One unit for each machine is a placeholder. Ratings are catalogue values and
  are not sized to the site.
- The 0.75 band, the cell size, the surface rules, the brick press thresholds
  and every motor-start threshold are hard-coded values or placeholders.
- The types of mapped businesses with no tag are drawn, not observed.
- All roadside machines of a site share one building.
- Businesses do not respond to the tariff and pay the household tariff by
  default.
- The seasonal calendar and the wall-share table cover Mozambique's provinces.
  Elsewhere the harvest loads are flat through the year and no press is placed
  by demand.
- Only the hammer mill has a bound on local demand. The grater, the huller and
  the sheller can be sized on more crop than the place would bring.
- With `candidates_realised` off (the default), every machine that passes runs
  from year 1 at its full energy. No adoption rate and no ramp apply to the
  machines.
- The low and high scenarios do not change the screen, the ratings or the
  number of machines.
- Crop tonnages are 10 km cells shared by area.
- The scores rank activities for one place and don't predict that a business
  will open.

## Code

Paths are from the repository root.

- `packages/core/src/gisele/core/block4/population.py`: `counts`, `split`,
  `allocate`, `households_by_year`, `SHOP_LIKE`.
- `packages/api/src/gisele/api/productive_population.py`: `prepare`,
  `_presses`.
- `packages/core/src/gisele/core/block4/productive.py`: `layer_one`,
  `calibrate`, `logistic_ramp`, `price_multiplier`.
- `packages/core/src/gisele/core/block4/v2/scoring.py`: `ramp`, `decay`,
  `evaluate`, `combine`, `score_activity`, `rank_stability`.
- `packages/core/src/gisele/core/block4/v2/engine.py`: `run_v2`.
- `packages/core/src/gisele/core/block4/v2/placement.py`: `roadside`,
  `market_cluster`, `landing_site`, `field_edge`, `centre_of_gravity`.
- `packages/core/src/gisele/core/block4/v2/surface.py`: `grid`, `location`,
  `surfaces`.
- `packages/core/src/gisele/core/block4/v2/business.py`: `processing`,
  `service`, `seasonality`, `build`.
- `packages/core/src/gisele/core/block4/bricks.py`: `demand`, `capped`.
- `packages/core/src/gisele/core/block4/business_sources.py`: `wall_share`,
  `catalogue`.
- `packages/core/src/gisele/core/block4/lever3.py`: `kept`.
- `packages/api/src/gisele/api/productive_wiring.py`: `v2_candidates`,
  `kept_machines`, `apply_v2`, `STRONG_SCORE`, `UNITS_PER_CANDIDATE`.
- `packages/api/src/gisele/api/productive_v2.py`: `compute`, `tariff_lines`.
- `packages/core/src/gisele/core/block7/design_load.py`: `design_hours`.
- `packages/core/src/gisele/core/block7/checks.py`: `motor_kw`,
  `motor_starting`, `with_surge`.
- `packages/core/src/gisele/core/block7/starters.py`: `motor_kw`, `options`,
  `with_fixes`.
- `packages/data/src/gisele/data/tables/`: `productive_activities_v2.csv`,
  `productive_catalogue_v2.csv`, `productive_criteria_v2.csv`,
  `productive_weights_v2.csv`, `productive_placement_v2.csv`,
  `productive_shapes_v2.csv`, `productive_calendar_v2.csv`,
  `productive_use_types_v0.csv`, `motor_equipment_v1.csv`.
- `library/productive_catalogue_v2.py`, `library/productive_criteria_v2.py`:
  the scripts that wrote the catalogue, the shapes (`ramp_shape`) and the
  criteria.

## References

- AMDA and Odyssey (2024). *Benchmarking Africa's Minigrids Report 2024*.
- FEWS NET, Mozambique seasonal calendar.
- IFPRI, MapSPAM 2020 v2r2. doi 10.7910/DVN/SWPENT
- Gilbert, M. et al. (2022), Gridded Livestock of the World v4. doi 10.7910/DVN/LHBICE
- PRODUSE, for the finding that electricity alone raises few firms' profits.
- NBS and OCGS (2024). *Tanzania Building Census 2022: Basic Statistics Report*, for the low count and the share of homes with a shop.
- *Sustainability* 18(12), 5841 (2026). doi 10.3390/su18125841, for the central count.
- ESMAP (2022). *Mini Grids for Half a Billion People*, Table 3.4, for machine powers.
- Engineering for Change, Hydraform M7E 380, for the brick press.
- Google, Open Buildings 2.5D Temporal v1, for the yearly building counts.
- The catalogue's own rows cite the source of each machine's power, price and throughput.
