# 6. Site and resource

Where the power house and its solar field can go, and how much sun, wind,
biomass and river the place has.

Each reading sits behind a switch. The defaults are:

| Switch | Default | Tag | What it does |
|---|---|---|---|
| `block5.wind_option` | on | D | reads the wind at the hub, and step 7 can size turbines on it |
| `block5.hydro_option` | on | D | reads the rivers, and step 7 can size a scheme the user confirms |
| `block5.biomass_option` | on | D | reads residues and dung, and step 7 can size a gasifier generator and a biogas generator on them |
| `block5.residue_seasonal` | on | D | residues arrive with each harvest and expire in storage |
| `block5.plot_fit_loop` | on | D | checks the plot against the solar field step 7 sizes |
| `block5.solar_uncertainty` | on | D | reports the P50 to P99 yields |
| `block5.road_exclusion` | off | D | rules out ground far from a mapped road |
| `block5.solar_fallback_nasa` | off | D | lets NASA POWER stand in when PVGIS gives no year |

## The plot

The first guess of the solar field comes from the households and public
buildings that are not served yet:

$$PV_0 = \max\left(10,\ \frac{365\,(0.34\,H + 4\,B)\cdot 1.3}{Y}\right)\ \text{kWp}$$

with $H$ households, $B$ public buildings and $Y$ the yearly yield in kWh/kWp.
The plot has to hold

$$A = 8 \cdot 1.5 \cdot (1.5\,PV_0) + 60\ \text{m}^2.$$

Here 8 is the panel area in m² per kWp, the first 1.5 is the row spacing, the
second 1.5 is room for growth and 60 m² is the power house.

The search works on the 10 m cells of the land cover grid, over the outline and
500 m around it. A cell is suitable when all of this holds:

- Its land cover is bare ground, grass, shrub or moss, or cropland or trees (allowed with a penalty).
- Its slope is under 10%.
- It is outside protected areas, water and wetland.
- It is more than 10 m from a road, 15 m from a stream and 50 m from a building.

A plot is a square of area $A$, rounded up to whole cells. A summed-area table
finds every position where all cells of the square are suitable. Each position
gets a score, and a lower score is better:

$$S = 1.0\,d_{load} + 0.5\,d_{anchor} + 0.05\,s + \bar{p}$$

with $d_{load}$ the distance from the plot's centre to the centre of the load
in km, $d_{anchor}$ the distance to the nearest pinned anchor load in km (0
when there is none), $s$ the slope at the plot's centre in % and $\bar{p}$ the
mean land cover penalty over the plot's cells (0.3 for cropland, 0.6 for trees,
0 otherwise). The best positions are taken in turn, skipping any that overlaps
one already taken, up to five plots.

By default the distance to a road is not in the score and rules out no ground.
A road only removes the cells within 10 m of it. Each plot's distance to the
nearest mapped road within 5 km is priced as an access track in step 9. With
`block5.road_exclusion` on, cells more than 300 m from a mapped road are ruled
out and the score adds 0.2 per 100 m to the road.

Once step 7 has sized the solar field, the plot is checked against it. The
field needs the larger of the planner's and the investor's solar sizes in kWp,
times 8 times 1.5, plus 60 m². If that is more than the chosen plot, or there
is no plot, the search runs once more with the real size, again within 500 m.
Where no square of that size fits, it takes the largest square that does and
says so. It widens to 1,000 m only when no cell within 500 m is suitable at
all. The solar field is never cut to fit the land.

| Name | Value | Unit | Tag | Note |
|---|---|---|---|---|
| `block5.kwh_per_household_day` | 0.34 | kWh/day | D | first guess only |
| `block5.public_kwh_day` | 4.0 | kWh/day | D | first guess only |
| `block5.pv_oversize` | 1.3 | ratio | D | first guess only |
| first-guess floor (hard-coded) | 10 | kWp | D | assumed, no source |
| `block5.plot_growth_margin` | 1.5 | ratio | D | |
| `block5.m2_per_kwp` | 8.0 | m²/kWp | D | one value for every country, a placeholder until a country value exists |
| `block5.spacing_factor` | 1.5 | ratio | D | |
| `block5.powerhouse_m2` | 60 | m² | D | placeholder |
| `block5.max_slope_pct` | 10 | % | D | |
| `block5.dwelling_setback_m` | 50 | m | D | a fixed default, open until a country rule |
| `block5.road_clearance_m` | 10 | m | D | |
| `block5.water_line_clearance_m` | 15 | m | D | |
| `block5.search_buffer_m` | 500 | m | D | |
| `block5.wide_search_m` | 1,000 | m | D | placeholder |
| `block5.candidates` | 5 | plots | D | |
| `block5.weight_load_per_km` | 1.0 | per km | D | assumed |
| `block5.weight_anchor_per_km` | 0.5 | per km | D | assumed |
| `block5.weight_slope_per_pct` | 0.05 | per % | D | assumed |
| `block5.penalty_cropland` | 0.3 | score | D | assumed |
| `block5.penalty_trees` | 0.6 | score | D | assumed |
| `block5.access_search_m` | 5,000 | m | D | |
| `block5.access_track_min_m` | 0 | m | D | placeholder |
| `block5.max_road_distance_m` | 300 | m | D | placeholder, read only with `road_exclusion` on |
| `block5.weight_road_per_100m` | 0.2 | per 100 m | D | no source, read only with `road_exclusion` on |

## Sun

PVGIS 5.3 gives hourly yield for a typical year on the SARAH-3 data, 2005 to
2023, at the best tilt, facing the equator. When PVGIS gives no year the run
stops and says so. With `block5.solar_fallback_nasa` on (off by default), NASA
POWER's hourly 2023 year is used through a simple PV model with 14% losses, and
the result is tagged proxy.

The yearly yields of the PVGIS years give the yield exceeded in 50, 90, 95 and
99% of years (P50 to P99), in three sets. The first is the percentiles of the
years themselves. The second is a normal distribution on their mean and
standard deviation. The third adds the uncertainty of the estimate:

$$Y_p = \bar{Y}\,(1 - z_p\,\sigma), \qquad \sigma = \sqrt{(SD_y/\bar{Y})^2 + 0.05^2 + 0.02^2 + 0.02^2}$$

with $\bar{Y}$ the mean yearly yield in kWh/kWp, $SD_y$ its standard deviation
between years, $z_p$ the standard normal quantile (1.2816 for P90, 1.6449 for
P95, 2.3263 for P99), and 5%, 2% and 2% the assumed uncertainty of the
satellite data, the model and the losses (hard-coded, tag D).

These yields are reported only. Step 7 and every step after it size on the
typical year, whatever the switch says.

## Wind

Mean speed at 10 m and 50 m comes from the Global Wind Atlas and is carried to
the hub height with a power law fitted between the two. The hourly shape is the
10 m wind speed of the PVGIS typical year, scaled so its mean is the hub mean.
Where the solar year is NASA POWER's, the hourly shape is NASA POWER's too.

Three turbine classes are read: 5, 20 and 50 kW, at hubs of 18, 24 and 36 m. A
class is handed to step 7 only when the mean speed at its hub is at least
4.5 m/s. The power curve has a cut-in of 3 m/s, rated power at 11 m/s, a cut-out
of 25 m/s and 10% losses.

Two placements are read. The default is the atlas cell under the power-house
plot, and it is the one step 7 sizes on. The second, called the optimistic
case, is the windiest cell within 2 km that is at least 150 m from any
building. It is kept only when it is windier than the plot's cell, and it is
shown beside the default.

A separate flag marks the site as worth a wind study when the mean speed at
50 m is above 5.5 m/s (`block5.wind_threshold_ms`). It is for display and
gates nothing.

Every wind value here (hub heights, entry speed, power curve, losses, search
distances) is a placeholder, tag D.

## Biomass

Residues are the tonnage of maize, rice, sorghum and millet within 5 km, times
a residue ratio of 1.0, of which 25% can be collected. A gasifier uses 1.3 kg
per kWh. With `block5.residue_seasonal` on (the default), residues arrive with
each crop's harvest and can be stored for six months. Off, the residues are one
yearly budget with no season. Dung is 10 kg per head and day, a quarter of it
collected, giving 0.04 m³ of biogas per kg and 1.8 kWh per m³.

Every biomass value here is a placeholder, tag D.

## Hydro

Rivers within 5 km come from HydroRIVERS, and the fall along them from the
Copernicus 30 m elevation model. A first screening flags a stream when it
falls at least 10 m over at most 1,000 m of its length.

The reading then ranks the reaches near the site and proposes the first
(`block5.hydro_propose`, on by default). A proposed reach is sized only when
it passes four tests:

| Test | Threshold | Parameter | Tag |
|---|---|---|---|
| usable head | at least 10 m | `block5.hydro_gate_head_m` | D |
| usable dry-season flow | at least 0.005 m³/s | `block5.hydro_gate_q95_m3s` | D |
| power in the driest month | at least 5 kW | `block5.hydro_gate_dry_kw` | D |
| distance of the powerhouse from the outline | at most 5,000 m | `block5.hydro_gate_distance_m` | D |

The usable head of the gate is the fall less a guard of 8 m, times 0.90, the
share of the head kept after losses. The usable flow is

$$Q = \max\left(\min(0.20\,Q_r,\ (1 - 0.20)\,Q_r) - Q_c,\ 0\right)$$

with $Q_r$ the river's flow in m³/s (RiverATLAS's lowest monthly mean, held
constant through the year), the first 0.20 the share a scheme may take, the
second 0.20 the reserve that stays in the river, and $Q_c$ the flow already
committed to others (0 by default). The power is

$$P = 9.81\ \eta\, Q\, h\ \text{kW}$$

with an efficiency $\eta$ of 0.6 and $h$ the head in m. The gate uses the
usable head above. The sizing of a scheme uses the fall times 0.90, without
the guard.

No river enters the sizing on its own. The user confirms one, because modelled
flow at a village scale can be wrong several times over. A proposed reach that
passes the tests is sized beside the run for comparison. It stays out of the
totals until the user confirms it.

Every hydro value here (the head guard, the shares, the efficiency and the four
thresholds) is a placeholder, tag D.

## Limits

- The plot search sees land cover, not who owns the land.
- The first-guess floor of 10 kWp is hard-coded. The score weights and the land cover penalties are assumed, with no source.
- The 8 m² per kWp is the same for every country.
- The P50 to P99 yields are reported and not used in any sizing.
- Modelled river flow needs a measurement before anyone trusts it.
- Wind is a yearly mean on a 250 m grid. The wind, biomass and hydro parameters are placeholders.
- The stored output still carries a hydro flag whose note says hydro is parked. That note is out of date, and the app does not show it. The hydro reading is on by default and step 7 can size a confirmed scheme.

## Code

- `packages/core/src/gisele/core/block5/siting.py`: `run_siting`, `first_guess_kwp`, `required_area`, `find_plots`, `priced_access_m`, `wind_flag`
- `packages/core/src/gisele/core/block5/fit.py`: `field_need_m2`, `check`
- `packages/core/src/gisele/core/block5/solar_range.py`: `yield_range`
- `packages/core/src/gisele/core/block5/wind.py`: `read_wind`, `shear_alpha`, `power_curve`, `scale_hours`
- `packages/core/src/gisele/core/block5/biomass.py`: `read_biomass`
- `packages/core/src/gisele/core/block5/residue_season.py`: `build_season`
- `packages/core/src/gisele/core/block5/hydro.py`: `read_hydro`, `largest_fall`
- `packages/core/src/gisele/core/block5/hydro_reaches.py`: `read_reaches`
- `packages/core/src/gisele/core/block5/hydro_flow.py`: `residual`, `guarded_head_m`, `power_kw`
- `packages/data/src/gisele/data/resource.py`: `SolarAdapter.fetch_point`
- `packages/core/src/gisele/core/pv_siting.py` and `packages/core/src/gisele/core/pv_layout/` for the panel layout

## References

- DTU, Global Wind Atlas 4.0.
- European Commission, Joint Research Centre, PVGIS 5.3.
- ESA, Copernicus DEM GLO-30.
- NASA Langley Research Center, POWER, for the solar and wind year when PVGIS gives none.
- Lehner, B. and Grill, G. (2013). Global river hydrography and network routing. *Hydrological Processes* 27(15), 2171-2186.
- Linke, S. et al. (2019). Global hydro-environmental sub-basin and river reach characteristics at high spatial resolution. *Scientific Data* 6, 283. (RiverATLAS)
