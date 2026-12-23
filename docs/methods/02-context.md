# 2. Context

What surrounds the place before anything is designed. The step writes one sheet
of tagged rows and five flags about the grid, who is already served, people,
wealth, land cover, protected areas and the country's figures. Other mini-grids
and the history of the place (growth and night lights) show on the same page of
the app, but they are worked out outside the step. So are the travel times to
towns. "Outside the step" below says how.

## Distance to the grid

Three distances stand side by side and are never merged.

- To the grid connection point: the nearest line mapped in OpenStreetMap at or below 33 kV, or the nearest mapped substation. This is the headline.
- To the nearest line gridfinder predicts. It is an estimate from night lights and roads, and the page calls it one. It is never a connection point.
- To the nearest mapped line above 33 kV, when it is nearer than the connection point. It is reported apart because connecting there needs a new substation.

Every distance is measured in the site's UTM zone, from the polygon's edge and
from its centroid. A line's class comes from its voltage tag: high voltage from
50 kV, medium voltage from 1 kV, low voltage below. An untagged minor line or
cable is taken as medium voltage. An untagged power line is "unknown" and is not
a connection point.

The flag "grid location uncertain" is yes when

$$d_g < 0.5\,d_m \quad \text{or} \quad d_m - d_g > 10$$

where $d_m$ is the distance from the site's edge to the mapped connection point
and $d_g$ the distance to gridfinder's line, both in km. So the page says the
grid's position is uncertain when the predicted line is more than 10 km nearer
than the mapped one, or less than half as far.

For a study dated to a past year, the mapped lines are dated by the day their
OpenStreetMap way was created, and only those that existed by that year count.
The six nearest connection points are tried, nearest first. The date is when a
line was mapped, not when it was built.

Where the country has a layer of dated grid plans, the sheet also gives the
distance to the nearest line by status (planned, under construction, under
study) and by voltage class.

## Is the place already served

A building counts as served when it is lit in HREA and a mapped distribution
line passes within 100 m, both together:

$$\text{lit}_b = [\ell_b \ge 0.5], \qquad \text{served}_b = \text{lit}_b \ \text{and} \ [\operatorname{dist}(b, L_1) \le 100]$$

$\ell_b$ is the HREA lightscore at the building's centroid, from 0 to 1, for the
latest HREA year (2013 to 2020) at or before the study's year. $L_1$ is the set
of distribution lines mapped in OpenStreetMap: a line tagged at or below 33 kV,
or an untagged minor line or cable. The distance is from the building's
footprint, in metres.

The evidence comes in three tiers.

| Tier | Evidence within 100 m | Site flag | Can it leave a building out |
|---:|---|---|---|
| 1 | a distribution line mapped in OpenStreetMap | yes | yes, with the switch below off |
| 2 | a line gridfinder predicts | likely | never |
| 3 | a mini-grid recorded for a DRE Atlas settlement that overlaps the site | likely | never |

A mapped line above 33 kV, or a power line with no voltage tag, is shown as
context and is evidence of no tier. A country whose Atlas release has no
mini-grid distance gives no tier 3.

The site's flag "already electrified" reads the share $s$ of lit buildings among
the buildings that have a lightscore:

| Case | Flag |
|---|---|
| no building has a lightscore | undetermined |
| $s \le 0.5$ | no |
| $s > 0.5$ and a tier 1 line inside or within 100 m of the polygon | yes |
| $s > 0.5$ and tier 2 or tier 3 | likely |
| $s > 0.5$ and no tier | no |

The 0.5 on the share is one fixed value. No country has its own.

By default all this is only a warning. The switch "Treat the whole community as
unelectrified" is on, so no building is left out or treated apart, and the study
designs for everyone. With the switch off, a served building leaves the
customers together with every building of its homestead.

| Name | Value | Unit | Tag | Basis |
|---|---:|---|---|---|
| `block1.hrea_threshold` | 0.5 | lightscore | D | a design choice, not a sourced value: the midpoint of the lightscore's range |
| `block1.served_share_threshold` | 0.5 | share | D | assumed, no country value yet |
| `block1.drop_distance_m` | 100 | m | D | a design choice, not a sourced value: the network step's longest service drop |
| `block1.mv_max_kv` | 33 | kV | D | assumed, 66 kV is counted as sub-transmission |
| `block2.whole_community_unelectrified` | on | switch | D | assumed, the user can turn it off |
| `block1.uncertain_ratio` | 0.5 | share | D | assumed |
| `block1.uncertain_gap_km` | 10 | km | D | assumed |
| `block1.asof_candidates` | 6 | lines | D | assumed |
| `block1.arrival_substation_km` | 10 | km | D | placeholder |
| `block1.protected_buffer_m` | 1,000 | m | D | assumed |
| `block1.grid_layer_radius_m` | 20,000 | m | D | assumed, for the map only |

## Grid arrival

The sheet has no grid-arrival class yet. The two class rows (within 5 and within
10 years) and the flag "grid arriving" hold "not yet computed". Where the
country has a layer of grid plans, the step stores the evidence a class would
read, and derives nothing from it:

- the end year of the nearest planned and the nearest under-construction line of each voltage class, where the source gives one,
- the distance to the nearest substation, planned or existing,
- whether the nearest planned or under-construction high-voltage line "counts". It counts only when a substation lies within 10 km of the site, and is "context only" otherwise. The 10 km is a placeholder.

## People and wealth

The population is counted from the households of [step 3](03-community.md), not
read from a gridded map. The households are those the household rule of step 3
counts on the prepared buildings (homesteads by default), before the run's edits
of buildings and the official lists. Each household draws a size from the DHS
distribution of households by size in the site's province (the 2022-23 survey
in Mozambique, with the survey's figures by residence, then for the country,
where it has no row for the province). The draw is repeated 200 times with a
fixed seed:

$$N^{(j)} = \sum_{h=1}^{H} n_h^{(j)}$$

$H$ is the number of households and $n_h^{(j)}$ the persons drawn for household
$h$ in draw $j$, one of the 200. The row gives the median of $N^{(j)}$ with its
10th and 90th percentiles, in people. The range covers the household sizes only,
not the household count.

WorldPop and GHS-POP stand beside it for comparison. Each is the sum of the
pixels whose centre lies inside the polygon. One row gives the gridded count
over that median. Nothing is merged.

Wealth comes from the Relative Wealth Index, which ranks 2.4 km cells within a
country. Inside a cell, homes are ranked by their roof area. The two ranks are
joined with a Gaussian copula:

$$z = \rho\,\Phi^{-1}(p_{cell}) + \sqrt{1-\rho^2}\,\Phi^{-1}(q_{home})$$

with $\rho^2 = 0.5$, the share of wealth differences that lies between cells (a
placeholder). The national percentile of $z$ read on the World Bank's
consumption distribution gives the household's consumption.

Two switches, both on by default, adjust the ranks. With
`block1.fill_wealth_from_site`, the households that the census fill of step 3
adds to a homestead take the site's own spread of wealth, not their homestead's
rank. With `block1.wealth_rank_run_tables`, a homestead's roof area is ranked
among the homesteads of its cell grouped by the same rule as the site's own.

## Protected areas and land cover

Protected areas are those of Overture and OpenStreetMap: land-use features of
subtype "protected", or of one of eight classes such as national park or nature
reserve. The step reads no other list.

- The flag "protected area" is yes when one lies within 1,000 m of the polygon. The areas within 1 km are listed, and an area that only touches the outline is told apart from one that overlaps it.
- The flag "inside a protected area" is yes when one overlaps the polygon by some area. Each such area is listed with its share of the site, $\operatorname{area}(P \cap A_i) / \operatorname{area}(P)$, measured in the UTM zone.

The overlap polygon is stored with the sheet. No later step reads it. The siting
step reads the protected layer itself.

Land-cover shares are counted over the ESA WorldCover pixels whose centre lies
inside the polygon.

## Cross-check with the DRE Atlas

For the Atlas settlements that intersect the site, the sheet prints the Atlas's
own figures beside step 3's building and household counts: the sums of
buildings, population, connections and demand, whether any has night light, and
the least distance to existing and to planned lines. This step applies no
tolerance and highlights nothing. The flags for a difference above 25% or 1 km
belong to the Atlas panel of [step 1](01-site.md).

## Outside the step

None of these is a row the step computes.

- **Other mini-grids.** When the Context page asks, the country's mini-grid list is read: the nearest existing and the nearest planned system from the site's edge and centroid, the number within 10 km (a placeholder distance that decides nothing), and whether a listed service area overlaps the site. The result is not stored with the run.
- **Travel time to towns.** Shown on the Productive use page. A lookup in a table prepared ahead for the whole country, made by the productive-use step: the least road travel time to a town of 10, 20, 50 and 100 thousand people over the site's H3 cell (resolution 7) and its six neighbours. Nothing is routed at run time.
- **Night lights and history.** The Context page's tabs on growth and night lights draw them from yearly maps, for display only. The long night-light series joins DMSP and VIIRS (Li et al.) with NASA Black Marble by matching their quantiles in the year both cover. A cell counts as lit at DN 7 or more, a placeholder. The served rule above does not read these maps. It reads HREA's lightscore.

## Results

One sheet per study: the rows (each with its value, unit, tag, sources and
note), the version and date of each layer read, the ids of the grid features
behind each distance, the buildings with served evidence, the protected overlap,
the parameters used, and five flags.

| Flag | States | Rule |
|---|---|---|
| already electrified | yes, likely, no, undetermined | the table under "Is the place already served" |
| grid arriving | not yet computed | no rule yet |
| grid location uncertain | yes, no, undetermined | the predicted line under half the mapped distance, or more than 10 km nearer |
| protected area | yes, no, undetermined | a protected area within 1,000 m |
| inside a protected area | yes, no, undetermined | a protected area overlaps the polygon |

## Limits

OpenStreetMap misses many rural lines, and gridfinder has never been checked on
the ground in most places. A visit has to confirm the nearest line. The wealth
index was trained on surveys, and its error at one village is often as large as
the differences the map shows. It is also for non-commercial use only.

The thresholds of the served rule (0.5 on the lightscore, 0.5 on the share,
100 m, 33 kV) are design choices, not sourced values. The app's Context page
calls 0.5 "the HREA authors' cut-off". The code calls it a design choice, the
midpoint of the lightscore's range, and knows no page that states it.

The flag can't say "yes" on light alone. It needs a mapped line within 100 m, so
a lit village on an unmapped line reads "likely" or "no". HREA stops at 2020, so
a later study reads 2020. Buildings with no lightscore are left out of the share.
Under the default switch the served evidence changes no number of the study.

A note in the sheet says a WDPA upload replaces the Overture and OpenStreetMap
boundaries. The code reads no such upload.

These rows are in the sheet but not computed. Each holds "not yet computed",
except the plan designation, which holds the fixed text "no plan data" tagged
default.

| Row | What it is meant to hold |
|---|---|
| `grid.minigrid.existing_km` | distance to the nearest existing mini-grid |
| `grid.minigrid.planned_km` | distance to the nearest planned mini-grid site |
| `plan.designation` | the national electrification plan's designation |
| `served.viirs` | night-light radiance of the last three composites |
| `grid_arrival.class_5y`, `grid_arrival.class_10y` | grid-arrival class within 5 and 10 years |
| `people.age_structure` | age structure |
| `place.slope` | mean and maximum slope |
| `place.climate_zone` | climate zone |
| `place.mobile_coverage` | mobile coverage by generation |
| `place.mobile_adoption` | phone, mobile money and internet use |
| `place.shs_presence` | existing solar home systems |
| `place.economic_mass` | economic mass within 10, 25 and 50 km |
| `logistics.route` | route from the port of entry, by mode and surface |
| `protected.kba` | key biodiversity areas |

## Code

- `packages/core/src/gisele/core/block1/context.py`: `compute_context`, `mapped_mask`, `mapped_candidates`, `_as_of`, `_hv_corridor`, `_uncertain`, `dre_crosscheck`, `protected_inside`, `inside_flag`, `PARAMS`
- `packages/core/src/gisele/core/block1/served.py`: `served_evidence`, `line_sets`, `mv_or_lv`, `dre_evidence`, `PARAMS`
- `packages/core/src/gisele/core/block1/arrival.py`: `rows`
- `packages/core/src/gisele/core/block1/people.py`: `people_rows`, `wealth_rows`
- `packages/core/src/gisele/core/block1/snapshot.py`: `rows`
- `packages/core/src/gisele/core/block2/served_rule.py`: `switch`, `excluded`
- `packages/core/src/gisele/core/grid_planned.py`: `distances`
- `packages/core/src/gisele/core/wealth.py`: `scores`, `population_range`
- `packages/core/src/gisele/core/household_size.py`, `ranks.py`, `compare.py`
- `packages/data/src/gisele/data/mirror/grid.py`: `voltage_class`
- Outside the step: `packages/core/src/gisele/core/minigrids.py` (`near`), `packages/api/src/gisele/api/productive_v2.py` (travel time), `packages/core/src/gisele/core/history.py` (night lights)

## References

- Arderne, C. et al. (2020). Predictive mapping of the global power system using open data. *Scientific Data* 7, 19.
- Chi, G. et al. (2022). Microestimates of wealth for all low- and middle-income countries. *PNAS* 119(3), e2113658119.
- Li, X. et al. (2020). A harmonized global nighttime light dataset 1992-2018. *Scientific Data* 7, 168.
- Min, B. et al., High Resolution Electricity Access (HREA), University of Michigan.
- World Bank, Poverty and Inequality Platform.
