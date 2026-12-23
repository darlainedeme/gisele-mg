# 3. Community

Every building in the outline gets a class, and the homes get a household count.
The network, the demand and the costs all start from this map.

## Building classes

Footprints come from Overture's buildings theme. It is the only footprint source
the code reads, and no other can be selected.

There are six classes: residential, commercial, industrial, public, ancillary
and other. Ancillary covers kitchens, stores, sheds and the side buildings of an
institution. Other covers the few buildings tagged for transport or the military.

Tags from the map come first, then size, shape and position. The steps run in
this order, and a later step overwrites an earlier one.

1. **The building's own tag.** Overture's class or subtype, which come from OpenStreetMap, read through fixed word tables: a school or college is public, a clinic is public, a church or mosque is public, a shop, kiosk or office is commercial, a warehouse or factory is industrial, a house or hut is residential, a shed or garage is ancillary.
2. **A place inside the footprint.** A point of interest that lies inside the footprint sets the class from the words of its category (school, health, worship, government, market, mill, shop). It replaces a residential building tag. It does not replace any other building tag.
3. **Size, shape and position**, only for a building that steps 1 and 2 did not reach:
   - under 15 m², it is ancillary, such as a kitchen or a store,
   - of at least 40 m², within 30 m of a main road and at least 2.5 times as long as it is wide, it is commercial, read as a strip of shops,
   - of 120 m² or more and within 30 m of a main road, it is commercial,
   - everything else is a home. That includes a building of 120 m² or more away from a main road, and a roadside building under 120 m² that is not a strip.
4. **Official lists.** Schools and health units from the ministries' lists (INGD and MISAU in Mozambique) are placed whatever the tags or the footprint said. The match is described below.
5. **Institutional compounds.** A school, a clinic, a church or an office with buildings around it is one customer. Its latrines and teachers' houses join it instead of counting as homes. They become ancillary, even one tagged as a house, and hold no household.
6. **The user's edits** of a building's class, subtype or households.
7. **Lone small homes.** A building of 8 to 15 m² that the homestead rule counts as a home of its own is classed as a house, so it gets demand and a connection like any other home. It changes only a building that step 3 made ancillary for its size alone. The switch `block2.lone_small_homes_are_houses` is on by default.

So a tag takes priority over size, shape and position, but it does not always
win. A place replaces a residential tag, an official list overrides any tag, and
a tagged house inside a compound becomes ancillary.

The roadside test of step 3 is a hard rule, not a probability:

$$\text{roadside} = [d_{main} \le 30], \qquad \text{strip} = \text{roadside} \ \text{and} \ [e \ge 2.5] \ \text{and} \ [A \ge 40]$$

$d_{main}$ is the distance in metres from the building's centroid to the nearest
motorway, trunk, primary, secondary or tertiary road. $e$ is the long side over
the short side of the smallest rotated rectangle around the footprint. $A$ is
the footprint's area in m². A building with no main road within 5,000 m is
never roadside.

**The official-list match.** For each listed point within 100 m of the site, the
step picks a footprint not yet taken by another point:

1. the footprint that contains the point, the largest if several do,
2. else the nearest footprint, with its centroid within 100 m of the point, that steps 1 and 2 already call that kind of facility,
3. else the largest footprint within that distance that is not under 15 m², or the largest of all if every one is,
4. else none. The point stays on the map as a facility with no footprint and carries no load.

Other free buildings within 100 m that steps 1 and 2 call the same kind become
parts of the same facility, counted once.

**How compounds are formed.** Once for the whole country, ahead of any run. The
seeds are the schools, health units, religious and government buildings of
steps 1 and 2, the buildings an official list places, industrial buildings of at
least 200 m², and fuel stations and storage places (a point on a footprint or
within 30 m of one). Where a land-use polygon marks an education, medical or
religious campus, every building whose centroid lies inside it is one institution. Elsewhere a rural
or peri-urban seed starts with its own homestead and keeps taking the nearest
homestead or lone building within 20 m, wall to wall, while it stays under its
kind's caps. It takes only residential and ancillary buildings. In a run, the
seed building is the customer. It keeps its class when that is already public,
industrial or commercial, and takes its kind's class otherwise.

| Name | Value | Unit | Tag | Basis |
|---|---:|---|---|---|
| `block2.size_min_m2` | 15 | m² | D | the size classes of the DRE Atlas, by the code's own note |
| `block2.size_medium_m2` | 120 | m² | D | same |
| `block2.size_large_m2` | 200 | m² | D | same. From 200 m² a home is given the subtype "compound" |
| `block2.roadside_m` | 30 | m | D | assumed |
| `block2.strip_elongation` | 2.5 | ratio | D | assumed |
| strip minimum area | 40 | m² | D | assumed, written in the code, not a parameter |
| `block2.road_search_m` | 5,000 | m | D | assumed |
| `block2.official_match_m` | 100 | m | D | assumed |
| `block2.lone_small_homes_are_houses` | on | switch | D | the user can turn it off |
| `INDUSTRIAL_MIN_M2` | 200 | m² | D | placeholder |
| `GROW_M` | 20 | m | D | placeholder |
| `CAPS`, buildings and hull area of a compound | school 20 and 20,000, health 15 and 15,000, government 10 and 10,000, religious 6 and 5,000, fuel 4 and 3,000, warehouse and industrial 10 and 20,000 | buildings, m² | D | placeholders |
| `POINT_MATCH_M`, fuel and storage points | 30 | m | D | placeholder |

Steps 1 to 3 are applied once per country, ahead of any run, so a run can't
change their thresholds.

## Households

A rural home is often several buildings a few metres apart. Buildings are chained
into homesteads by the distance between their walls, and the households are
counted on homesteads calibrated to the census. They are not drawn from the
footprints. The homesteads are built once for the whole country, ahead of any
run. A run reads them by building id and takes the count as it is. No step
redraws it.

**Grouping.**

1. The institutional compounds are taken out first.
2. A structure under 8 m² is an outbuilding. An untagged building of 8 to 15 m² is an outbuilding when a larger building stands within the joining distance, and a home of its own otherwise. An outbuilding joins the nearest building that is not one, within 50 m, and never holds a household.
3. Rural and peri-urban residential buildings of the same district and settlement class are linked when their walls are within the joining distance $d$, and so is anything chained to them. A chain that gets too large for its main building is cut at its longest link.
4. Urban buildings don't chain. Each urban residential building is its own homestead.

Rural is GHSL class 13 or below, peri-urban is 21 and 22, urban is 23 and 30.

"Too large" has two limits, both read from the area of the homestead's main
(largest) building and its province: a cap on the number of buildings and a
limit on the width, the largest extent of the footprints over eight directions.
They are the 95th percentiles measured on the country's isolated groups of two
or more buildings, in eight bins of main-building area with edges at 15, 25, 35,
50, 75, 100 and 150 m². A province's own figures are used where a bin holds at
least 200 groups, else the country's, else those of the next bin up. The cap is
held at 8 for a main building of 50 m² or more, and then it may never fall as
the main building grows, which can lift it above 8. Under the country's figures
the cap runs from 6 to 10 buildings and the width limit from 44.6 to 112.1 m.
Over all provinces the cap runs from 3 to 13. This is the default,
`block2.homestead_caps_by_size`. With it off, the older tables are read: at
most 8 buildings and no width limit.

**Calibration to the census.** The joining distance is set for each district
and settlement class, on a grid from 5 to 50 m in steps of 0.5 m, as the
distance whose homestead count $N_{k,c}(d)$ comes closest to a target:

$$T_{k,c} = H_k \cdot \frac{P_{k,c} / z_{p,r(c)}}{\sum_{c'} P_{k,c'} / z_{p,r(c')}} \cdot g_{p,r(c)}, \qquad d^{*}_{k,c} = \arg\min_d \,\lvert N_{k,c}(d) - T_{k,c} \rvert$$

$H_k$ is the households of district $k$ in the 2017 census. $P_{k,c}$ is the
district's WorldPop people in settlement class $c$. $z_{p,r}$ is the census
persons per household of province $p$ for residence $r$ (rural and peri-urban
count as rural, urban as urban). $g_{p,r}$ is the statistics office's projected
population of 2025 over 2017 for that province and residence. The target year,
2025, is a constant of the code. It is not the study's year.

A small district leans on its province. With $n$ candidate buildings in the
class:

$$w = \frac{n}{n + 5000}, \qquad d_{k,c} = \text{the grid value nearest } w\,d^{*}_{k,c} + (1-w)\,d^{*}_{p,c}$$

$d^{*}_{p,c}$ is the same pick made on the province's totals. The district's
households are blended the same way, in logarithms: weight $w$ on its own figure
(the smaller of $T_{k,c}$ and its homesteads at $d^{*}_{k,c}$) and $1-w$ on the
province's (its homesteads at $d^{*}_{p,c}$ times the province's ratio of target
to homesteads, at most 1). The result is never above the district's homesteads
at $d_{k,c}$. The districts of one province, where people were displaced after
the census, take the province's result outright ($w = 0$) and are not filled.

**Households per homestead.** Each homestead starts with one household, at its
main building. Two corrections follow.

- Drops. Where a district and class hold more homesteads than households, the extra homesteads are dropped by one draw, with chance $\min(1, \lambda / A_m)$ for a homestead of roofed area $A_m$ (m²), $\lambda$ set so that the chances add up to the number to drop. Small homesteads go first. The draw is made once for the whole country with a fixed seed, not once per run. A dropped homestead stays on the map, in grey, with no household.
- Fill (`block2.households_fill_census`, on by default). A district whose homesteads hold fewer households than its target gets the difference. Dropped homesteads come back first, the largest first. What is left goes to homesteads as households beyond the first, in proportion to roofed area, and never past the count of the footprint rule below. No draw is made.

So a homestead holds one household, none when the calibration dropped it, or
more than one when the fill added some.

**In the run.** One meter is placed per homestead, on its residential building
nearest a road (the larger one on a tie), and the household moves there. Only
buildings inside the polygon count. A homestead whose main building lies outside
brings no household.

A run can set its own joining distances, above 0 and at most 50 m
(`block2.homestead_distance_rural_m` and `block2.homestead_distance_periurban_m`,
unset by default). The site's homesteads are then rebuilt at those distances,
with the limits by main building of the site's province
(`block2.homestead_override_rule2`, on by default).

**Other rules.** `block2.household_rule` has two other values, neither with
grouping or calibration:

- `buildings`, the footprint rule: one household per 120 m² of residential footprint, at least 1 and at most 4 a building, so a home under 180 m² is one household,

$$hh = \min\Big(4,\ \max\Big(1,\ \Big\lfloor \frac{A}{120} + 0.5 \Big\rfloor\Big)\Big)$$

- `buildings_min_area`: one household per residential building of at least 15 m², none in a smaller one.

The footprint rule also stands in where no homestead table reaches the site, and
it is the ceiling of the fill.

**Household size.** One mean for the site, $z = P / H$: the census persons in
private dwellings over the census households of the district. The lookup goes
down a ladder until a cell has households: the district with the site's
residence, the district for all residences, the province with the residence,
the country with the residence, the country. A user's own figure comes first.
The DHS 2022-23 mean is the named alternative (`block2.household_size_source`).
The persons of the site are the households times $z$. A distribution of sizes is
drawn only for the population row of [step 2](02-context.md).

| Name | Value | Unit | Tag | Basis |
|---|---:|---|---|---|
| `block2.household_rule` | homesteads | choice | D | the user can choose another |
| `block2.homestead_caps_by_size` | on | switch | D | assumed |
| `block2.households_fill_census` | on | switch | D | assumed |
| joining distance $d$ | 5 to 50, in steps of 0.5 | m | P | calibrated to the census by district and class |
| `LINK_MAX_M`, longest link tried | 50 | m | D | assumed |
| `ATTACH_MAX_M`, outbuilding to its building | 50 | m | D | assumed |
| `TINY_M2`, outbuilding cut | 8 | m² | D | placeholder |
| cap and width by main building | 95th percentiles, see above | buildings, m | P | measured once on the country's buildings, then written in the code |
| `CAP_BUILDINGS`, older tables | 8 | buildings | D | placeholder |
| `CENSUS_YEAR`, `TARGET_YEAR` | 2017, 2025 | year | D | constants of the code |
| `SHRINK_BUILDINGS` | 5,000 | buildings | D | placeholder |
| `DROP_SEED`, `DROP_EXPONENT` | one fixed seed, 1.0 | none | D | placeholders |
| `block2.household_area_m2` | 120 | m² | D | assumed |
| `block2.max_households` | 4 | households | D | assumed |
| `block2.household_min_area_m2` | 15 | m² | D | placeholder |
| `block2.household_size_source` | census | choice | D | the user can choose the survey |

## Sections

The outline is split into survey sections along roads and water lines. The field
plan uses them.

1. The target number of sections, for $n$ buildings, is $S = \max\big(1, \min(8, \operatorname{round}(n / 70))\big)$. For example, a site of 140 buildings gets 2. No site gets more than 8.
2. The polygon is cut by the roads and the water lines into faces.
3. Faces are merged into the neighbour that shares the longest boundary, slivers under 2,000 m² first, then the face with the fewest buildings, until there are at most $S$.
4. If there are still fewer than $S$, the fullest section is split by k-means on the building centroids.
5. Each building takes the section that holds its centroid, else the nearest one.

Merging stops when the count reaches the target. Nothing balances the sections
toward 70 buildings each, so they can be very uneven. Slope is not read.

| Name | Value | Unit | Tag | Basis |
|---|---:|---|---|---|
| `block2.buildings_per_section` | 70 | buildings | D | assumed |
| `block2.max_sections` | 8 | sections | D | assumed |
| `block2.min_face_area_m2` | 2,000 | m² | D | assumed |

## Limits

Footprints come from satellite images one to several years old. The homestead
rule matches the census by district, not village by village, so a single village
can be well off. A count on the ground replaces it.

Where a building has no tag, its class is a guess from size and position, with
one set of thresholds for every country. The confidence shown with a class is
one fixed number per rule (0.95 for a building tag or an official list, 0.9 for
a place or a compound, 0.45 to 0.75 for size, shape and position). Nothing
checks it against field data.

No image classifier runs. The app shows a disabled "Classify from imagery"
button and says the classifier needs a satellite key. The code has no classifier
in a run, so a key would change nothing today, and roof material is always "not
yet computed".

The official-list match can put a facility on an ordinary house. The app's page
gives only the first and the last choice of that match. The code has the choice
in between, a footprint already of that kind. The lists exist for one country,
and each is as old as its year: the health list describes 2017 and the school
list 2022.

Every number of the institutional compounds is a placeholder.

The calibration fixes a district's total, not each group. Which homesteads are
dropped is one random draw weighted to small roofs, so at the level of single
buildings it is arbitrary. The target is the 2017 census grown to 2025, not to
the study's year. The default tables are built for one country, Mozambique.
Where no homestead table reaches a site, the footprint rule stands in.

The app says each homestead is one household. Under the default tables a
homestead can hold none or more than one.

The note printed with the household count says "at most 8 to a homestead". That
phrase is fixed text from the older tables. The default tables use the cap by
main building, which can be above 8. The same note counts as "residential
buildings" the buildings whose role in a homestead is main building or member.
That number can differ from the count of buildings of class residential, for
instance where a small main building stays ancillary or an official list makes
a main building public.

The app's page says sections are merged "to six to ten", and the note with the
section count says "about 70 buildings each, at most eight". The code does what
"Sections" above says. The "Split or merge sections" button is disabled, so
sections can't be edited on the map yet.

A polygon can cut a homestead in two. Two population figures coexist: this
step's households times the census household size, and the draw of step 2 from
the survey's sizes.

## Code

- `packages/core/src/gisele/core/block2/attributes.py`: `building_attributes`, `PARAMS`, `CLASS_MAP`, `SUBTYPE_MAP`, `PLACE_RULES`
- `packages/core/src/gisele/core/block2/twin.py`: `build_twin`, `edited_buildings`, `household_size`
- `packages/core/src/gisele/core/block2/official.py`: `place`, `_footprint`
- `packages/core/src/gisele/core/block2/institutions.py`: `compounds`, `CAPS`
- `packages/core/src/gisele/core/block2/lone_small_homes.py`: `homes`
- `packages/core/src/gisele/core/block2/household_rule.py`: `PARAMS`, `chosen`
- `packages/core/src/gisele/core/block2/homesteads.py`: `settlement_class`, `tree`, `drop_probabilities`, `homesteads_of`, `homestead_meters`, `SiteHomes.summary`
- `packages/core/src/gisele/core/block2/homestead_limits.py`: `limits_for`, `tree_limited`, `LIMITS`
- `packages/core/src/gisele/core/block2/sections.py`: `target_sections`, `make_sections`
- `packages/core/src/gisele/core/household_size.py`: `from_census`, `resolve`
- `packages/data/src/gisele/data/homesteads.py`: `targets`, `calibrate`, `assign_all`, `fill`, `caps_of`, `site_columns`
- `packages/data/src/gisele/data/homestead_rules.py`, `packages/data/src/gisele/data/institutions.py`: the national tables
- `packages/data/src/gisele/data/precompute.py`: the per-building table

## References

- Instituto Nacional de Estatística, Moçambique, 2017 census and population projections 2017-2050.
- Overture Maps Foundation, buildings and transportation themes.
- INGD school network (2022) and MISAU master health facility list (SIS-MA), through HDX.
