# Parameters

Every parameter a study reads, with its value, unit, tag and basis. A value with no good source yet is a placeholder: it is tagged default (D), its basis says so, and it is listed at the end of this page. Replace it with a sourced value before you rely on it.

**Generated, never edited by hand.** `scripts/placeholder_register.py` writes this page and `parameters.csv` from the parameter tables: the Assumptions drawer's rows (`gisele.api.assumptions.table`) for a run with no edits, once per country of the country table. A row the same in every country is listed once, as `all`. A test fails when either file is out of date, so a change that adds a parameter adds its row. The prefixes `ws02.` to `ws10.` in some keys are part of the input names.

**The CSV's columns:** key, country, value, unit, tag, status, basis, source, page (where it shows) and used_in (the steps whose cache key reads it, from the run's declared graph). The run's own settings and the supply settings are choices of the run, not parameters of a method, and are left out. Find sites' screening parameters (`gisele.core.screen`), which no run reads, are listed too, under `find_sites.`; so are productive use v2's suitability weights and criteria, under `productive_v2.`, one row per weight and one per criterion with its scoring rule. A v2 row whose quality is ASSUMPTION is tagged default and counts as a placeholder; any other quality is tagged proxy, as the run tags it.

**Status**, read from what each row's basis and source already say:
- `placeholder`: its basis or source says it is one;
- `missing`: the country table has no value for that country (the run falls back);
- `to check`: a default with no source named and not marked a placeholder;
- `sourced`: it names a published source or comes from a sourced table.

**1128 rows**: 490 placeholder, 76 missing, 294 to check, 268 sourced. Countries: KEN, MOZ, NGA, RWA, TZA, UGA.

## By block

| Prefix | Placeholder | Missing | To check | Sourced |
|---|---:|---:|---:|---:|
| `block1` | 2 | 0 | 9 | 2 |
| `block2` | 1 | 0 | 21 | 1 |
| `block3` | 6 | 0 | 45 | 11 |
| `block4` | 15 | 0 | 13 | 16 |
| `block5` | 42 | 0 | 36 | 0 |
| `block6` | 50 | 0 | 31 | 5 |
| `block7` | 24 | 0 | 43 | 3 |
| `block8` | 13 | 0 | 9 | 1 |
| `block9` | 27 | 0 | 35 | 2 |
| `catalogue` | 72 | 0 | 0 | 41 |
| `country` | 12 | 76 | 0 | 107 |
| `finance` | 6 | 0 | 3 | 0 |
| `find_sites` | 19 | 0 | 0 | 1 |
| `loop` | 0 | 0 | 5 | 0 |
| `mgpy` | 5 | 0 | 12 | 0 |
| `offer` | 0 | 0 | 0 | 16 |
| `productive_v2` | 175 | 0 | 0 | 58 |
| `row11` | 19 | 0 | 7 | 0 |
| `ws03` | 1 | 0 | 0 | 1 |
| `ws05` | 0 | 0 | 0 | 2 |
| `ws07` | 1 | 0 | 23 | 1 |
| `ws10` | 0 | 0 | 2 | 0 |

## The country table's missing cells

Each ✗ is a column the country table has no value for in that country.

| Column | KEN | MOZ | NGA | RWA | TZA | UGA |
|---|---|---|---|---|---|---|
| `country.connection_fee_usd` | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| `country.corporate_tax_rate` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.grid_arrival_compensation` |  |  |  | ✗ | ✗ |  |
| `country.import_duty_rate` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.licensing_exempt_kw` | ✗ |  |  |  |  |  |
| `country.local_lending_rate_real` | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| `country.lv_voltage_tolerance` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.minigrid_tariff_local_kwh` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.minigrid_tariff_sensitivity_name` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.minigrid_tariff_sensitivity_usd_kwh` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.minigrid_tariff_usd_kwh` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.minigrid_tariff_year` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.plan_sites` |  |  |  | ✗ | ✗ |  |
| `country.public_metering` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.rbf_usd_per_connection` | ✗ | ✗ |  | ✗ |  |  |
| `country.solar_exemption` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.tax_depreciation_years` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.tax_loss_carry_years` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.vat_rate` | ✗ |  | ✗ | ✗ | ✗ | ✗ |
| `country.wacc_real` | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |

## Every placeholder

The basis is cut at 160 characters here; the CSV keeps it whole.

| Key | Country | Value | Unit | Page | Basis |
|---|---|---|---|---|---|
| `block1.arrival_substation_km` | all | 10.0 | km | context | a planned transmission line counts toward the grid-arrival class only with a substation, planned or mapped, within this distance of the site; a placeholder |
| `block1.wealth_between_share` | all | 0.5 | share of variance | context | the share of household wealth variance that lies between the relative wealth index's 2.4 km cells, which weighs a building's cell against its footprint's rank… |
| `block2.household_min_area_m2` | all | 15.0 | m2 | community | placeholder: the smallest building counted as a household under 'each building is a household, ignoring small buildings'; 15 m2 is where block 2's size classes… |
| `block3.critical_unclassed_health_share` | all | 1.0 | share | demand | placeholder (D): the critical share of a health facility with no listed class (a footprint or a pin), screened whole as the nine classes IRENA does not split;… |
| `block3.ecooking_eligible_share` | all | 1.0 | share | demand | placeholder (D): every connected household eligible |
| `block3.household_library` | all | off | switch | demand | on, block 3 draws each household's desired level from the household demand library, with placeholder household types (D) that reproduce the default ladder unti… |
| `block3.wiring_extra_building_usd` | all | 0.0 | USD | demand | house wiring for each more building of a homestead, run from the main house: none by default, the meter and the wiring on the main house only (at USD 0 take-up… |
| `block3.wiring_subsidy_share` | all | 0.5 | share | demand | share of the wiring a subsidy pays when the payer is 'subsidised'; a placeholder to set to the programme's own share |
| `block3.wiring_usd` | all | 145.0 | USD | demand | in-house wiring per household, part of the effective price, USD 145 at 2025 prices, a placeholder; about USD 115 in rural Tanzania, about 8.8 times the connect… |
| `block4.anchor_load_factor` | all | 0.7 | share | productive | an anchor draws 70% of its rated power over its hours, placeholder |
| `block4.brick_market_ring_m` | all | 2000.0 | m | productive | The ring around the outline whose new houses a site's presses serve. Placeholder. |
| `block4.brick_openings_share` | all | 0.15 | share of wall area | productive | Doors and windows, no blocks. Placeholder. |
| `block4.brick_press_cap` | all | 2 | presses a site | productive | At most this many a site. Placeholder. |
| `block4.brick_press_load_factor` | all | {'low': 0.5, 'central': 0.7, 'high': 0.9} | share of rated power while pressing | productive | Placeholder, assumed: no source found; metered use of a press on a mini-grid would replace it. |
| `block4.brick_press_trigger` | all | 0.3 | share of one press's season | productive | A press is placed only where demand fills at least this share of its dry season. Placeholder. |
| `block4.brick_road_m` | all | 100.0 | m | productive | A press's building within this distance of a road trucks can use (any road but a path), for cement in and blocks out. Placeholder. |
| `block4.brick_wall_height_m` | all | 2.4 | m | productive | A house's wall height. Placeholder. |
| `block4.brick_wall_share` | all | {'low': 0.05, 'central': 0.1, 'high': 0.25} | share of new houses | productive | Placeholder, assumed: houses built with block walls (cement block or fired brick). Neither INE's 2017 census tables nor the DHS 2022-23 report had been read wh… |
| `block4.brick_working_days_month` | all | 22.0 | days a month | productive | Working days in a dry-season month. Placeholder. |
| `block4.candidates_fixed_share` | all | {'cold_room': 1.0, 'chest_freezer': 1.0, 'milk_chiller': 1.0, 'vaccine_fridge': 1.0} | share | productive | the share of a candidate's daily energy that is fixed (holding, standby) and never takes the retained throughput; a placeholder, D: the catalogue has no fixed… |
| `block4.es_generator_rate` | all | 0.25 | share of firms | productive | Enterprise Survey generator ownership, placeholder: the country table does not yet carry Mozambique's figure |
| `block4.genset_kwh_per_litre` | all | 2.0 | kWh/litre | productive | a small generator at part load, placeholder, source to find |
| `block4.sector_shares` | all | {'retail_shop': 0.4, 'bar_restaurant': 0.12, 'phone_charging': 0.1, 'hair_salon': 0.1, 'tailoring': 0.1, 'guest_house': 0.04} | share | productive | trade first, then services, then light manufacturing (AMDA fallback), weights normalised in use; the split is a placeholder until the archetype library's distr… |
| `block4.small_type_shares` | all | {'retail_shop': 0.45, 'phone_charging': 0.2, 'tailoring': 0.2, 'hair_salon': 0.15} | share | productive | docs/methods/05-productive-use.md lever 2: new micro-entrepreneurs take the small types; split a placeholder |
| `block5.access_track_min_m` | all | 0.0 | m | resource | placeholder (D): a plot this close to a mapped road needs no access track; whether the sources give such a distance is being checked |
| `block5.biogas_kwh_per_m3` | all | 1.8 | kWh/m3 | resource | GISEle's biomass screening design: a placeholder (D) until it is validated: a biogas genset's electricity a cubic metre, 1.8 kWh (about 6 kWh of heat at 30%) |
| `block5.biogas_m3_per_kg` | all | 0.04 | m3/kg | resource | GISEle's biomass screening design: a placeholder (D) until it is validated: the biogas a kilogram of fresh dung gives, 0.04 m3 |
| `block5.biomass_radius_km` | all | 5.0 | km | resource | GISEle's biomass screening design: a placeholder (D) until it is validated: the disk is the outline's equivalent radius plus 5 km around its centre, as product… |
| `block5.dung_collected_share` | all | 0.25 | share | resource | GISEle's biomass screening design: a placeholder (D) until it is validated: the share of the dung collected, 0.25 |
| `block5.dung_kg_per_head_day` | all | 10.0 | kg/head/day | resource | GISEle's biomass screening design: a placeholder (D) until it is validated: the dung a head of cattle gives a day, 10 kg |
| `block5.gasifier_kg_per_kwh` | all | 1.3 | kg/kWh | resource | GISEle's biomass screening design: a placeholder (D) until it is validated: a gasifier genset's dry residue per kWh, 1.3 kg |
| `block5.hydro_committed_m3s` | all | 0.0 | m3/s | resource | other committed use, taken off once: 0, the hydro screening method, a placeholder (D) until it is validated |
| `block5.hydro_efficiency` | all | 0.6 |  | resource | water to wire on net head: 0.60, with 0.44 and 0.67 printed beside, the hydro screening method, a placeholder (D) until it is validated |
| `block5.hydro_floor_m` | all | 60.0 | m | resource | a D screening diagnostic beside the line's own read: each sample takes the lowest GLO-30 cell within 60 m of it, since a line traced at 15 arc-seconds sits on… |
| `block5.hydro_gate_distance_m` | all | 5000.0 | m | resource | the furthest a reach's powerhouse may be from the outline: 5,000 m, a placeholder (D) until it is validated |
| `block5.hydro_gate_dry_kw` | all | 5.0 | kW | resource | the dry-season power a reach needs on its guarded head: 5 kW, a placeholder (D) until it is validated |
| `block5.hydro_gate_head_m` | all | 10.0 | m | resource | the guarded head a reach needs: 10 m (a raw fall of 19.11 m), a placeholder (D) until it is validated |
| `block5.hydro_gate_q95_m3s` | all | 0.005 | m3/s | resource | the residual Q95 a reach needs at the centre share: 0.005 m3/s, a placeholder (D) until it is validated |
| `block5.hydro_guard_m` | all | 8.0 | m | resource | the fall a batch takes off before it admits a reach: 8 m, the hydro screening method, a placeholder (D) until it is validated |
| `block5.hydro_median_m` | all | 90.0 | m | resource | the power sources pass: a placeholder (D) until it is validated: the running median along the stream that damps the surface model's noise, 90 m (three GLO-30 c… |
| `block5.hydro_min_head_m` | all | 10.0 | m | resource | the power sources pass: a placeholder (D) until it is validated: the fall a stream needs for the flag, 10 m, a screening threshold, not a turbine's eligibility |
| `block5.hydro_near_threshold_m` | all | 2.5 | m | resource | the power sources pass: a placeholder (D) until it is validated: the band either side of the threshold within which the largest fall reads 'near the threshold,… |
| `block5.hydro_path_m` | all | 1000.0 | m | resource | the power sources pass: a placeholder (D) until it is validated: the longest stretch of one stream a fall is measured over, 1 km |
| `block5.hydro_radius_km` | all | 5.0 | km | resource | the power sources pass: a placeholder (D) until it is validated: the streams within 5 km of the outline |
| `block5.hydro_reserve_fraction` | all | 0.2 |  | resource | the environmental reserve, a share of each day's natural flow: 0.20, the hydro screening method, a placeholder (D) until it is validated |
| `block5.hydro_retained_head` | all | 0.9 |  | resource | the share of the gross fall kept as net head: 0.90, a placeholder (D) until it is validated |
| `block5.hydro_sample_m` | all | 30.0 | m | resource | the power sources pass: a placeholder (D) until it is validated: the spacing of the elevation samples along a stream, 30 m |
| `block5.hydro_share` | all | 0.2 |  | resource | the share of each day's natural flow that may be taken, the centre case: 0.20 (Richter et al. 2012), a placeholder (D) until it is validated |
| `block5.hydro_share_looser` | all | 0.33 |  | resource | the looser case, reported beside the centre: 0.33, Thima as its basis, a placeholder (D) until it is validated |
| `block5.max_road_distance_m` | all | 300.0 | m | resource | access: the plot within 300 m of a road, placeholder; read only with road_exclusion on |
| `block5.powerhouse_m2` | all | 60.0 | m2 | resource | power house with batteries, inverters and a generator bay, placeholder |
| `block5.residue_opening` | all | steady |  | resource | GISEle's seasonal residue design: a placeholder (D) until it is validated: 'steady', the design year repeats and each cohort released late in the year is carri… |
| `block5.residue_ratio` | all | {'maize': 1.0, 'rice': 1.0, 'sorghum': 1.0, 'millet': 1.0} | t dry residue/t reported product | resource | GISEle's biomass screening design: a placeholder (D) until it is validated: one residue-to-product ratio of 1.0 for every cereal until each crop's own ratio is… |
| `block5.residue_recoverable_share` | all | 0.25 | share | resource | GISEle's biomass screening design: a placeholder (D) until it is validated: the share of the residue that can be collected, 0.25 |
| `block5.residue_storage_months` | all | 6 | months | resource | GISEle's seasonal residue design: a placeholder (D) until it is validated: a cohort of residue is usable from its arrival day and unusable from the same date s… |
| `block5.wide_search_m` | all | 1000.0 | m | resource | placeholder (D): on the plot-PV loop's pass, where no cell within search_buffer_m is suitable, plots are searched this far around the site before the network r… |
| `block5.wind_building_m` | all | 150.0 | m | resource | GISEle's wind screening design: a placeholder (D) until it is validated: the optimistic case's cell at least 150 m from any building |
| `block5.wind_cut_in_ms` | all | 3.0 | m/s | resource | GISEle's wind screening design: a placeholder (D) until it is validated: the generic curve's cut-in |
| `block5.wind_cut_out_ms` | all | 25.0 | m/s | resource | GISEle's wind screening design: a placeholder (D) until it is validated: the generic curve's cut-out, shut down from it |
| `block5.wind_entry_ms` | all | 4.5 | m/s | resource | GISEle's wind screening design: a placeholder (D) until it is validated: a class enters sizing where its hub mean reaches 4.5 m/s |
| `block5.wind_hub_20kw_m` | all | 24.0 | m | resource | GISEle's wind screening design: a placeholder (D) until it is validated: the 20 kW class's 24 m tower |
| `block5.wind_hub_50kw_m` | all | 36.0 | m | resource | GISEle's wind screening design: a placeholder (D) until it is validated: the 50 kW class's 36 m tower |
| `block5.wind_hub_5kw_m` | all | 18.0 | m | resource | GISEle's wind screening design: a placeholder (D) until it is validated: the 5 kW class's 18 m tower |
| `block5.wind_losses_pct` | all | 10.0 | % | resource | GISEle's wind screening design: a placeholder (D) until it is validated: availability and electrical losses, 10% |
| `block5.wind_rated_ms` | all | 11.0 | m/s | resource | GISEle's wind screening design: a placeholder (D) until it is validated: the generic curve's rated speed |
| `block5.wind_search_m` | all | 2000.0 | m | resource | GISEle's wind screening design: a placeholder (D) until it is validated: the optimistic case's windiest cell within 2 km of the plot |
| `block6.battery_c_rate` | all | 0.5 | kW per kWh | supply | the inverter-charger at most half the usable capacity per hour, placeholder |
| `block6.battery_eta_charge` | all | 0.95 |  | supply | about 90% round trip for LFP with its inverter-charger, placeholder |
| `block6.biogas_life_years` | all | 15.0 | years | supply | the biogas plant package's life, bought again at its end: a placeholder (D) until it is validated |
| `block6.biogas_om_share` | all | 0.03 | share of installed capex a year | supply | the biogas plant's O&M, a share of its package's installed capex (its hardware with its installation labour) a year, in blocks 6 and 8 alike: a placeholder (D)… |
| `block6.biogas_plant_usd_kw` | all | 4000.0 | USD/kW | supply | the biogas plant package: the digester, its gas handling, the genset and its controls, per kW of nameplate: a placeholder (D) until it is validated. A per-kW d… |
| `block6.biomass_availability` | all | 1.0 | share | supply | the share of each hour a biomass genset can run at its nameplate: a placeholder (D) until it is validated; 1, no planned or forced outage is modelled |
| `block6.biomass_collection_dung_usd_t` | all | 5.0 | USD/t fresh | supply | cattle dung collection: collecting and delivering a fresh tonne to the plant gate: a placeholder (D) until it is validated |
| `block6.biomass_collection_residue_usd_t` | all | 40.0 | USD/t dry | supply | crop residue collection: collecting, loading and delivering a dry tonne to the plant gate: a placeholder (D) until it is validated |
| `block6.biomass_firm_hours` | all | 8760.0 | h/year | supply | the power floor's conditional-availability case: a biomass genset counts for at most the constant power its year's fuel can keep up over this many hours, every… |
| `block6.biomass_max_kw` | all | 100.0 | kW | supply | the most nameplate each biomass genset takes: a placeholder (D) until it is validated; a screening cap, not a plant design |
| `block6.cost_of_lost_load_usd_kwh` | all | 1.0 | USD/kWh | supply | block 6: about USD 1 per kWh from published willingness-to-pay ceiling, placeholder |
| `block6.critical_reserve_kwh` | all | 0.0 | kWh | supply | placeholder (D): battery energy held for the critical load in the replay, released in its shortage and charged back from the plant; 0, no reserve. No event dur… |
| `block6.critical_unserved_weight` | all | 1000.0 | x | supply | placeholder (D): in the replay's second stage a critical kWh unserved costs the noncritical one times this, which keeps strict priority hour by hour (any value… |
| `block6.ecooking_coincidence` | all | 1.0 | share | supply | placeholder (D): the share of the participants' cookers drawing their rating at once in the check; 1, all at once, a bound and not an estimate. No sourced coin… |
| `block6.fuel_sensitivity` | all | 0.3 | share | supply | diesel price low and high at -30% and +30%, placeholder band |
| `block6.gasifier_genset_usd_kw` | all | 3000.0 | USD/kW | supply | the gasifier genset package: the gasifier, its gas cleaning and cooling, the engine-generator and its controls, per kW of nameplate: a placeholder (D) until it… |
| `block6.gasifier_life_years` | all | 10.0 | years | supply | the gasifier genset package's life, bought again at its end: a placeholder (D) until it is validated |
| `block6.gasifier_om_share` | all | 0.05 | share of installed capex a year | supply | the gasifier genset's O&M, a share of its package's installed capex (its hardware with its installation labour) a year, in blocks 6 and 8 alike: a placeholder… |
| `block6.genset_max_life_years` | all | 15.0 | years | supply | a generator that rarely runs still ages; placeholder cap on its life in years |
| `block6.genset_unit_price` | all | units |  | supply | Placeholder (D) prices, provisional installed cost estimates for commercial unit sizes, or the catalogue's USD 400/kW line |
| `block6.hydro_board_usd` | all | 500.0 | USD | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: the local board, a placeholder (D), provisional |
| `block6.hydro_canal_section_m2` | all | 0.25 | m2 | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: the reference section, a placeholder (D), provisional |
| `block6.hydro_canal_usd_m` | all | 100.0 | USD/m | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: canal at 0.25 m2, a placeholder (D), provisional |
| `block6.hydro_curve_a` | all | 6026.218040025342 | USD | supply | the whole-scheme cost curve's coefficient a: a power law, cost = a x kWe^b, fitted by least squares on log total cost against log kWe through the capacity-only… |
| `block6.hydro_curve_b` | all | 1.0025558027448345 |  | supply | the whole-scheme cost curve's exponent b on the kWe priced: a power law, cost = a x kWe^b, fitted by least squares on log total cost against log kWe through th… |
| `block6.hydro_headrace_usd_m` | all | 75.0 | USD/m | supply | an ordinary low-pressure HDPE gravity headrace of about 150 mm nominal class, installed (pipe, ordinary joints and fittings, ordinary installation), half the s… |
| `block6.hydro_intake_usd` | all | 8000.0 | USD | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: intake, forebay and tailrace, a placeholder (D), provisional |
| `block6.hydro_labour_share` | all | 0.12 |  | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: installation labour, once, a placeholder (D), provisional |
| `block6.hydro_pipe_usd_m` | all | 150.0 | USD/m | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: at 150 mm and 10 bar, a placeholder (D), provisional |
| `block6.hydro_powerhouse_m2_kw` | all | 0.5 | m2/kW | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: floor a kW, a placeholder (D), provisional |
| `block6.hydro_powerhouse_min_m2` | all | 12.0 | m2 | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: the smallest house, a placeholder (D), provisional |
| `block6.hydro_powerhouse_usd_m2` | all | 250.0 | USD/m2 | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: the building, a placeholder (D), provisional |
| `block6.hydro_surge_allowance` | all | 0.25 | share of the static head | supply | the surge allowance on the static head that gives the design pressure: a D desk centre, a screen between UNIDO's 10% minimum provision for the tail end and NCA… |
| `block6.hydro_track_usd_km` | all | 19088.0 | USD/km | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: catalogue v9's installed track, a placeholder (D), provisional |
| `block6.hydro_turbine_usd_kw` | all | 2000.0 | USD/kW | supply | the hydro cost model, a provisional installed cost estimate, USD 2025: turbine and controls, a placeholder (D), provisional |
| `block6.max_unserved_share` | all | 0.02 | share of energy | supply | reliability cap on unserved energy, gisele-local v0.7.2 (mgpy_bridge.py, a934759) default, placeholder |
| `block6.power_floor_coincidence` | all | False |  | supply | On, the power floor lifts the households' part of the load by block 3's coincidence factor (a placeholder table); off, the default until the factor has a sourc… |
| `block6.pv_dc_ac_ratio` | all | 1.2 |  | supply | PV array kWp per kW of PV inverter, placeholder |
| `block6.wind_life_years` | all | 20.0 | years | supply | the turbine package's life: a placeholder (D) until it is validated; the catalogue has no life row for it |
| `block6.wind_max_kw` | all | 100.0 | kW | supply | the most wind one placement takes, all classes together: a placeholder (D) until it is validated; the small-wind range is 5 to 100 kW. A screening cap, not a s… |
| `block6.wind_om_share` | all | 0.02 | share of installed capex a year | supply | wind O&M, a share of the turbine package's installed capex (its hardware with its installation labour) a year, in blocks 6 and 8 alike: a placeholder (D) until… |
| `block6.wind_tie_drop_max` | all | 0.05 | share of the line voltage | supply | the tie's voltage-drop margin, line only, until the route's own headroom is known a placeholder (D) until it is validated |
| `block6.wind_tie_loading` | all | 0.8 |  | supply | each MV end's transformer at most this share of its rating, block 7's loading allowance: a placeholder (D) until it is validated |
| `block6.wind_tie_lv_max_m` | all | 1000.0 | m | supply | the optimistic case's tie line is LV up to this length and MV with a transformer at each end beyond it: a placeholder (D) until it is validated; a cost screen,… |
| `block6.wind_tie_lv_row` | all | lv_abc_4x95 |  | supply | the LV tie line's catalogue row, the largest aerial bundled cable: a placeholder (D) until it is validated |
| `block6.wind_tie_lv_v` | all | 400.0 | V | supply | the LV tie's three-phase line voltage: a placeholder (D) until it is validated |
| `block6.wind_tie_mv_kv` | all | 11.0 | kV | supply | the MV tie's line voltage, the mini-grid 11 kV line's: a placeholder (D) until it is validated |
| `block6.wind_tie_mv_row` | all | minigrid_mv_line_11kv |  | supply | the MV tie line's catalogue row, the mini-grid 11 kV line: a placeholder (D) until it is validated |
| `block6.wind_tie_pole_m` | all | 40.0 | m | supply | one LV pole with its hardware every this many metres of the LV tie line: a placeholder (D) until it is validated |
| `block6.wind_tie_power_factor` | all | 0.9 |  | supply | the end transformers rated at the placement's cap over this power factor: a placeholder (D) until it is validated |
| `block7.guard_1ph_max_kva` | all | 15.0 | kVA | network | the largest load one single-phase connection carries; placeholder: a 230 V service of about 65 A, before any country's connection rules are read. 0 switches th… |
| `block7.guard_3ph_max_kva` | all | 100.0 | kVA | network | the largest load one three-phase low-voltage connection carries, about 145 A at 400 V; above it a load is given its own transformer or a medium-voltage connect… |
| `block7.inverter_surge_factor` | all | 2.0 | x rating | network | the battery inverter's surge over its rating for the few seconds of a start (the supply preview's inverter); placeholder |
| `block7.lv_voltage_tolerance` | all | 0.1 | share | network | the supply-voltage tolerance at the customer's terminals every LV feeder is checked against at the design-horizon load: the country table's where it has one (M… |
| `block7.motor_dip_limit` | all | 0.1 | share | network | the largest dip a start may cause at the motor's pole, where its neighbours are connected; placeholder |
| `block7.motor_efficiency` | all | 0.85 | share | network | a small motor's efficiency at rated load, for its rated current; placeholder |
| `block7.motor_min_start_pu` | all | 0.8 | pu | network | the lowest voltage at a motor's terminals during its start for it to accelerate; placeholder |
| `block7.motor_start_multiplier` | all | 6.0 | x rated current | network | a motor started direct on line draws this multiple of its rated current (locked-rotor current, 5 to 8 times for IEC 60034-12 design N motors); placeholder |
| `block7.motor_start_pf` | all | 0.35 |  | network | the power factor of a motor's locked-rotor current at start; placeholder |
| `block7.mv_kv` | all | 33.0 | kV | network | docs/methods/08-network.md: MV standard, 11 or 33 kV; placeholder |
| `block7.mv_v_min_pu` | all | 0.95 | pu | network | MV planning limit at every transformer; the transformer's off-load tap (+-5% in 2.5% steps) holds its LV busbar at 1.0 pu; placeholder |
| `block7.peak_multiplier` | all | ramp_10min_mean_household |  | network | the default: the multiplier c(N) on a feeder's summed customer peaks before every power flow. placeholder: 1.6 at 20 meters or fewer, 1.0 at 200 or more, log-l… |
| `block7.power_factor` | all | 0.9 |  | network | households' loads (lighting, phones, TVs, fridges): the ported engine's single factor, kept for them; placeholder |
| `block7.power_factor_productive` | all | 0.8 |  | network | productive users' loads, most of them motors at part load (mills, presses, pumps, compressors), the rated power factor of a small induction motor; placeholder |
| `block7.power_factor_public` | all | 0.9 |  | network | public facilities' loads (lighting, computers, vaccine fridges); placeholder |
| `block7.single_phase_transformers` | all | True |  | network | in a three-phase MV design, a cluster that a single-phase 5, 10 or 16 kVA pole transformer carries and that has no three-phase meter also gets that option, acr… |
| `block7.soft_starter_multiplier` | all | 3.0 | x rated current | network | a soft starter's starting current; placeholder |
| `block7.soft_starter_usd_per_kw` | all | 35.0 | USD per kW | network | a soft starter for a small motor, installed; placeholder |
| `block7.switch_every_m` | all | 1000.0 | m | network | a sectionalising switch per km of feeder, placeholder rule |
| `block7.transformer_loading_limit` | all | 0.8 | share | network | a transformer carries its cluster's coincident peak at up to 80% of its rating (the LV thermal planning limit applied to it); placeholder |
| `block7.transformer_uk` | all | 0.04 | share | network | a pole transformer's short-circuit impedance, for the dip behind it (IEC 60076-5's minimum up to 630 kVA); placeholder |
| `block7.unbalance_zero_sequence_scale` | all | 1.0 |  | network | The unbalance check's derived zero-sequence r0 and x0 multiplied by this (0.5 and 2.0 were tried), to show how far the result rests on the placeholder. Placeho… |
| `block7.vfd_multiplier` | all | 1.2 | x rated current | network | a variable-speed drive's starting current; placeholder |
| `block7.vfd_usd_per_kw` | all | 90.0 | USD per kW | network | a variable-speed drive for a small motor, installed; placeholder |
| `block8.breaker_trip_multiple` | all | 10.0 | x rating | costs | placeholder top of the C curve's instantaneous band, IEC 60898-1: the current that trips a feeder breaker for sure |
| `block8.failed_screen_rcd` | all | True | on/off | costs | one RCD or relay per feeder that fails the islanded protection screen, USD 150 (50 to 500), a documented choice, placeholder recorded 2026-10-20; warns and nev… |
| `block8.fence_margin_m` | all | 5.0 | m | costs | clearance inside the fence around the PV field and power house, placeholder |
| `block8.inverter_fault_multiple` | all | 1.2 | x rated current | costs | placeholder battery inverter short-circuit contribution; loop impedance is omitted, which can miss a failure but never invents one |
| `block8.opex_split` | all | single |  | costs | how the calibration falls on the operating lines: 'single', opex_calibration on every placeholder line but staff (the default), or 'esmap_2019', the named sens… |
| `block8.outside_meter_box` | all | True | on/off | costs | ARENE consumer rule Art 17(5): an outside prepaid meter box reachable from the public road, USD 30 per meter (15 to 60), a documented choice, placeholder recor… |
| `block8.pole_material` | all | wood |  | costs | 9 m poles, wood or concrete, placeholder |
| `block8.powerhouse_m2_large` | all | 60.0 | m2 | costs | power house above 250 kWp of PV, placeholder |
| `block8.powerhouse_m2_medium` | all | 30.0 | m2 | costs | power house up to 250 kWp of PV, placeholder |
| `block8.powerhouse_m2_small` | all | 15.0 | m2 | costs | power house up to 50 kWp of PV, placeholder |
| `block8.savings_rate_real` | all | 0.03 | per year, real | costs | what the replacement reserve earns, placeholder until the country table carries a savings rate |
| `block8.spread_user_edit` | all | 0.2 | share | costs | spread of a line the user edited as a what-if, placeholder |
| `block8.staffing` | all | {'public': {'staff_technician': [1.0, 1.0], 'staff_sales': [0.5, 1.0], 'staff_guard': [1.0, 0.0], 'staff_manager': [0.25, 0.0]}, 'community': {'staff_technicia… | FTE per site, FTE per 1,000 connections | costs | staffing table by operating model, placeholders until sourced from public operator data (AMDA benchmarking); the per-site part scales with the connections belo… |
| `block9.affordability_share` | all | 0.05 | share of household consumption | business | the Multi-Tier Framework's affordability test: the standard consumption package of 365 kWh a year for less than 5% of household income (ESMAP, Bhatia and Angel… |
| `block9.arrival_probability` | all | 0.2 | share | business | docs/methods/11-business-model.md: the grid arrives within the horizon; block 1's grid-arrival risk is not computed yet (the World Bank grid map is blocked), p… |
| `block9.arrival_rule_cut` | all | 0.02 | per year | business | a clear grid-arrival rule: the stranded-asset premium off the equity cost; placeholder until an instrument table is sourced |
| `block9.arrival_year` | all | 10 | year | business | docs/methods/11-business-model.md: the arrival year, placeholder |
| `block9.capitalised_interest_years` | all | 2 | years | business | the ramp-up years, from year 1, through which unpaid interest is capitalised when block9.debt_interest_ramp is capitalised; placeholder (D): block 9's two-year… |
| `block9.collection_cost_share` | all | {'prepaid_mobile': 0.03, 'agent': 0.07, 'postpaid': 0.05} | share of revenue | business | docs/methods/11-business-model.md: collection cost by channel, placeholders |
| `block9.concessional_rate_real` | all | 0.01 | per year, real | business | the concessional tranche's rate; placeholder until an instrument table is sourced |
| `block9.concessional_share` | all | 0.5 | share of the debt | business | the concessional tranche's share; placeholder until an instrument table is sourced |
| `block9.debt_grace_years` | all | 2 | years | business | docs/methods/11-business-model.md: interest only, placeholder |
| `block9.debt_tenor_years` | all | 10 | years | business | docs/methods/11-business-model.md: hard-currency loan, placeholder |
| `block9.depreciation_high` | all | 0.03 | per year | business | docs/methods/11-business-model.md: the high bundle's real depreciation on top of parity, placeholder |
| `block9.depreciation_low` | all | -0.01 | per year | business | docs/methods/11-business-model.md: the low bundle's real depreciation on top of parity, placeholder |
| `block9.devaluation_high` | all | 0.2 | share | business | docs/methods/11-business-model.md: the high bundle's one-off devaluation, placeholder |
| `block9.devaluation_year` | all | 3 | year | business | the high bundle's devaluation year, placeholder |
| `block9.dscr_covenant` | all | 1.3 | ratio | business | docs/methods/11-business-model.md: minimum DSCR, placeholder |
| `block9.dsra_months` | all | 6.0 | months | business | the debt service reserve under project finance, months of the first year's service funded from equity at close and released at maturity; placeholder (D), no re… |
| `block9.grid_detour_factor` | all | 1.3 | ratio | business | the MV route over the straight line where no route along the roads was found (the grid route step failed or had no roads), placeholder |
| `block9.grid_offroad_multiplier` | all | 1.5 | ratio | business | the grid extension's MV route runs along the roads; a km across country is priced at this multiple of a km beside a road (clearing, access, right of way), whic… |
| `block9.guarantee_spread_cut` | all | 0.015 | per year | business | the partial credit guarantee's cut in the debt spread; placeholder until an instrument table is sourced |
| `block9.hedge_fx_cut` | all | 0.02 | per year | business | the currency hedge or local lending: the FX component of the debt's country premium removed; placeholder until an instrument table is sourced |
| `block9.non_technical_loss` | all | {'public': 0.05, 'community': 0.05, 'private_local': 0.02, 'private_portfolio': 0.01} | share | business | docs/methods/11-business-model.md: the non-technical risk register (theft, mismanagement, low collection) by operating model, off a postpaid payment rate (prep… |
| `block9.payment_rate` | all | {'prepaid': 0.98, 'postpaid_public': 0.8, 'postpaid_private': 0.95} | share | business | prepaid 98% (bypass and theft only, whoever operates it); postpaid 80% for a public operator and 95% for a private or community one, less the operating model's… |
| `block9.price_arrival_rules` | all | False | switch | business | on prices each grid-arrival compensation rule GISEle knows (none, book value, Nigeria's NERC 2026 formula and the NPV of the lost net cash flows) at the arriva… |
| `block9.public_payment_rate` | all | 0.75 | share | business | public facilities on postpaid bills pay this share of them from the ministry's or the facility's budget, with no non-technical loss; a placeholder with no sour… |
| `block9.rbf_placeholder_usd` | all | 400.0 | USD per connection | business | docs/methods/11-business-model.md: a placeholder, the RBF toggle's rate where the country table has none, with no programme source: no DARES rate is USD 400 (t… |
| `block9.utility_rate_real` | all | 0.08 | per year, real | business | the utility's rate for the grid option under the investor lens, placeholder |
| `block9.vgf_share` | all | 0.2 | share of capex | business | the viability-gap grant toggle; placeholder until an instrument table is sourced |
| `catalogue.access_track` | all | 19088.0 | USD/km | costs | Access track from the nearest mapped road to the plot: low 10907, high 27268 (placeholder); added in v9: a new single-lane earth road in flat or hilly terrain,… |
| `catalogue.battery_bms_enclosure` | all | 8.0 | % of battery cost | costs | BMS and enclosure: low 5, high 12 (placeholder) |
| `catalogue.breaker_feeder` | all | 400.0 | USD/each | costs | Feeder breaker: low 200, high 800 (placeholder) |
| `catalogue.civil_works` | all | 8000.0 | USD/site | costs | Civil works on the plot: low 3000, high 15000 (placeholder); re-scoped in v9: works on the plot only; the track from the nearest mapped road to the plot is acc… |
| `catalogue.collection_fees` | all | 2.0 | % of revenue | costs | Mobile money and bank fees: low 1, high 3 (placeholder) |
| `catalogue.communication` | all | 50.0 | USD/month | costs | Communication and data: low 20, high 100 (placeholder) |
| `catalogue.contingency` | all | 10.0 | % of capex | costs | Contingency: low 5, high 15 (placeholder) |
| `catalogue.drop_fittings` | all | 30.0 | USD/drop | costs | Service drop fittings: low 15, high 50 (placeholder) |
| `catalogue.earthing_pole` | all | 40.0 | USD/each | costs | Earthing set per pole: low 20, high 70 (placeholder) |
| `catalogue.earthing_protection` | all | 3000.0 | USD/site | costs | Earthing and protection at power house: low 1500, high 6000 (placeholder) |
| `catalogue.fencing` | all | 25.0 | USD/m | costs | Fencing: low 15, high 40 (placeholder) |
| `catalogue.freight_inland_water` | all | 0.06 | USD/tonne-km | costs | Inland waterway freight (lake or river): low 0.03, high 0.12 (placeholder); for island and lakeshore sites |
| `catalogue.freight_rail` | all | 0.05 | USD/tonne-km | costs | Rail freight: low 0.03, high 0.1 (placeholder); only where the route uses a rail corridor |
| `catalogue.freight_road_paved` | all | 0.09 | USD/tonne-km | costs | Road freight on paved roads: low 0.05, high 0.15 (placeholder); rate applied on the AfTS-Db paved segments of the route |
| `catalogue.freight_road_unpaved` | all | 0.2 | USD/tonne-km | costs | Road freight on unpaved roads and tracks: low 0.1, high 0.4 (placeholder); rate applied on unpaved segments and the last mile |
| `catalogue.genset` | all | 400.0 | USD/kW | costs | Diesel generator: low 250, high 600 (placeholder); size-class curve later |
| `catalogue.grid_connection_fee` | all | 50.0 | USD/connection | costs | Utility connection fee paid by the household: low 10, high 150 (placeholder) |
| `catalogue.grid_cost_of_supply` | all | 0.1 | USD/kWh | costs | Utility cost of supply at MV: low 0.06, high 0.16 (placeholder); not the retail tariff |
| `catalogue.grid_line_om` | all | 2.0 | % capex/yr | costs | MV line O&M: low 1, high 3 (placeholder) |
| `catalogue.grid_outage_hours` | all | 500.0 | h/yr | costs | Grid outage hours: low 100, high 1500 (placeholder); valued at the cost of lost load |
| `catalogue.grid_td_losses` | all | 15.0 | % | costs | T&D losses to the MV point: low 10, high 25 (placeholder) |
| `catalogue.grid_transformer` | all | 70.0 | USD/kVA | costs | MV/LV transformer incl. installation: low 40, high 120 (placeholder) |
| `catalogue.indoor_commercial` | all | 150.0 | USD/each | costs | Commercial installation: low 80, high 300 (placeholder) |
| `catalogue.indoor_readyboard` | all | 45.0 | USD/household | costs | Household ready-board or indoor wiring: low 25, high 80 (placeholder) |
| `catalogue.insurance` | all | 1.0 | % of capex/yr | costs | Insurance: low 0.5, high 2 (placeholder) |
| `catalogue.inverter_pv` | all | 180.0 | USD/kW | costs | PV or hybrid inverter: low 120, high 260 (placeholder) |
| `catalogue.land_lease` | all | 500.0 | USD/ha/yr | costs | Land lease: low 100, high 1500 (placeholder); block 11 collects |
| `catalogue.life_battery_leadacid` | all | 5.0 | years or cycles | costs | Lead-acid battery: low 3, high 7 (placeholder); earlier of the two |
| `catalogue.life_battery_lfp` | all | 10.0 | years or cycles | costs | LFP battery: low 8, high 15 (placeholder); earlier of the two |
| `catalogue.life_cable` | all | 30.0 | years | costs | Cables: low 25, high 40 (placeholder) |
| `catalogue.life_genset` | all | 20000.0 | operating hours | costs | Diesel generator: low 15000, high 30000 (placeholder) |
| `catalogue.life_inverter` | all | 10.0 | years | costs | Inverters: low 8, high 15 (placeholder) |
| `catalogue.life_meter` | all | 10.0 | years | costs | Meters: low 8, high 15 (placeholder) |
| `catalogue.life_poles` | all | 25.0 | years | costs | Poles: low 15, high 40 (placeholder); wood lower |
| `catalogue.life_pv` | all | 25.0 | years | costs | PV modules: low 20, high 30 (placeholder) |
| `catalogue.life_shs` | all | 5.0 | years | costs | Solar home system kit: low 3, high 8 (placeholder); battery sets the life |
| `catalogue.meter_3ph` | all | 250.0 | USD/each | costs | Prepaid meter three-phase: low 150, high 400 (placeholder) |
| `catalogue.meter_anchor` | all | 700.0 | USD/each | costs | Anchor meter with CTs: low 400, high 1200 (placeholder) |
| `catalogue.meter_box_outside` | all | 30.0 | USD/each | costs | Outside individual prepaid meter box: low 15, high 60 (placeholder); one a meter, outside the dwelling and reachable from the public road; allowance not a supp… |
| `catalogue.mode` | all | revised_recalibrated |  | costs | 06's sourced central values and 06's own low and high, with the re-solved factor 0.168005, uncalibrated at 1, or v5's placeholders and bands at 0.147 |
| `catalogue.monitoring` | all | 5000.0 | USD/site | costs | Monitoring and remote control: low 2000, high 10000 (placeholder) |
| `catalogue.mv_line` | all | 15000.0 | USD/km | costs | MV overhead line: low 8000, high 25000 (placeholder); not used by block 7 since v2: the MV option prices its line on the grid-extension rows |
| `catalogue.mv_recloser` | all | 15000.0 | USD/each | costs | MV recloser (feeder protection at the power house): low 8000, high 25000 (placeholder); MV option: one per MV feeder |
| `catalogue.new_substation_hv_mv` | all | 2230000.0 | USD/each | costs | New HV/MV substation to tap an HV corridor: low 1e+06, high 4e+06 (placeholder); added in v3: block 9's HV corridor sensitivity; low and high are placeholders |
| `catalogue.om_battery` | all | 2.0 | % of battery capex/yr | costs | Battery maintenance: low 1, high 3 (placeholder) |
| `catalogue.om_genset` | all | 1.0 | USD/operating hour | costs | Generator maintenance: low 0.5, high 2 (placeholder) |
| `catalogue.om_network` | all | 2.0 | % of network capex/yr | costs | Network maintenance: low 1, high 3 (placeholder) |
| `catalogue.om_pv` | all | 1.0 | % of PV capex/yr | costs | PV maintenance: low 0.5, high 1.5 (placeholder) |
| `catalogue.pole_concrete_9m` | all | 280.0 | USD/each | costs | Concrete pole 9 m: low 150, high 450 (placeholder) |
| `catalogue.pole_hardware` | all | 40.0 | USD/pole | costs | Pole hardware and insulators: low 20, high 70 (placeholder) |
| `catalogue.port_handling` | all | 40.0 | USD/tonne | costs | Port handling and clearing: low 20, high 80 (placeholder); charged once at the port of entry |
| `catalogue.powerhouse` | all | 250.0 | USD/m2 | costs | Power house building: low 150, high 400 (placeholder) |
| `catalogue.pv_dc_bos` | all | 0.05 | USD/Wp | costs | DC cabling and combiner boxes: low 0.03, high 0.08 (placeholder) |
| `catalogue.pv_mounting` | all | 0.12 | USD/Wp | costs | PV mounting structure: low 0.08, high 0.18 (placeholder); ground-mounted |
| `catalogue.rcd_feeder` | all | 150.0 | USD/each | costs | RCD or relay on a feeder that fails the islanded protection screen: low 50, high 500 (placeholder); one a failed feeder; allowance not a supplier quote |
| `catalogue.shs_kit_200` | all | 900.0 | USD/kit | costs | Solar home system kit 200 W (fridge-capable) cash retail: low 600, high 1400 (placeholder) |
| `catalogue.spare_parts` | all | 2.0 | % of hardware | costs | Spare parts: low 1, high 4 (placeholder) |
| `catalogue.step_up_transformer` | all | 100.0 | USD/kVA | costs | Step-up transformer at the power house (LV to MV) with its MV switchgear: low 60, high 150 (placeholder); MV option; the SWER isolating transformer on the same… |
| `catalogue.switch_sectionaliser` | all | 600.0 | USD/each | costs | Sectionalising switch: low 300, high 1200 (placeholder) |
| `catalogue.transformer` | all | 80.0 | USD/kVA | costs | Distribution transformer: low 50, high 120 (placeholder); MV option only |
| `catalogue.transformer_1ph_10kva` | all | 2200.0 | USD/each | costs | Single-phase pole transformer 10 kVA installed (one or two fuse cutouts; surge arrester; earthing; 230 V LV fuse board): low 1500, high 3100 (placeholder); add… |
| `catalogue.transformer_1ph_16kva` | all | 2600.0 | USD/each | costs | Single-phase pole transformer 16 kVA installed (one or two fuse cutouts; surge arrester; earthing; 230 V LV fuse board): low 1800, high 3600 (placeholder); add… |
| `catalogue.transformer_1ph_5kva` | all | 1800.0 | USD/each | costs | Single-phase pole transformer 5 kVA installed (one or two fuse cutouts; surge arrester; earthing; 230 V LV fuse board): low 1200, high 2600 (placeholder); adde… |
| `catalogue.transformer_3ph_10kva` | all | 3300.0 | USD/each | costs | Three-phase pole transformer 10 kVA installed (three fuse cutouts; surge arresters; earthing; LV board): low 2200, high 4600 (placeholder); added in v5: the sm… |
| `catalogue.transformer_3ph_16kva` | all | 3800.0 | USD/each | costs | Three-phase pole transformer 16 kVA installed (three fuse cutouts; surge arresters; earthing; LV board): low 2500, high 5200 (placeholder); added in v5; centra… |
| `catalogue.transformer_fixed` | all | 2500.0 | USD/each | costs | Pole-mounted transformer fixed cost (structure; fuse cutouts; surge arresters; earthing; LV board): low 1500, high 4000 (placeholder); MV option: one per trans… |
| `catalogue.transport_minimum` | all | 2500.0 | USD/site | costs | Transport minimum: low 1000, high 5000 (placeholder) |
| `catalogue.transport_opex` | all | 150.0 | USD/month | costs | Operating transport: low 50, high 300 (placeholder) |
| `catalogue.transport_rate` | all | 0.15 | USD/tonne-km | costs | Transport: low 0.08, high 0.3 (placeholder); needs component weights |
| `catalogue.transport_share` | all | 6.9803 | % of hardware | costs | Transport of equipment to site: low 3, high 12 (sourced); added in v1: the placeholder share until tonnage along the AfTS-Db route prices it |
| `catalogue.trenching` | all | 10.0 | USD/m | costs | Trenching and backfill: low 5, high 20 (placeholder); by surface type later |
| `catalogue.wind_small` | all | 3500.0 | USD/kW | costs | Small wind turbine: low 2500, high 5000 (placeholder); only when block 5 flag is on |
| `country.inflation_differential` | KEN | 0 |  | context | placeholder (D): 0, parity with the US dollar, until the IMF WEO April 2026 rows are computed by Mozambique's method |
| `country.inflation_differential` | NGA | 0 |  | context | placeholder (D): 0, parity with the US dollar, until the IMF WEO April 2026 rows are computed by Mozambique's method |
| `country.inflation_differential` | RWA | 0 |  | context | placeholder (D): 0, parity with the US dollar, until the IMF WEO April 2026 rows are computed by Mozambique's method |
| `country.inflation_differential` | TZA | 0 |  | context | placeholder (D): 0, parity with the US dollar, until the IMF WEO April 2026 rows are computed by Mozambique's method |
| `country.inflation_differential` | UGA | 0 |  | context | placeholder (D): 0, parity with the US dollar, until the IMF WEO April 2026 rows are computed by Mozambique's method |
| `country.lv_voltage_tolerance` | MOZ | 0.1 |  | context | 10% at the customer's supply terminals for systems up to 150 kW (category 3, Decreto 93/2021), as the roadmap's network note gives it; the article is not verif… |
| `country.tariff_indexation` | KEN | local_cpi |  | context | placeholder (D): local_cpi, block 9's default; the regulator's indexation rule is to source |
| `country.tariff_indexation` | MOZ | local_cpi |  | context | placeholder (D): local_cpi, block 9's default; ARENE's own indexation rule for mini-grid tariffs is to source |
| `country.tariff_indexation` | NGA | local_cpi |  | context | placeholder (D): local_cpi; NERC's MYTO indexes tariffs to inflation and the exchange rate together, a rule block 9 does not model yet |
| `country.tariff_indexation` | RWA | local_cpi |  | context | placeholder (D): local_cpi, block 9's default; the regulator's indexation rule is to source |
| `country.tariff_indexation` | TZA | local_cpi |  | context | placeholder (D): local_cpi, block 9's default; the regulator's indexation rule is to source |
| `country.tariff_indexation` | UGA | local_cpi |  | context | placeholder (D): local_cpi, block 9's default; the regulator's indexation rule is to source |
| `finance.corporate_tax_rate` | all | 0.3 | share | business | corporate income tax, the country table's where it has one, 30% otherwise (placeholder) |
| `finance.cost_of_debt_real` | all | 0.08 | per year, real | business | hard-currency debt for a mini-grid in the country, real; placeholder until a published country rate is entered |
| `finance.cost_of_equity_real` | all | 0.22 | per year, real | business | equity's required return, real; Dato et al. 2025 put the cost of equity near double the cost of debt in African power; set so the WACC stays near 12%, itself a… |
| `finance.debt_share` | all | 0.6 | share | business | debt in the capital structure, ESMAP 2022's 60/40 structure; placeholder until a published country rate is entered |
| `finance.hedge_cost_points` | all | 0.05 | real rate points a year | business | placeholder (D): 5 points a year on the hard-currency debt rate, unsourced; only with debt_currency hard_hedged |
| `finance.social_rate_real` | all | 0.06 | per year, real | business | public lens: the country's social or sovereign rate, a placeholder until the country table carries it |
| `find_sites.cropland_radius_km` | all | 2.0 | km | portfolio | placeholder (D): cropland counted around the point |
| `find_sites.investor_min_buildings` | all | 300 | buildings | portfolio | placeholder (D): larger settlements, for the investor preset |
| `find_sites.investor_min_density` | all | 100.0 | buildings per km2 | portfolio | placeholder (D): denser settlements, for the investor preset |
| `find_sites.lit_share_max` | all | 0.5 | share | portfolio | placeholder (D): most buildings unlit in HREA's last year (2020). A building counts as lit at a lightscore of 0.5, the midpoint of HREA's scale, a design choice |
| `find_sites.max_buildings` | all | 2000 | buildings | portfolio | placeholder (D): the tool's batch filter; also a stand-in for rural, since the settlement release has no rural flag |
| `find_sites.max_flood_share` | all | 0.5 | share | portfolio | placeholder (D): under half of the outline in the 100-year flood zone |
| `find_sites.max_protected_share` | all | 0.0 | share | portfolio | placeholder (D): no part of the outline in a protected area (OpenStreetMap's) |
| `find_sites.max_road_km` | all | 2.0 | km | portfolio | placeholder (D): near a road, for the investor preset |
| `find_sites.min_buildings` | all | 100 | buildings | portfolio | placeholder (D): the tool's batch filter, 100 to 2,000 buildings |
| `find_sites.min_cropland_near_water` | all | 0.2 | share | portfolio | placeholder (D): a fifth of the land within the cropland radius is cropland, with a river that flows all year within the water radius |
| `find_sites.min_density` | all | 50.0 | buildings per km2 | portfolio | placeholder (D): buildings per km2 of outline |
| `find_sites.min_hv_km` | all | 10.0 | km | portfolio | placeholder (D): from the nearest high-voltage line |
| `find_sites.min_mv_km` | all | 5.0 | km | portfolio | placeholder (D): the tool's grid rule and its batch filter (5 km), read against mapped and predicted medium-voltage lines, the nearer counting |
| `find_sites.min_substation_km` | all | 15.0 | km | portfolio | placeholder (D): from the nearest substation |
| `find_sites.radiance_max` | all | 0.0 | nW/cm2/sr | portfolio | placeholder (D): a settlement reads dark when no pixel of the latest annual night-light composite over its outline is above this. The composite misses most vil… |
| `find_sites.served_share_max` | all | 0.1 | share | portfolio | placeholder (D): under 10% of buildings lit with a mapped power line within 100 m, the tool's served rule |
| `find_sites.services_radius_km` | all | 5.0 | km | portfolio | placeholder (D): health posts and schools counted |
| `find_sites.water_radius_km` | all | 2.0 | km | portfolio | placeholder (D): a river that flows all year, within |
| `find_sites.weight` | all | 1.0 |  | portfolio | placeholder (D): equal weights for the ranking's terms |
| `mgpy.generator_min_output` | all | 0.3 | share | supply | the MILP's minimum generator loading, MicroGridsPy 2.1's example value, placeholder |
| `mgpy.generator_pgen` | all | 0.01 | share | supply | the MILP's no-load cost as a share of the full-load cost, MicroGridsPy 2.1's example value, placeholder |
| `mgpy.inverter_unmet_share` | all | 0.001 | share of the final year's demand | supply | the unmet load the inverter-charger check's re-dispatch, capped at the rating, may add before the rating is raised: 0.1% of the final year's demand, placeholde… |
| `mgpy.safety_limit_s` | all | 7200.0 | s | supply | a safety stop, not a stopping rule: each solve stops when it converges, and a step still solving after this long fails, naming the limit, with no answer kept;… |
| `mgpy.step_duration_years` | all | 5 | years | supply | the capacity-expansion step (MicroGridsPy's multi-year capacity expansion): the system is sized at the start of each step for the years it covers, and may only… |
| `productive_v2.criteria.agro_input_shop.cropland` | all | ramp on cropland_share_5km from 0.05 to 0.3; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Agro-input shop; quality ASSUMPTION |
| `productive_v2.criteria.agro_input_shop.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Agro-input shop; quality ASSUMPTION |
| `productive_v2.criteria.agro_input_shop.households` | all | ramp on households from 150 to 600; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Agro-input shop; quality ASSUMPTION |
| `productive_v2.criteria.agro_input_shop.market_room` | all | ramp on room_share.agro_input_shop from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Agro-input shop; quality ASSUMPTION |
| `productive_v2.criteria.agro_input_shop.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Agro-input shop; quality ASSUMPTION |
| `productive_v2.criteria.agro_input_shop.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Agro-input shop; quality ASSUMPTION |
| `productive_v2.criteria.archetype.fishing.landing` | all | flag on landing_tag: true:1;false:0; weight 0.5; unknown scores 0 | score rule | productive | a strength criterion of the fishing archetype; quality ASSUMPTION |
| `productive_v2.criteria.archetype.fishing.market` | all | decay on tt_50k_h, half at 3 (2 to 5); weight 1; unknown scores 0.5 | score rule | productive | a strength criterion of the fishing archetype; quality ASSUMPTION |
| `productive_v2.criteria.archetype.fishing.shore` | all | ramp on shore_building_share from 0 to 0.5 (0.3 to 0.7); weight 1; unknown scores 0.5 | score rule | productive | a strength criterion of the fishing archetype; quality ASSUMPTION |
| `productive_v2.criteria.archetype.fishing.size` | all | ramp on fishing_vessels from 0 to 27 (10 to 60); weight 1; unknown scores 0.5 | score rule | productive | a strength criterion of the fishing archetype; quality ASSUMPTION |
| `productive_v2.criteria.archetype.fishing.water` | all | decay on fishable_water_km, half at 0.5 (0.25 to 1); weight 1; unknown scores 0.5 | score rule | productive | a strength criterion of the fishing archetype; quality ASSUMPTION |
| `productive_v2.criteria.bakery.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Bakery oven; quality ASSUMPTION |
| `productive_v2.criteria.bakery.households` | all | ramp on households from 300 to 1000; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Bakery oven; quality ASSUMPTION |
| `productive_v2.criteria.bakery.market_room` | all | ramp on room_share.bakery from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Bakery oven; quality ASSUMPTION |
| `productive_v2.criteria.bakery.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Bakery oven; quality ASSUMPTION |
| `productive_v2.criteria.bakery.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Bakery oven; quality ASSUMPTION |
| `productive_v2.criteria.bar_restaurant.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Bar or restaurant; quality ASSUMPTION |
| `productive_v2.criteria.bar_restaurant.households` | all | ramp on households from 100 to 400; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Bar or restaurant; quality ASSUMPTION |
| `productive_v2.criteria.bar_restaurant.market_room` | all | ramp on room_share.bar_restaurant from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Bar or restaurant; quality ASSUMPTION |
| `productive_v2.criteria.bar_restaurant.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Bar or restaurant; quality ASSUMPTION |
| `productive_v2.criteria.bar_restaurant.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Bar or restaurant; quality ASSUMPTION |
| `productive_v2.criteria.barber.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Barber; quality ASSUMPTION |
| `productive_v2.criteria.barber.households` | all | ramp on households from 100 to 400; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Barber; quality ASSUMPTION |
| `productive_v2.criteria.barber.market_room` | all | ramp on room_share.barber from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Barber; quality ASSUMPTION |
| `productive_v2.criteria.barber.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Barber; quality ASSUMPTION |
| `productive_v2.criteria.barber.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Barber; quality ASSUMPTION |
| `productive_v2.criteria.brick_press.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Brick press (electric); quality ASSUMPTION |
| `productive_v2.criteria.brick_press.households` | all | ramp on households from 300 to 1000; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Brick press (electric); quality ASSUMPTION |
| `productive_v2.criteria.brick_press.market_room` | all | ramp on room_share.brick_press from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Brick press (electric); quality ASSUMPTION |
| `productive_v2.criteria.brick_press.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Brick press (electric); quality ASSUMPTION |
| `productive_v2.criteria.brick_press.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Brick press (electric); quality ASSUMPTION |
| `productive_v2.criteria.carpentry.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Carpentry workshop; quality ASSUMPTION |
| `productive_v2.criteria.carpentry.market_room` | all | ramp on room_share.carpentry from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Carpentry workshop; quality ASSUMPTION |
| `productive_v2.criteria.carpentry.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Carpentry workshop; quality ASSUMPTION |
| `productive_v2.criteria.cassava_grater.cropland` | all | ramp on cropland_share_3km from 0.05 to 0.3; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Cassava grater; quality ASSUMPTION |
| `productive_v2.criteria.cassava_grater.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Cassava grater; quality ASSUMPTION |
| `productive_v2.criteria.cassava_grater.staple` | all | ramp on cassava_processed_t from 75 (40 to 150) to 300 (160 to 600); weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Cassava grater; quality ASSUMPTION |
| `productive_v2.criteria.chest_freezer.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Chest freezer (fish, drinks); quality ASSUMPTION |
| `productive_v2.criteria.chest_freezer.households` | all | ramp on households from 100 to 400; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Chest freezer (fish, drinks); quality ASSUMPTION |
| `productive_v2.criteria.chest_freezer.market_room` | all | ramp on room_share.chest_freezer from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Chest freezer (fish, drinks); quality ASSUMPTION |
| `productive_v2.criteria.chest_freezer.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Chest freezer (fish, drinks); quality ASSUMPTION |
| `productive_v2.criteria.chest_freezer.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Chest freezer (fish, drinks); quality ASSUMPTION |
| `productive_v2.criteria.cinema_tv.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Cinema or TV hall; quality ASSUMPTION |
| `productive_v2.criteria.cinema_tv.households` | all | ramp on households from 150 to 600; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Cinema or TV hall; quality ASSUMPTION |
| `productive_v2.criteria.cinema_tv.market_room` | all | ramp on room_share.cinema_tv from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Cinema or TV hall; quality ASSUMPTION |
| `productive_v2.criteria.cinema_tv.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Cinema or TV hall; quality ASSUMPTION |
| `productive_v2.criteria.cinema_tv.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Cinema or TV hall; quality ASSUMPTION |
| `productive_v2.criteria.cold_room.fishable_water` | all | decay on fishable_water_km, half at 1 (0.5 to 2); gate max 5; weight 2; unknown scores 0.5 and fails the gate | score rule | productive | a resource criterion of Cold room (walk-in); quality ASSUMPTION |
| `productive_v2.criteria.cold_room.households` | all | ramp on households from 100 to 500; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Cold room (walk-in); quality ASSUMPTION |
| `productive_v2.criteria.cold_room.landing_evidence` | all | flag on landing_evidence: true:1;false:0.5; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Cold room (walk-in); quality ASSUMPTION |
| `productive_v2.criteria.cold_room.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Cold room (walk-in); quality ASSUMPTION |
| `productive_v2.criteria.egg_incubator.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Egg incubator; quality ASSUMPTION |
| `productive_v2.criteria.egg_incubator.households` | all | ramp on households from 100 to 400; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Egg incubator; quality ASSUMPTION |
| `productive_v2.criteria.egg_incubator.market_room` | all | ramp on room_share.egg_incubator from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Egg incubator; quality ASSUMPTION |
| `productive_v2.criteria.egg_incubator.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Egg incubator; quality ASSUMPTION |
| `productive_v2.criteria.egg_incubator.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Egg incubator; quality ASSUMPTION |
| `productive_v2.criteria.feed_mill.households` | all | ramp on households from 300 to 1000; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Feed mill; quality ASSUMPTION |
| `productive_v2.criteria.feed_mill.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Feed mill; quality ASSUMPTION |
| `productive_v2.criteria.feed_mill.staple` | all | ramp on maize_processed_t from 60 (30 to 120) to 240 (120 to 480); gate min 60 (30 to 120); weight 1; unknown scores 0.5 and fails the gate | score rule | productive | a resource criterion of Feed mill; quality ASSUMPTION |
| `productive_v2.criteria.feed_mill.town_20k` | all | decay on tt_20k_h, half at 3 (1.5 to 5); weight 1; unknown scores 0.5 | score rule | productive | a market criterion of Feed mill; quality ASSUMPTION |
| `productive_v2.criteria.fish_dryer.fishable_water` | all | decay on fishable_water_km, half at 1 (0.5 to 2); gate max 5; weight 2; unknown scores 0.5 and fails the gate | score rule | productive | a resource criterion of Electric fish dryer; quality ASSUMPTION |
| `productive_v2.criteria.fish_dryer.households` | all | ramp on households from 100 to 500; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Electric fish dryer; quality ASSUMPTION |
| `productive_v2.criteria.fish_dryer.landing_evidence` | all | flag on landing_evidence: true:1;false:0.5; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Electric fish dryer; quality ASSUMPTION |
| `productive_v2.criteria.fish_dryer.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Electric fish dryer; quality ASSUMPTION |
| `productive_v2.criteria.grain_dryer.cropland` | all | ramp on cropland_share_3km from 0.05 to 0.3; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Grain or crop dryer; quality ASSUMPTION |
| `productive_v2.criteria.grain_dryer.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Grain or crop dryer; quality ASSUMPTION |
| `productive_v2.criteria.grain_dryer.staple` | all | ramp on cereal_processed_t from 30 (15 to 60) to 120 (60 to 240); weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Grain or crop dryer; quality ASSUMPTION |
| `productive_v2.criteria.guest_house.attraction` | all | ramp on attraction_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Guest house; quality ASSUMPTION |
| `productive_v2.criteria.guest_house.households` | all | ramp on households from 300 to 1000; weight 0.5; unknown scores 0.5 | score rule | productive | a demand criterion of Guest house; quality ASSUMPTION |
| `productive_v2.criteria.guest_house.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Guest house; quality ASSUMPTION |
| `productive_v2.criteria.guest_house.through_traffic` | all | ramp on road_class_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a market criterion of Guest house; quality ASSUMPTION |
| `productive_v2.criteria.hair_salon.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Hair salon; quality ASSUMPTION |
| `productive_v2.criteria.hair_salon.households` | all | ramp on households from 100 to 400; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Hair salon; quality ASSUMPTION |
| `productive_v2.criteria.hair_salon.market_room` | all | ramp on room_share.hair_salon from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Hair salon; quality ASSUMPTION |
| `productive_v2.criteria.hair_salon.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Hair salon; quality ASSUMPTION |
| `productive_v2.criteria.hair_salon.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Hair salon; quality ASSUMPTION |
| `productive_v2.criteria.hammer_mill.cropland` | all | ramp on cropland_share_3km from 0.05 to 0.3; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Hammer mill (maize, sorghum); quality ASSUMPTION |
| `productive_v2.criteria.hammer_mill.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Hammer mill (maize, sorghum); quality ASSUMPTION |
| `productive_v2.criteria.ice_maker.fishable_water` | all | decay on fishable_water_km, half at 1 (0.5 to 2); gate max 5; weight 2; unknown scores 0.5 and fails the gate | score rule | productive | a resource criterion of Ice maker; quality ASSUMPTION |
| `productive_v2.criteria.ice_maker.households` | all | ramp on households from 100 to 500; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Ice maker; quality ASSUMPTION |
| `productive_v2.criteria.ice_maker.landing_evidence` | all | flag on landing_evidence: true:1;false:0.5; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Ice maker; quality ASSUMPTION |
| `productive_v2.criteria.ice_maker.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Ice maker; quality ASSUMPTION |
| `productive_v2.criteria.irrigation_pump.cropland_at_water` | all | ramp on cropland_share_near_water from 0.1 to 0.4; gate min 0.1; weight 1; unknown scores 0.5 and fails the gate | score rule | productive | a resource criterion of Irrigation pump; quality ASSUMPTION |
| `productive_v2.criteria.irrigation_pump.households` | all | ramp on households from 50 to 200; weight 0.5; unknown scores 0.5 | score rule | productive | a demand criterion of Irrigation pump; quality ASSUMPTION |
| `productive_v2.criteria.irrigation_pump.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Irrigation pump; quality ASSUMPTION |
| `productive_v2.criteria.milk_chiller.economic_mass` | all | ramp on mass_cdef_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Milk chiller or bulk cooler; quality ASSUMPTION |
| `productive_v2.criteria.milk_chiller.households` | all | ramp on households from 100 to 300; weight 0.5; unknown scores 0.5 | score rule | productive | a demand criterion of Milk chiller or bulk cooler; quality ASSUMPTION |
| `productive_v2.criteria.milk_chiller.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Milk chiller or bulk cooler; quality ASSUMPTION |
| `productive_v2.criteria.milk_chiller.town_50k` | all | decay on tt_50k_h, half at 2 (1.5 to 3); gate max 4; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a market criterion of Milk chiller or bulk cooler; quality ASSUMPTION |
| `productive_v2.criteria.mobile_money.coverage` | all | ramp on coverage_score from 0 to 1; gate min 0.8; weight 1; unknown scores 0.8 and passes the gate | score rule | productive | a resource criterion of Mobile-money agent; quality ASSUMPTION |
| `productive_v2.criteria.mobile_money.market_room` | all | ramp on room_share.mobile_money from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Mobile-money agent; quality ASSUMPTION |
| `productive_v2.criteria.mobile_money.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Mobile-money agent; quality ASSUMPTION |
| `productive_v2.criteria.oil_expeller.economic_mass` | all | ramp on mass_cdef_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Oil expeller; quality ASSUMPTION |
| `productive_v2.criteria.oil_expeller.households` | all | ramp on households from 100 to 300; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Oil expeller; quality ASSUMPTION |
| `productive_v2.criteria.oil_expeller.oilseed` | all | ramp on oilseed_processed_t from 60 (30 to 120) to 240 (120 to 480); gate min 60 (30 to 120); weight 1; unknown scores 0.5 and fails the gate | score rule | productive | a resource criterion of Oil expeller; quality ASSUMPTION |
| `productive_v2.criteria.oil_expeller.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Oil expeller; quality ASSUMPTION |
| `productive_v2.criteria.phone_charging.coverage` | all | ramp on coverage_score from 0 to 1; gate min 0.4; weight 1; unknown scores 0.8 and passes the gate | score rule | productive | a resource criterion of Phone charging; quality ASSUMPTION |
| `productive_v2.criteria.phone_charging.market_room` | all | ramp on room_share.phone_charging from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Phone charging; quality ASSUMPTION |
| `productive_v2.criteria.phone_charging.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Phone charging; quality ASSUMPTION |
| `productive_v2.criteria.poultry_brooder.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Poultry brooder; quality ASSUMPTION |
| `productive_v2.criteria.poultry_brooder.households` | all | ramp on households from 100 to 400; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Poultry brooder; quality ASSUMPTION |
| `productive_v2.criteria.poultry_brooder.market_room` | all | ramp on room_share.poultry_brooder from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Poultry brooder; quality ASSUMPTION |
| `productive_v2.criteria.poultry_brooder.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Poultry brooder; quality ASSUMPTION |
| `productive_v2.criteria.poultry_brooder.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Poultry brooder; quality ASSUMPTION |
| `productive_v2.criteria.rice_huller.cropland` | all | ramp on cropland_share_3km from 0.05 to 0.3; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Rice huller; quality ASSUMPTION |
| `productive_v2.criteria.rice_huller.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Rice huller; quality ASSUMPTION |
| `productive_v2.criteria.rice_huller.staple` | all | ramp on rice_processed_t from 30 (15 to 60) to 120 (60 to 240); weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Rice huller; quality ASSUMPTION |
| `productive_v2.criteria.sawmill.forest_licence` | all | flag on forest_licence: true:1;false:0; weight 1; unknown scores 0 | score rule | productive | a resource criterion of Sawmill; quality ASSUMPTION |
| `productive_v2.criteria.sawmill.households` | all | ramp on households from 150 to 600; weight 0.5; unknown scores 0.5 | score rule | productive | a demand criterion of Sawmill; quality ASSUMPTION |
| `productive_v2.criteria.sawmill.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Sawmill; quality ASSUMPTION |
| `productive_v2.criteria.sawmill.timber_buyers` | all | decay on timber_buyers_km, half at 25 (10 to 50); weight 0.5; unknown scores 0 | score rule | productive | a market criterion of Sawmill; quality ASSUMPTION |
| `productive_v2.criteria.sawmill.town_20k` | all | decay on tt_20k_h, half at 3 (2 to 5); weight 1; unknown scores 0.5 | score rule | productive | a market criterion of Sawmill; quality ASSUMPTION |
| `productive_v2.criteria.sawmill.truck_road` | all | ramp on road_access_score from 0 to 1; gate min 0.7 (0.3 to 1); weight 1; unknown scores 0.5 and fails the gate | score rule | productive | a constraint criterion of Sawmill; quality ASSUMPTION |
| `productive_v2.criteria.shop.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Shop (fridge, lighting); quality ASSUMPTION |
| `productive_v2.criteria.shop.households` | all | ramp on households from 100 to 400; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Shop (fridge, lighting); quality ASSUMPTION |
| `productive_v2.criteria.shop.market_room` | all | ramp on room_share.shop from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Shop (fridge, lighting); quality ASSUMPTION |
| `productive_v2.criteria.shop.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Shop (fridge, lighting); quality ASSUMPTION |
| `productive_v2.criteria.shop.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Shop (fridge, lighting); quality ASSUMPTION |
| `productive_v2.criteria.soap_making.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Soap making; quality ASSUMPTION |
| `productive_v2.criteria.soap_making.households` | all | ramp on households from 300 to 1000; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Soap making; quality ASSUMPTION |
| `productive_v2.criteria.soap_making.market_room` | all | ramp on room_share.soap_making from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Soap making; quality ASSUMPTION |
| `productive_v2.criteria.soap_making.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Soap making; quality ASSUMPTION |
| `productive_v2.criteria.soap_making.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Soap making; quality ASSUMPTION |
| `productive_v2.criteria.tailoring.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Tailoring; quality ASSUMPTION |
| `productive_v2.criteria.tailoring.households` | all | ramp on households from 100 to 400; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Tailoring; quality ASSUMPTION |
| `productive_v2.criteria.tailoring.market_room` | all | ramp on room_share.tailoring from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Tailoring; quality ASSUMPTION |
| `productive_v2.criteria.tailoring.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Tailoring; quality ASSUMPTION |
| `productive_v2.criteria.tailoring.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Tailoring; quality ASSUMPTION |
| `productive_v2.criteria.thresher_sheller.cropland` | all | ramp on cropland_share_3km from 0.05 to 0.3; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Thresher or sheller; quality ASSUMPTION |
| `productive_v2.criteria.thresher_sheller.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Thresher or sheller; quality ASSUMPTION |
| `productive_v2.criteria.thresher_sheller.staple` | all | ramp on maize_processed_t from 30 (15 to 60) to 120 (60 to 240); weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Thresher or sheller; quality ASSUMPTION |
| `productive_v2.criteria.water_kiosk.households` | all | ramp on households from 150 to 500; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Water kiosk; quality ASSUMPTION |
| `productive_v2.criteria.water_kiosk.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Water kiosk; quality ASSUMPTION |
| `productive_v2.criteria.water_kiosk.water_need` | all | ramp on water_point_distance_m from 250 to 1000; gate min 500 (250 to 750); weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a resource criterion of Water kiosk; quality ASSUMPTION |
| `productive_v2.criteria.welding.economic_mass` | all | ramp on mass_ghijklm_25km from p50 to p95; weight 0.1; unknown scores 0 | score rule | productive | a market criterion of Welding and metalwork; quality ASSUMPTION |
| `productive_v2.criteria.welding.households` | all | ramp on households from 150 to 600; weight 0.75; unknown scores 0.5 | score rule | productive | a demand criterion of Welding and metalwork; quality ASSUMPTION |
| `productive_v2.criteria.welding.market_room` | all | ramp on room_share.welding from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a demand criterion of Welding and metalwork; quality ASSUMPTION |
| `productive_v2.criteria.welding.protected` | all | flag on protected_share: scores 1 when known; gate max 0.99; weight 1; unknown scores 0.5 and passes the gate | score rule | productive | a constraint criterion of Welding and metalwork; quality ASSUMPTION |
| `productive_v2.criteria.welding.road_access` | all | ramp on road_access_score from 0 to 1; weight 1; unknown scores 0.5 | score rule | productive | a resource criterion of Welding and metalwork; quality ASSUMPTION |
| `productive_v2.weights.hospitality.central.demand` | all | 0.3 | share of the score | productive | the demand part's weight in the suitability score of a hospitality activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.hospitality.central.market` | all | 0.5 | share of the score | productive | the market part's weight in the suitability score of a hospitality activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.hospitality.central.resource` | all | 0.2 | share of the score | productive | the resource part's weight in the suitability score of a hospitality activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.hospitality.high_market.demand` | all | 0.2 | share of the score | productive | the demand part's weight in the suitability score of a hospitality activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.hospitality.high_market.market` | all | 0.6 | share of the score | productive | the market part's weight in the suitability score of a hospitality activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.hospitality.high_market.resource` | all | 0.2 | share of the score | productive | the resource part's weight in the suitability score of a hospitality activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.hospitality.low_market.demand` | all | 0.4 | share of the score | productive | the demand part's weight in the suitability score of a hospitality activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.hospitality.low_market.market` | all | 0.4 | share of the score | productive | the market part's weight in the suitability score of a hospitality activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.hospitality.low_market.resource` | all | 0.2 | share of the score | productive | the resource part's weight in the suitability score of a hospitality activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.central.demand` | all | 0.7 | share of the score | productive | the demand part's weight in the suitability score of a local activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.central.market` | all | 0.2 | share of the score | productive | the market part's weight in the suitability score of a local activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.central.resource` | all | 0.1 | share of the score | productive | the resource part's weight in the suitability score of a local activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.high_market.demand` | all | 0.6 | share of the score | productive | the demand part's weight in the suitability score of a local activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.high_market.market` | all | 0.3 | share of the score | productive | the market part's weight in the suitability score of a local activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.high_market.resource` | all | 0.1 | share of the score | productive | the resource part's weight in the suitability score of a local activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.low_market.demand` | all | 0.8 | share of the score | productive | the demand part's weight in the suitability score of a local activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.low_market.market` | all | 0.1 | share of the score | productive | the market part's weight in the suitability score of a local activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.local.low_market.resource` | all | 0.1 | share of the score | productive | the resource part's weight in the suitability score of a local activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.central.demand` | all | 0.2 | share of the score | productive | the demand part's weight in the suitability score of a surplus activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.central.market` | all | 0.35 | share of the score | productive | the market part's weight in the suitability score of a surplus activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.central.resource` | all | 0.45 | share of the score | productive | the resource part's weight in the suitability score of a surplus activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.high_market.demand` | all | 0.1 | share of the score | productive | the demand part's weight in the suitability score of a surplus activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.high_market.market` | all | 0.45 | share of the score | productive | the market part's weight in the suitability score of a surplus activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.high_market.resource` | all | 0.45 | share of the score | productive | the resource part's weight in the suitability score of a surplus activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.low_market.demand` | all | 0.3 | share of the score | productive | the demand part's weight in the suitability score of a surplus activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.low_market.market` | all | 0.25 | share of the score | productive | the market part's weight in the suitability score of a surplus activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.surplus.low_market.resource` | all | 0.45 | share of the score | productive | the resource part's weight in the suitability score of a surplus activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.central.demand` | all | 0.6 | share of the score | productive | the demand part's weight in the suitability score of a village activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.central.market` | all | 0.1 | share of the score | productive | the market part's weight in the suitability score of a village activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.central.resource` | all | 0.3 | share of the score | productive | the resource part's weight in the suitability score of a village activity, in the central set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.high_market.demand` | all | 0.5 | share of the score | productive | the demand part's weight in the suitability score of a village activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.high_market.market` | all | 0.2 | share of the score | productive | the market part's weight in the suitability score of a village activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.high_market.resource` | all | 0.3 | share of the score | productive | the resource part's weight in the suitability score of a village activity, in the high_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.low_market.demand` | all | 0.7 | share of the score | productive | the demand part's weight in the suitability score of a village activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.low_market.market` | all | 0.0 | share of the score | productive | the market part's weight in the suitability score of a village activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `productive_v2.weights.village.low_market.resource` | all | 0.3 | share of the score | productive | the resource part's weight in the suitability score of a village activity, in the low_market set (the three parts add up to 1); quality ASSUMPTION |
| `row11.combined_correlation` | all | 0.0 | correlation | supply | the correlation between each pair of the persistent components; placeholder: 0 is the zero-covariance assumption a root-sum-square needs |
| `row11.combined_loss_share` | all | 0.02 | share of the mean | supply | the system loss's uncertainty, one sigma; placeholder; no source yet |
| `row11.combined_model_share` | all | 0.02 | share of the mean | supply | the PV model's uncertainty, one sigma; placeholder; no source yet |
| `row11.combined_satellite_share` | all | 0.05 | share of the mean | supply | the satellite irradiance's uncertainty, one sigma; placeholder; no source yet |
| `row11.interannual_lag1_correlation` | all | 0.0 | correlation | supply | the lag-1 correlation of annual yields, rho_k = rho_1^k; placeholder: 0, independent years |
| `row11.morris_levels` | all | 4 | levels | business | the grid's levels p (even), steps of p / (2 (p - 1)) in normalised units; placeholder, a D control of the study |
| `row11.morris_max_points` | all | 2000 | rescores | business | the screen's point budget: past it the screen stops incomplete with its ledger; placeholder, a D control |
| `row11.morris_resamples` | all | 200 | resamples | business | the trajectory-cluster resampling diagnostic's resamples, 0 for none; placeholder, a D control with no nominal coverage claim |
| `row11.morris_trajectories` | all | 10 | trajectories | business | the Morris screen's random trajectories, each k + 1 rescores; placeholder, a D control of the study, not a convergence result |
| `row11.range_capex` | all | [0.85, 1.2] | x the design's | business | Capital cost: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, not a probability |
| `row11.range_connections` | all | [0.8, 1.2] | x the design's | business | Connected households: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, not a probability |
| `row11.range_cost_of_debt` | all | [-0.02, 0.02] | added, share a year | business | Cost of debt, real, every tranche: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, not a probabi… |
| `row11.range_demand_kwh` | all | [0.8, 1.2] | x the design's | business | kWh sold: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, not a probability |
| `row11.range_inflation_differential` | all | [0.0, 0.03] | added, share a year | business | Local over USD inflation: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, not a probability |
| `row11.range_opex` | all | [0.8, 1.2] | x the design's | business | Operating cost: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, not a probability |
| `row11.range_payment_rate` | all | [-0.1, 0.05] | added, share | business | Payment rate, households and productive users: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, n… |
| `row11.range_tariff` | all | [0.8, 1.2] | x the design's | business | Household tariff (the other classes in proportion): the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bou… |
| `row11.range_tax_rate` | all | [-0.1, 0.1] | added, share | business | Profit tax rate: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, not a probability |
| `row11.range_wacc` | all | [-0.03, 0.03] | added, share a year | business | WACC, real: the low and high a study varies it between; placeholder, block 9's tornado, its fallback band, a chosen bound, not a probability |
| `ws03.productive_income_feedback` | all | False | on/off | demand | placeholder, 26 Oct 2026, 13:52 Sao Paulo: no observed consumption share or Mozambique causal coefficient |
| `ws07.vat_recoverable_share` | all | 0.0 | share | business | placeholder (D): docs/methods/11-business-model.md, VAT recovery stays 0; the share of block 8's VAT on the capex and the replacements the operator recovers th… |
