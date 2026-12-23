# 8. Network

The poles, lines and transformers that reach every customer, checked with an AC
power flow.

The low-voltage engine (feeders, routing and conductor sizing) is Aleksandar
Dimovski's, published with Corrado Caminiti and others. The medium-voltage part,
the unbalance and motor checks and the conductor datasheets were added here.

The network is designed once in a run, in six parts:

| Part | What it does |
|---|---|
| `block7_route` | builds the routed tree, before the loads are known |
| `block7_connect` | applies the connection cost cap on that tree |
| `block7_search` | puts the loads on the tree and designs every candidate |
| `block7_chosen` | works out the kept design in full (bill, checks, losses, map) |
| `block7` | records the choice on lifetime cost, and the motor starts |
| `block7_plots` | after the verdict, weighs the other plots of step 6 where they can matter |

These switches are all on by default, tag D:

| Switch | What it does when on |
|---|---|
| `block7.coincident_design_load` | businesses and machines enter at their load in the design hour, not at 70% of rated power |
| `block7.conductor_datasheets` | the cable takes the maker's reactance by size and its resistance at conductor temperature, and each service drop is checked |
| `block7.economic_conductors` | a larger cable is used where the loss saving pays for it |
| `block7.losses_at_flow_peak` | the three loss flows stand at the design peak |
| `block7.upgrades_to_the_end` | the conductor search does not give up after 400 upgrades |
| `block7.unbalance_check` | the three-phase unbalance report is made |
| `block7.store_node_voltages` | each stored power flow is written out node by node. Storage only, no number moves |
| `block7.motor_start_fixes` | a flagged motor start takes the cheapest fix that passes, and the costs carry it |
| `block7.transformer_flow` | transformers enter the power flow of a medium-voltage design |
| `block7.single_phase_transformers` | small groups may take a single-phase transformer |

`block7.reuse_existing_lv` is off by default.

## Route

The route needs the buildings, the roads, the water, the mapped low-voltage
lines and the power house. It does not need the loads.

**Graph.** Roads and paths are cut into nodes every 10 m. Mapped low-voltage
lines are added the same way.

**Connection nodes.** A greedy cover picks the fewest nodes that reach every
building. The first pass takes road nodes within 40 m of buildings. The second
pass covers the buildings still left, within 100 m, by a road node or by a pole
at a building's own position. A pole chosen that way is an off-road pole. There
is no separate spur edge. The off-road pole joins the graph through the
off-road links below. A building that was not chosen as a pole is not a node.
It hangs from its connection node by a service drop.

**Off-road links.** A Delaunay triangulation over all graph nodes (road nodes,
off-road poles and the power house) proposes the off-road links. A link is
dropped when both its ends are on the same piece of road, when it is longer
than 1,000 m, or when it crosses water. Edges and nodes inside an area the user
excluded are removed too. So a village split by water is reported as split.

**Weights.** An edge's weight is its length in metres times a constant that
depends only on its kind:

| Edge | Weight per metre | Name | Tag |
|---|---|---|---|
| along a road or path | 0.05 | `block7.road_weight` | D |
| along a mapped low-voltage line | 0.01 | `RouteParams.existing_weight` (hard-coded) | D, assumed |
| off the road | 0.5 | `block7.offroad_weight` | D |
| off the road, between two off-road poles | 1.0 | `block7.pole_to_pole_weight` | D |

The power house counts as an off-road pole. The first, third and fourth values
come from the low-voltage engine this step is built on. Nothing else changes a
weight.

**Tree.** One Steiner tree joins every connection node to the power house, for
the whole site at once. It is the Mehlhorn approximation in `networkx` on the
weights above, so it is close to the cheapest tree and not proven to be the
cheapest. Feeders are cut from this tree afterwards. No tree is built per
feeder. A building whose connection node cannot be reached from the power
house is listed as unreachable, with the reason.

**Service drops.** A building is joined to the nearest connection node within
100 m. Its drop is the straight distance, and at least 10 m.

**Poles.** Poles are counted, not placed. One stands at every end, junction,
connection node and bend above 20 degrees. Along each stretch of length $L$ in
metres between two of those, the count adds

$$n = \max\left(\left\lceil L/45 \right\rceil - 1,\ 0\right)$$

poles, for a span of 45 m. The span is the same on any terrain.

| Name | Value | Unit | Tag | Note |
|---|---|---|---|---|
| `block7.node_spacing_m` | 10 | m | D | |
| `block7.drop_target_m` | 40 | m | D | a default until a country value exists |
| `block7.max_drop_m` | 100 | m | D | a default, no public source yet |
| `block7.min_drop_m` | 10 | m | D | assumed |
| `block7.max_offroad_m` | 1,000 | m | D | assumed |
| `block7.pole_span_m` | 45 | m | D | |
| `block7.angle_deg` | 20 | degrees | D | assumed |
| `block7.switch_every_m` | 1,000 | m | D | placeholder rule |

## Feeders and medium voltage

The tree is cut into feeders by load momentum, which is a node's load times its
distance to the power house along the tree. For $k$ feeders the tree is cut
$k-1$ times. Each cut removes the edge $e$ that minimises

$$\Big|\,\big|M_{below}(e) - M_{rest}(e)\big| - M\,\frac{k'-2}{k'}\Big|$$

with $M_{below}$ and $M_{rest}$ the momentum on each side of the edge in kW m,
$M$ their sum and $k'$ the number of feeders still to make. The lighter side
becomes a feeder and the cutting goes on in the other.

Every count from 1 to 8 feeders is designed in full (`block7.k_min`,
`block7.k_max`). The search does not stop early. The count kept is the one
with the lowest lifetime cost among those that pass:

$$C = C_{cap} + v \sum_{t=1}^{T} \frac{1}{(1+r)^t}\left(L_0\,H_t + L_{pk} \sum_h f_{t,h}^2\right)$$

with $C_{cap}$ the capital cost in USD, $v$ the value of lost energy in USD per
kWh (the generation cost of the quick sizing in step 7), $r$ the run's discount
rate, $T$ the project's years, $L_0$ the no-load losses in kW, $H_t$ the hours
of year $t$, $L_{pk}$ the load losses in kW at the design year's highest hourly
load, and $f_{t,h}$ the served load in hour $h$ of year $t$ over that highest
load. A tie goes to fewer feeders. Where the run has no value for the lost
energy, the choice is on capital cost alone.

One sectionalising switch is counted per 1,000 m of each feeder, rounded down.

**Medium voltage.** Unless `block7.mv_option` is `lv_only`, every overhead run
also designs medium-voltage candidates. The default is `automatic`, and `mv`
forces medium voltage. A 33 kV line from the power house feeds pole
transformers, each with its own low-voltage network. The line follows the
paths of the same Steiner tree. It has no routing weights of its own.
Transformer sites are placed by a k-medoids search along the tree, weighted by
load. Counts are tried eight at a time, from the fewest that can pass, and at
most 96 transformers. Each transformer is the smallest standard size that
carries its group at 80% loading. Single-phase transformers of 5, 10 and
16 kVA are allowed for small groups with no three-phase meter.

The code keeps one kind, low voltage only or medium plus low voltage, on the
same lifetime cost, and stores the other as a comparison. A tie goes to low
voltage only.

The low-voltage reach of 1,000 m (`block7.lv_max_reach_m`, tag P) is a design
target and not a veto. A longer run that passes the voltage and loading checks
is kept and flagged.

A branch of the tree is left out when its cost per expected connection is above
USD 1,500 (`block7.connection_cost_cap_usd`), and its customers are listed. The
cap is on for a private or community operating model and off for a public one.

## Load

The tree reaches every potential customer. The design is sized for the
customers expected to connect in the design year (the P50 set). Its conductors
are then grown until the larger set at the design horizon (P90) also passes.
Conductors only go up in that step.

Each customer enters with its own load. A business or machine enters at its
value in the hour of the year's highest load, and at least 0.001 kW. A second
case, the hour of the highest productive load, must pass too. With
`block7.coincident_design_load` off, every business and machine stands at 70%
of its rated power instead (`block7.productive_load_factor`).

A feeder's design load is the sum of its nodes' loads times a peak multiplier:

$$P_{feeder} = c(N) \sum_i P_i$$

with $P_i$ the load at node $i$ in kW and $N$ the number of meters on the
feeder. $c(N)$ is one factor per feeder, applied to every node of that feeder.
It is never below 1. Factors per node are not built.

The default curve is `ramp_10min_mean_household` (`block7.peak_multiplier`). It
was made once, offline, with RAMP: groups of 1 to 500 households, 200 seeded
yearly runs at one-minute steps. It is the group's highest 10-minute mean over
$N$ times the per-household peak this step is given. The code reads the median
for each $N$, joins the medians with a monotone cubic in $\ln N$ and holds the
curve flat past 500. Its inputs are RAMP household archetypes of a single
country and zone, so it is a proxy elsewhere.

The demand step's own rule (1.6 at 20 meters or fewer, 1.0 at 200 or more,
log-linear between) is kept as the option `placeholder`. It is not the default.

Power factors are 0.9 for households and public buildings and 0.8 for
productive loads (placeholders).

## Sizing

Conductors come from two tables in the code, one for overhead bundled cable
and one for underground cable. The overhead table is:

| Cable | R at 20 °C (ohm/km) | Rating (A) | Datasheet reactance (ohm/km) | Datasheet rating (A) |
|---|---|---|---|---|
| ABC 4x16 | 1.910 | 75 | 0.100 | 44 |
| ABC 4x35 | 0.868 | 138 | 0.094 | 72 |
| ABC 4x50 | 0.641 | 168 | 0.093 | 88 |
| ABC 4x70 | 0.443 | 213 | 0.088 | 110 |
| ABC 4x95 | 0.320 | 258 | 0.087 | 135 |

The resistances are the IEC 60228 values for aluminium at 20 °C. The ratings
in the third column are typical values in free air at 30 °C, a placeholder
until a country has its own table. The 80% loading limit uses that rating. The
datasheet columns are a maker's values in still air at 40 °C with the
conductor at 80 °C, and the temperature rule below uses them.

The power flow is a full AC flow, solved with Newton-Raphson in pandapower. It
is balanced over the three phases. One flow covers all feeders of a design.

**Start.** Every line of a feeder starts on the conductor its head breaker
needs:

$$I_{head} = \frac{S_{head}}{\sqrt{3}\,V}, \qquad I_{brk} \ge 1.09\,I_{head}, \qquad I_{cond} \ge \frac{I_{brk}}{0.91}$$

with $S_{head}$ the apparent power of the feeder's most loaded head line in
kVA, $V$ the line voltage of 0.4 kV, $I_{brk}$ the smallest breaker at or above
1.09 times the head current (60, 100, 160, 200, 250, 400, 630 or 800 A) and
$I_{cond}$ the rating of the smallest conductor at or above the breaker over
0.91. The two margins are hard-coded and come from the low-voltage engine.

**Upgrade loop.** After each power flow, one line goes up one size:

1. If a line is loaded above 80% of its rating, the most loaded line goes up.
2. Otherwise, if the lowest voltage is under the limit, one line on the path from the power house to that node goes up. The candidates are the head line and every line thinner than the one before it. The one with the least spare capacity is taken.
3. Otherwise the design passes.

All lines go up together only when the power flow does not converge. A feeder
count fails when the largest conductor still breaks a limit.

The voltage limit is

$$V_{min} = \max(0.94,\ 1 - \tau)$$

in per unit, with $\tau$ the supply voltage tolerance
(`block7.lv_voltage_tolerance`, 0.10 unless the country table gives one). So
the default limit is 0.94, a drop of 6% (`block7.v_min_pu`). A limit of 0.95
exists only as the named sensitivity `lv_drop_5pct`.

**Economic pass.** After a low-voltage design passes, a line goes up one size
wherever the present value of the losses it saves is worth more than the extra
cable. A line never becomes larger than the one upstream of it. The feeder
count is then chosen again on lifetime cost.

The resistance follows the temperature of the conductor:

$$R(T) = R_{20}\,[1 + 0.00403\,(T-20)], \qquad T = 40 + 40\,(I/I_r)^2$$

with $R_{20}$ the resistance at 20 °C in ohm/km, $T$ the conductor temperature
in °C, $I$ the current and $I_r$ the datasheet rating in A.

**Losses.** Three more flows run on the finished design, at 100%, 50% and 20%
of the design peak. The loss at any other load is read from a quadratic:

$$L(f) = \max\left(a_2 f^2 + a_1 f + a_0,\ 0\right)$$

with $L$ the load loss in kW and $f$ the hour's load over the design peak. The
coefficients are the least-squares fit through four points: no loss at no load
and the three flows. Step 7 reads the three losses and the no-load losses, and
serves the loss of each hour on top of the customers' load. The demand step's
own 10% loss share (`block3.technical_losses`) is not replaced. It only feeds
that step's reported peak with margin and losses, which no later step reads.

| Name | Value | Unit | Tag | Note |
|---|---|---|---|---|
| `block7.v_min_pu` | 0.94 | per unit | D | ESMAP (2000), 6% drop rule |
| `block7.lv_voltage_tolerance` | 0.10 | share | D | placeholder, the country table's value where it has one |
| `block7.thermal_limit` | 0.8 | share | D | |
| breaker margin (hard-coded) | 1.09 | ratio | D | from the low-voltage engine |
| conductor margin (hard-coded) | 0.91 | ratio | D | from the low-voltage engine |
| `block7.power_factor`, `block7.power_factor_public` | 0.9 | | D | placeholder |
| `block7.power_factor_productive` | 0.8 | | D | placeholder |
| `block7.mv_kv` | 33 | kV | D | placeholder, the country table's value where it has one |
| `block7.mv_v_min_pu` | 0.95 | per unit | D | placeholder |
| `block7.transformer_loading_limit` | 0.8 | share | D | placeholder |
| `block7.sc_grid_mva` | 5.36 | MVA | D | from the low-voltage engine, reference only |

## Checks

- Motor starts, at six times rated current and a voltage dip of 10% at most, with the cheapest fix priced when one fails.
- Unbalance. Single-phase meters are put on phases A, B and C in turn along each feeder (the planned allocation), and 20 seeded random allocations are drawn (the careless case). A three-phase power flow reports the lowest phase voltage and the voltage unbalance factor per feeder, with a flag above 2%. This is a report. It changes no conductor and no cost. The bill carries the planned allocation as a construction requirement at no cost.
- Short circuit. The lowest ratio of three-phase fault current to the feeder breaker's rating is computed against a fixed grid source of 5.36 MVA. It is stored for reference and upgrades nothing.
- Connection size. A single-phase connection above 15 kVA or a three-phase one above 100 kVA stops the design, with a message naming the building (both limits are placeholders).

## Results

The step stores the bill of quantities, the feeder table, the checks, the
losses and map layers as GeoJSON: the backbone lines by feeder and conductor,
the service drops, the power house and the unreachable buildings. A
medium-voltage design adds the medium-voltage line and the transformers. There
is no layer of poles or switches, since they are counted and not placed.

## Limits

- The route follows mapped roads. Plot borders, trees and wayleaves need a walk.
- The routing weights depend only on the kind of edge. There are no multipliers for terrain or land cover, and nothing checks whether a line passes through a building.
- Reusing an existing line at no cost is off by default, since nobody has seen its condition. A mapped line is still a cheap corridor for the route, and its cable, poles and trench are bought as new.
- Inside the tariff loop of step 11 the network is not designed again. The stored design is cut back to the customers who still connect at each pass. The drops and meters of the others are removed, then every line with nobody below it, and the quantities are counted again. It is never routed or sized again. Conductors, the medium-voltage line and transformers stay as designed. No power flow is run on the cut-back network, during the loop or after it.
- The cable tables are hard-coded. Only the supply voltage tolerance and the medium-voltage standard are read from the country table.
- Protection of an islanded mini-grid is not checked. The record says the islanded protection check is pending, and for a grid-connected site that it is not computed. Nothing compares the fault current with what the inverters can feed. Earthing is counted in the bill, one set per five poles, and is not designed.
- Phases are planned for the unbalance report only. No phase is stored for a building.
- The list of candidate ties to another network is always empty. It is not built.
- The peak multiplier is one factor per feeder, from household archetypes of a single country and zone.
- The economic pass is not built for medium-voltage designs.

## Code

- `packages/core/src/gisele/core/block7/graph.py`: `route`
- `packages/core/src/gisele/core/block7/engine.py`: `partition`, `feeders`, `design`, `grow`, `economic_pass`
- `packages/core/src/gisele/core/block7/network.py`: `search_designs`, `choose`, `lifetime_of`, `design_result`, `lv_bill`, `load_losses_kw`, `pruned_output`
- `packages/core/src/gisele/core/block7/mv.py`: `design_mv`, `mv_route`, `transformer_flow`
- `packages/core/src/gisele/core/block7/catalogue.py`: the cable, breaker and transformer tables
- `packages/core/src/gisele/core/block7/design_load.py`: `design_hours`
- `packages/core/src/gisele/core/block7/bom.py`: `pole_classes`, `prune`
- `packages/core/src/gisele/core/block7/unbalance.py`: `allocate`, `flow`
- `packages/core/src/gisele/core/block7/drops.py`, `guard.py`, `checks.py`, `starters.py`, `connect.py`: service drops, connection size, motor starts and the connection cost cap
- `packages/data/src/gisele/data/peak_multiplier.py`: `coincidence_for`
- `packages/api/src/gisele/api/network_run.py`: `block7_route`, `block7_connect`, `block7_search`, `block7_chosen`, `block7`, `block7_plots`, `customers`, `mv_standard`
- `packages/api/src/gisele/api/affordability.py` for the pruning inside the tariff loop

## References

- Dimovski, A., Caminiti, C. M., Ragaini, E., Barbieri, J., Fratelli, D. and Merlo, M. (2025). Novel Spatially-Aware LV Electrical Design Tool to support electrification initiatives in urban contexts. *ICCEP 2025*, 654-661. doi 10.1109/ICCEP65222.2025.11143768
- Thurner, L. et al. (2018). pandapower, an open-source Python tool for convenient modeling, analysis, and optimization of electric power systems. *IEEE Transactions on Power Systems* 33(6), 6510-6521. doi 10.1109/TPWRS.2018.2829021
- Nexans Olex, aerial bundled cable datasheet, for reactance and rating.
- ESMAP (2000). Technical Paper 007, chapter VII, for the 6% voltage drop rule.
