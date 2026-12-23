# 12. Risks

A register of what could stop the project, and a first environmental and social
screen.

Both are built when the Risks page, the field plan or the report asks for them.
They are not a step of the run, so nothing on this page needs a new run. The
register reads the study's stored results and a few hazard layers at that moment.

## The register

It has 22 rows. Thirteen read a map or a dataset at the site:

- protected areas, wetland, flood, tree cover, slopes and heritage
- access by road, cyclones, drought, earthquakes and conflict
- the grid arriving, and other mini-grids nearby

Nine are about people and rules:

- land tenure, acceptance by the community, theft and management
- payment, a cap on tariffs, fuel supply, currency and regulation

Each row has a level, the evidence it was read from, the measured values, the
threshold that set the level, a check for the field visit, the steps it bears on
and the lender standards it touches. Every row is desk-based. It also carries the
tag of the number behind its level, proxy (P) or default (D), or no tag where
nothing was read.

### Levels

| Level | Meaning |
|---|---|
| `high`, `medium`, `low` | set by the row's thresholds |
| `none` | tree cover only: no metre of the network is under trees |
| `field` | no desk source. The row always goes to the field plan (land tenure, community acceptance) |
| `review` | a referral for a person to check, not a severity (existing mini-grid) |
| `not_assessed` | the data are missing or could not be read. It is never read as safe |

There is no score. The register has no probability, no impact scale and no
number that combines rows. A threshold row gets

$$\text{level} = \begin{cases}\text{high} & \text{if } h \\ \text{medium} & \text{if } m \text{ and not } h \\ \text{low} & \text{otherwise}\end{cases}$$

where $h$ and $m$ are the row's two conditions in the tables below.

The register lists its rows in the order high, field, review, medium, low, not
assessed, none. The report lists them high, medium, field, review, low, not
assessed. A row the user closes is not sent to the field plan, except a `field`
row, which always is.

### What is measured

The network lines of step 8 and the roads of step 3 around the site are sampled
every 10 m (hard-coded). With $n$ sample points along a network of length $L$
(m), and $d_i$ the 100-year flood depth (m) at point $i$:

$$\text{tree}_m = \frac{L}{n}\sum_{i=1}^{n}\mathbb{1}[\text{tree cover at } i], \qquad s_{flood} = \frac{1}{n}\sum_{i=1}^{n}\mathbb{1}[d_i > 0]$$

A point counts as tree cover when any cell of the 3 by 3 window around it is ESA
WorldCover class 10. Wetland and mangrove (classes 90 and 95) are read at the
point's own cell. The share of roads in the flood extent is counted the same way
on the road points.

The imported share of the capital cost, with $A_j$ the amount (USD) of cost line
$j$ of step 9, is

$$s_{imp} = \frac{\sum_{j\ \text{imported}} A_j}{\sum_j A_j}$$

### Rows that read a map or a dataset

| Row | What is read | High | Medium | Otherwise |
|---|---|---|---|---|
| `protected_area` | protected areas of the land-use layer (from OpenStreetMap) within about 5 km | the plot is inside the nearest one, the network crosses it, or it overlaps or touches the site outline | the nearest one is within `protected_near_km` of the site | low, also with none within 5 km |
| `wetland` | WorldCover wetland and mangrove cells | the plot is in such a cell, or any metre of the network is | the nearest such cell is within `wetland_near_m` of the plot | low. `not_assessed` if a tile could not be read |
| `flood` | JRC flood depth, 100-year return period | depth at the plot above `flood_depth_high_m` | any depth at the plot, or `flood_share_medium` or more of the network in the flood extent | low. `not_assessed` without the layer |
| `access` | share of the road length around the site that lies in the 100-year flood extent | never | `flood_share_medium` or more | low. `not_assessed` with no mapped road, an unread roads layer or no flood layer |
| `tree_cover` | share of the network length under tree cover | never | `tree_share_medium` or more | low with any metre under trees, none with zero. `not_assessed` if a tile could not be read |
| `cyclone` | past storms within `cyclone_radius_km` of the site's centre since `cyclone_since`, each at its peak 10-minute mean wind there, side tracks left out | `cyclone_high_storms` or more at `cyclone_hurricane_kt` or above | `cyclone_medium_storms` or more at that force, or `cyclone_medium_ts` or more between `cyclone_storm_kt` and `cyclone_hurricane_kt` | low. `not_assessed` without the layer or without a 10-minute wind |
| `drought` | nothing | never | never | always `not_assessed` |
| `seismic` | nothing | never | never | always `not_assessed` |
| `security` | UCDP conflict events around the site's centre over `conflict_window_months`, counted back from the latest event in the release | `conflict_high_events_25km` or more within 25 km | `conflict_medium_events_50km` or more within 50 km | low. `not_assessed` without the data |
| `slope_access` | slope of the plot, and distance from the plot to the nearest mapped road (step 6) | slope above `slope_high_pct`, or no mapped road within 5 km | slope above `slope_medium_pct`, or the road farther than `road_far_m` | low |
| `heritage` | places of worship, burial and heritage among the map's places and land use | never | any within `heritage_near_m` of the plot or the network | low |
| `grid_arrival` | distance from the site's edge to the nearest mapped medium-voltage line or substation (step 2) | never | nearer than `grid_near_km` | low. `not_assessed` without a distance |
| `existing_minigrid` | the country's list of mini-grids | never | never | `review` if a listed service area overlaps the site, or a listed point lies inside it. Otherwise `not_assessed`, never low |

The events within 10 km and the deaths within 50 km are shown as evidence and
set no level.

### Rows about people and rules

| Row | What is read | High | Medium | Otherwise |
|---|---|---|---|---|
| `theft` | whether the network is underground | underground | overhead | no other level (see Limits) |
| `mismanagement` | the leading operating model of step 11 | never | community, public or not set | low |
| `payment` | the payment rate of that model | under `payment_very_low` | under `payment_low` | low |
| `tariff_cap` | the flag `cap.breach` of step 11 | the tariff the result was priced at is above the regulated cap | never | low |
| `fuel` | diesel's share of the energy (step 7) | `diesel_share_high` or more | `diesel_share_medium` or more | low |
| `currency` | the imported share $s_{imp}$ of the capital cost lines (step 9) | `imported_share_high` or more | `imported_share_medium` or more | low |
| `regulatory` | the country table's entry on mini-grid regulation | never | no gazetted regulation, or no entry for the country | low |
| `land_tenure` | nothing | never | never | always `field` |
| `community_acceptance` | nothing | never | never | always `field` |

### Thresholds

The thresholds are declared in the register's own code and are all tagged
default (D). Each can be changed on the Risks page, or as `block10.<name>` in a
study's settings. They are not listed in [../parameters.md](../parameters.md).
"Placeholder" below is the code's own word for the value. "Assumed" means a
hard-coded choice with no source.

| Name | Value | Unit | Tag |
|---|---:|---|---|
| `protected_near_km` | 1 | km | D, assumed |
| `protected_far_km` | 5 | km | D, assumed. It changes the wording of the evidence only |
| `wetland_near_m` | 2,000 | m | D, placeholder |
| `flood_depth_high_m` | 0.5 | m | D, placeholder |
| `flood_share_medium` | 0.10 | share | D, placeholder. Used by the flood and the access rows |
| `tree_share_medium` | 0.10 | share | D, placeholder |
| `cyclone_radius_km` | 100 | km | D, assumed |
| `cyclone_since` | 1980 | year | D, placeholder |
| `cyclone_hurricane_kt` | 64 | kt | D. Hurricane force, force 12 on WMO's Beaufort scale, on a 10-minute mean wind |
| `cyclone_storm_kt` | 34 | kt | D. Gale force, force 8 on the same scale |
| `cyclone_high_storms` | 3 | storms | D, placeholder |
| `cyclone_medium_storms` | 1 | storms | D, placeholder |
| `cyclone_medium_ts` | 5 | storms | D, placeholder |
| `conflict_window_months` | 24 | months | D, assumed |
| `conflict_high_events_25km` | 5 | events | D, placeholder |
| `conflict_medium_events_50km` | 1 | events | D, placeholder |
| `slope_high_pct` | 10 | % | D, placeholder |
| `slope_medium_pct` | 5 | % | D, placeholder |
| `road_far_m` | 1,000 | m | D, placeholder |
| `heritage_near_m` | 50 | m | D, assumed |
| `grid_near_km` | 30 | km | D, placeholder with no legal basis |
| `minigrid_near_km` | 10 | km | D, placeholder. Context only, it sets no level |
| `payment_low` | 0.90 | share | D, placeholder |
| `payment_very_low` | 0.80 | share | D, placeholder |
| `diesel_share_medium` | 0.20 | share | D, placeholder |
| `diesel_share_high` | 0.50 | share | D, placeholder |
| `imported_share_medium` | 0.50 | share | D, placeholder |
| `imported_share_high` | 0.75 | share | D, placeholder |
| `clearing_usd_per_m` | 2.0 | USD/m | D, placeholder |
| `pole_uplift_share` | 0.25 | share | D, placeholder |
| `guard_usd_month` | 150 | USD/month | D, placeholder |
| `drainage_usd` | 3,000 | USD | D, placeholder |

The 10 m sampling step, the 25 km and 50 km radii of the conflict counts and the
5 km search for protected areas are hard-coded. The 5 km in the slope and access
row is `block5.access_search_m` of step 6.

### Proposed cost lines

The register proposes up to four cost lines.

| Line | When | Amount |
|---|---|---|
| clearing along the network | any metre of the network is under trees | $\text{tree}_m$ times `clearing_usd_per_m` |
| stronger poles and panel mounting | the cyclone row is medium or high | `pole_uplift_share` times the pole, pole hardware, stay and PV mounting lines of step 9 |
| a night guard | the security row is medium or high | 12 times `guard_usd_month` a year, an operating cost |
| raising and draining the plot | the flood row is medium or high, with a depth at the plot | `drainage_usd` |

It also proposes four inputs for the business model, the levels of the security,
fuel, currency and payment rows.

None of this is applied. The lines are not added to the costs of step 9, and
step 11 does not read the levels. The register changes no cost and no present
value.

## Which results the register reads

A study stores its supply, cost and business results twice for each view.

- The first set are the results of steps 7, 9 and 11 themselves. They come from
  the quick sizing at the offered tariff, which is the first pass of the tariff
  search. The later passes run in memory and leave only their points in the
  search's own result.
- The second set comes from MicroGridsPy. It sizes the plant at the tariff the
  search ends on, and the costs and the business model are worked out again on
  that plant.

The register reads the second set once it is stored for the view and stands.
Otherwise it reads the first. That is the case while MicroGridsPy is still
running, when it failed, when it is switched off for a batch of sites, and when
its plant does not pass the checks the quick sizing imposes and is kept for
comparison only. The app's pages, the field plan and the report make the same
choice, so a register inside a report is built on the sizing the rest of that
report shows. A study whose tariff search itself ran on MicroGridsPy has one set
only.

The choice matters for the rows that read these results: fuel (the diesel
share), currency and the pole uplift (the cost lines), payment and management
(the leading operating model) and the tariff cap. The two sets have different
plants and are priced at different tariffs. The same study can therefore show a
different level for one of these rows before and after MicroGridsPy finishes.

The tariff cap row shows it best. `cap.breach` compares the tariff the business
result was priced at with the regulated cap. In the first set that tariff is the
offered one. In the second it is the tariff the search ended on.

## The screen

The findings are placed against the IFC Performance Standards, the World Bank's
Environmental and Social Framework, the African Development Bank's safeguards and
the country's law on environmental assessment. The page suggests a category for
each, gives its reasons and names the texts each framework rests on.

It never suggests a framework's highest category. The page always says that the
screen is indicative, and that the category is the lender's or the authority's
to set after a site visit.

## Sensitivity is a separate tool

The register holds no sensitivity analysis. The tools that show which inputs
move the result belong to step 11, and they read nothing from the register.

**The tornado** is part of every business result. It is a fixed list of ten
inputs. Each is moved to a low and a high end with all the others at the central
case, and the rows are sorted afterwards by the size of the swing

$$\Delta_k = \left|\,NPV(x_k^{hi}) - NPV(x_k^{lo})\,\right|$$

in USD, with $x_k^{lo}$ and $x_k^{hi}$ the two ends of input $k$. The ranges are
hard-coded and assumed. They are not sourced.

| Input | Low end | High end |
|---|---|---|
| capital cost | times P10 over P50 of step 9's band (times 0.85 with no band) | times P90 over P50 (times 1.2 with no band) |
| operating cost | times 0.8 | times 1.2 |
| energy sold | times 0.8 | times 1.2 |
| connected households | times 0.8 | times 1.2 |
| payment rate (households and businesses alike) | minus 0.10 | plus 0.05, at most 1 |
| cost of capital (WACC), real | minus 3 points, never below 0 | plus 3 points |
| cost of debt, real | minus 2 points, never below 0 | plus 2 points |
| inflation above the dollar's | none | today's plus 3 points |
| corporate tax rate | minus 10 points, never below 0 | plus 10 points |
| tariff | times 0.8 | times 1.2 |

**The Monte Carlo** is part of every business result too, with `block9.draws` =
200 draws from the study's seed. It draws four things and nothing else.

| Drawn | How |
|---|---|
| connected households | one of step 4's own draws of the last year's households, over the median of those draws |
| capital cost | from step 9's band, linear between P10, P50 and P90 (uniform from times 0.85 to times 1.2 with no band) |
| payment rate (households and businesses alike) | up to 0.05 either way, kept between 0.5 and 1 |
| cost of capital (WACC) | up to 2 points either way, never below 0 |

The year the grid arrives is not drawn. It stays at `block9.arrival_year` = 10
with `block9.arrival_probability` = 0.2, both placeholders. The register's
proposed lines and levels are not drawn either. In the planner's view the draw
of the cost of capital moves nothing, because that view values at the social
rate.

**The user's own study** (`row11.sensitivity`) is off by default. The user picks
the inputs to move and, if wanted, named scenarios.

**The Morris screening** (`row11.morris`) is optional and off by default. It
belongs to that study, not to the register. It moves each chosen input once per
trajectory over a grid of levels and reports, for each input, the mean effect,
the mean absolute effect and the spread.

| Name | Value | Unit | Tag |
|---|---:|---|---|
| `row11.sensitivity` | off | switch | D |
| `row11.morris` | off | switch | D |
| `row11.morris_trajectories` | 10 | trajectories | D, placeholder |
| `row11.morris_levels` | 4 | levels | D, placeholder |
| `row11.morris_seed` | 0 | seed | D |
| `row11.morris_resamples` | 200 | resamples | D, placeholder |
| `row11.morris_max_points` | 2,000 | rescores | D, placeholder |

All four tools score the finances again on a fixed design. None of them sizes
the plant again or runs the demand again.

## Results

The Risks page and the report get the rows, the screen with its category under
each framework, the proposed cost lines and inputs, and four map layers
(protected areas, heritage sites, flood cells and points of the network under
trees). A register built while a source could not be read is not kept, so the
next request reads the source again. In the report, a study for which no network
could be designed shows the tariff cap row as not assessed, with the reason.

## Limits

It is a screen. It doesn't replace an environmental assessment, a consultation or
a title search.

- Every level comes from a fixed threshold, and nearly all thresholds are
  placeholders. There is no score.
- Drought and earthquakes are always `not_assessed`. No dataset is read for
  either yet. The earthquake row's question for the visit is one fixed sentence
  that names one region's geology, whatever the site.
- The flood, conflict and cyclone layers are prepared country by country. A
  country without a layer gets `not_assessed` for that row. The cyclone tracks
  cover the South Indian Ocean basin only.
- The existing mini-grid row can never read low. No overlap in the list is not
  proof that no mini-grid is there.
- The theft row always reads medium. Nothing in the code tells the register that
  a network is underground, and fencing is not read.
- The conflict row counts UCDP events only. The country table's security class
  is passed to the register and sets no level.
- The wetland row reads WorldCover's cells. No list of protected wetlands is
  read. The protected area row reads OpenStreetMap only.
- The access row reads how much of the mapped roads around the site is in the
  flood extent. It reads no road surface and traces no route to the site. The
  slope and access row reads a distance to a road, not the road's class.
- The grid row is a distance screen. Its 30 km is a placeholder with no legal
  basis. It doesn't use the arrival scenario of step 11, and step 2 computes no
  arrival class.
- The currency row reads the capital cost lines only. Debt in a foreign currency
  is not read.
- The tariff cap row's sentence on the page speaks of the cost-reflective
  tariff. The code tests the tariff the result was priced at (`cap.breach`).
  The cost-reflective tariff has its own flag, which the register doesn't read.
- Where the supply, cost or business result is missing, the payment, tariff cap,
  fuel and currency rows read low, not `not_assessed`.
- The proposed cost lines and inputs are not applied to the study.
- The tornado's ten inputs and their ranges are fixed in the code. It is not a
  search for the ten inputs that matter most.

## Code

- `packages/core/src/gisele/core/block10/register.py`: `PARAMS`, `spatial_rows`, `minigrid_row`, `non_technical_rows`, `screen`, `build_register`
- `packages/api/src/gisele/api/risks.py`: `measure`, `cyclone_counts`, `conflict_counts`, `register`
- `packages/api/src/gisele/api/engine.py`: `engine_of`, `reader` (which stored results are read)
- `packages/core/src/gisele/core/block9/model.py`: `_tornado`, `_monte_carlo`
- `packages/core/src/gisele/core/block9/sensitivity.py`, `packages/core/src/gisele/core/block9/morris.py`

## References

- African Development Bank, Integrated Safeguards System.
- International Finance Corporation (2012). *Performance Standards on Environmental and Social Sustainability*.
- World Bank (2017). *Environmental and Social Framework*.
- JRC Global Flood Hazard map, IBTrACS and the UCDP Georeferenced Event Dataset.
- ESA WorldCover 2021 and Overture Maps (places and land use, from OpenStreetMap).
