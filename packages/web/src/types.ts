import type { TwinFeature } from "./twinEdits";
// Shapes of the API responses. Every number the UI shows is a Value: its tag says whether it was
// measured, derived from a public dataset (proxy) or taken from an assumption table (default).

// reference: another country's or programme's figure, shown for comparison and never applied to a
// site
export type Tag = "measured" | "proxy" | "default" | "user" | "reference";
export type Status = "computed" | "not_yet_computed" | "unavailable";

export interface Band {
  p10: number;
  p50: number;
  p90: number;
}

export interface Value<T = number | string | null> {
  value: T | null;
  unit: string | null;
  tag: Tag | null;
  status: Status;
  sources: string[];
  band: Band | null;
  note: string | null;
}

export interface SiteCard {
  site_id: string;
  aoi_hash: string;
  name: string | null;
  entry_mode: string;
  source_label: string | null;
  country: Value<string>;
  province: Value<string>;
  district: Value<string>;
  district_code_library: Value;
  settlement_class: Value<string>;
  stratum: Value<string>;
  dre_settlement: Value;
  centroid: { lon: number; lat: number };
  area_km2: Value<number>;
  buffer_m: Value<number>;
  working_crs: string;
  as_of_year: Value<number>;
  run_year: number;
  warnings: string[];
  // counted before the run for block 0's guard on buildings; absent on older cards
  buildings?: Value<number>;
}

export interface SiteResponse {
  site: SiteCard;
  geometry: GeoJSON.Geometry;
  warnings: string[];
  run?: { run_id: string; cached: boolean } | null;
}

export interface Config {
  profile: string;
  version: string;
  basemap_style: string;
  satellite: { available: boolean; reason: string; tilejson?: string };
  countries_with_data: string[];
  area_warn_km2: number;
  area_refuse_km2: number;
  blocks: Record<string, string>;
  tiles?: TileLayer[];
  // the release switch (`release.mode`, the same as /api/health's): "granular" until the release,
  // "release" with the protections on; absent on an older server
  view?: "granular" | "release";
}

export interface TileLayer {
  id: string;
  title: string;
  iso3: string;
  url: string;
  layer: string;
  kind: "line" | "circle";
  attribution: string;
}

export interface RunSummary {
  run_id: string;
  site_id: string;
  status: string;
  created_at: string;
  profile: string;
  name: string | null;
  iso3: string | null;
  area_km2: number | null;
  entry_mode: string;
  // a study, or an internal run: smoke, probe or test
  kind?: string;
}

// two runs side by side, /api/compare
export interface CompareRun {
  run_id: string;
  site_id: string;
  name: string | null;
  iso3: string | null;
  status: string;
  created_at: string;
  code_version: string | null;
}

export interface CompareRow {
  group: string;
  label: string;
  unit: string;
  block: string;
  lens: string | null;
  a: number | string | boolean | null;
  b: number | string | boolean | null;
  diff: number | null;
  rel: number | null;
  // the hydro row's line that its cost is provisional
  note?: string;
}

// which solar year a run sized on: PVGIS's service and dataset, tagged measured, or NASA POWER's,
// tagged proxy, by the Study options switch
export interface SolarSource {
  source: "pvgis" | "nasa-power" | null;
  label: string | null;
  version?: string | null;
  dataset?: string | null;
  tag: Tag | null;
}

export interface Comparison {
  a: CompareRun;
  b: CompareRun;
  same_site: boolean;
  same_code: boolean;
  assumption_differences: { key: string; a: unknown; b: unknown }[];
  same_snapshot: boolean;
  snapshot_differences: { dataset_id: string; a: string[]; b: string[] }[];
  // the solar year each run sized on; absent from a server before it
  solar?: { a: SolarSource; b: SolarSource; same: boolean };
  flags: { a: string[]; b: string[] };
  rows: CompareRow[];
}

export interface BlockStatus {
  block: string;
  status: "pending" | "running" | "done" | "failed" | string;
  cache_key: string | null;
  output_sha256: string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_ms: number | null;
  error: string | null;
  // a running detailed sizing's estimated whole time, from recent sizings of sites its size
  expected_ms?: number | null;
}

export interface Offer {
  mode?: "fixed" | "cost_reflective";
  structure?: string;
  tariff_usd_per_kwh: number;
  connection_fee_usd: number;
  wiring_usd: number;
  instalment_months: number;
  upfront_share?: number | null;
  tag?: Tag;
}

export interface Override {
  klass?: string | null;
  subtype?: string | null;
  households?: number | null;
}

export interface RunParams {
  features?: TwinFeature[];
  as_of_year: number | null;
  offer: Offer | null;
  bundles: string[];
  overrides: Record<string, Override>;
  pinned: Record<string, boolean>;
  draws: number;
  seed: number;
  // The user's edits ("<block>.<name>"), pins, anchors, the power house moved or ranked, the lens,
  // the supply settings and the run's mode
  assumptions?: Record<string, unknown>;
  anchors?: unknown[];
  survey?: unknown[];
  pins?: unknown[];
  appliance_financing?: boolean;
  root_point?: [number, number] | null;
  plot_rank?: number | null;
  // block 7's move of the power house to another of block 5's plots
  power_house_move?: Record<string, unknown> | null;
  power_house_tried?: number[];
  // batch mode (block 13): a recommended move applies itself; the web app never sets it
  batch?: boolean;
  lens?: "investor" | "public";
  supply?: Record<string, unknown>;
  mode?: "cost_reflective" | "fixed_offer";
  // the engine that sizes the supply: the preview LP with MicroGridsPy after the verdict, or
  // MicroGridsPy everywhere (the loop re-run on it); absent on a run saved before the design
  supply_engine?: "preview" | "mgpy" | "preview_only";
  // productive use v2 sized into the run: its strong-band candidates and the activities found, the
  // found alone, none, or block 4's own model (off)
  productive_v2?: "on" | "found_only" | "none" | "off";
  // a batch run's loop re-run on MicroGridsPy: the run it came from and both outcomes
  loop_rerun?: Record<string, unknown> | null;
  // a field re-run's desk run
  field_of?: string | null;
}

// the Assumptions drawer
export interface AssumptionRow {
  block: string;
  section: string;
  key: string;
  name: string;
  value: unknown;
  default: unknown;
  unit: string | null;
  tag: string;
  source: string;
  note: string;
  edited: boolean;
  editable: boolean;
  reason: string | null;
  reruns: string;
  // the run's declared graph: the page and subject the input sits under, the steps whose key reads
  // it, every step a change re-runs, in words
  page?: string;
  page_title?: string;
  subject?: string;
  feeds?: string[];
  recomputes?: string[];
  rerun_text?: string;
  // an input chosen from named values
  choices?: { value: string; label: string }[];
  // the server's audit of an assumed value: its status, reference and citation
  source_status?: string | null;
  reference?: { label?: string | null; url?: string | null } | null;
  source_evidence?: { name?: string | null; year?: number | null; url?: string | null } | null;
}

// the run's declared graph (GET /api/graph)
export interface GraphNode {
  id: string;
  title: string;
  page: string | null;
  version: string;
  after: string[];
  soft: string[];
  inputs: string[];
  axes: string[];
  key_upstream: string[];
  key_soft: string[];
  content_key: boolean;
  uses: string[];
  tolerant: boolean;
  note: string;
  tables: string[];
  starts_when_site_fixed: boolean;
}

export interface GraphInput {
  id: string;
  label: string;
  params: string[];
  edits: string[];
  upstream: string[];
  tables: string[];
  lens: boolean;
  read_by: string[];
}

export interface GraphExport {
  nodes: GraphNode[];
  inputs: GraphInput[];
  axes: { id: string; label: string; values: string[]; note: string }[];
  lenses: string[];
  default_lens: string;
  pages: Record<string, string>;
  branch_separator: string;
}

export interface AssumptionSet {
  assumptions: Record<string, unknown>;
  offer: Record<string, unknown> | null;
  supply: Record<string, unknown> | null;
  run: Record<string, unknown>;
  errors: string[];
  lines: number;
}

export interface PriceSource {
  date: string | null;
  label?: string | null;
  source: string;
}

export interface RunStatus {
  user_layer?: { status: "available" | "user layer deleted"; missing_ids: string[] };
  price_sources?: Record<string, PriceSource>;
  run: {
    run_id: string;
    site_id: string;
    run_key: string;
    profile: string;
    code_version: string;
    git_sha: string;
    seed: number;
    params: RunParams;
    status: string;
    created_at: string;
    updated_at: string;
    name: string | null;
    iso3: string | null;
    // block 7 moved the power house: the run that continues this one
    moved_to?: string | null;
  };
  blocks: BlockStatus[];
  // the lenses the run holds: both, as `<step>@<lens>` branches, or the one a run saved before them
  // was run with
  branched?: boolean;
  lenses?: Lens[];
  // the sizing Supply shows under each lens, as `supply/selected` serves it: its stored step, its
  // engine and its state; absent on a server before it
  supply?: Partial<Record<Lens, { source: string | null; engine: "preview" | "detailed"; state: "pending" | "running" | "ready" | "failed" | "unavailable" }>>;
}

export type Lens = "planner" | "investor";

export interface Dataset {
  dataset_id: string;
  version: string;
  mode: string;
  tag: Tag | null;
  uri: string | null;
  checksum: string | null;
  licence: string | null;
  retrieved_at: string | null;
}

// ---------------------------------------------------------------- block 1

export interface Flag {
  key: string;
  label: string;
  state: "yes" | "likely" | "no" | "undetermined" | "not_yet_computed" | string;
  tag: Tag | null;
  evidence: string[];
}

export interface Indicator {
  key: string;
  label: string;
  section: string;
  value: Value;
}

export interface ContextSheet {
  site_id: string;
  aoi_hash: string;
  iso3: string;
  as_of_year: number;
  run_year: number;
  hrea_year: number | null;
  flags: Flag[];
  indicators: Indicator[];
  parameters: Record<string, Value>;
  served_building_ids: string[];
  vintages: {
    dataset: string;
    version: string;
    mode: string;
    note: string | null;
  }[];
  // the relative wealth index's cells under the site and the households' consumption; absent on
  // runs from before it
  wealth?: WealthPanel | null;
}

export interface WealthTile {
  x: number;
  y: number;
  rwi: number | null;
  error: number | null;
  national_rank: number | null;
  cell: string;
  residential_in_tile: number;
  // the kept homesteads whose head is in the cell; absent before homesteads
  homesteads_in_tile?: number;
  site_buildings: number;
}

export interface Consumption {
  quantiles: number[];
  per_person_usd_2017ppp_day: number[];
  household_month_lcu: number[];
  household_month_usd: number[];
  persons_per_household: number;
  // where the survey has no row for the country: its own row of the country table
  persons_source?: string;
  persons_tag?: Tag;
  currency: string;
  price_year: number;
  fx_per_usd: number;
}

export interface WealthPanel {
  tiles: WealthTile[];
  local_spread: {
    cells?: number;
    rwi_min?: number;
    rwi_max?: number;
    rwi_sd_between_cells?: number;
    error_median?: number;
    error_over_spread?: number | null;
  };
  consumption: Consumption;
  rwi_error_band: { median_household_month_usd?: number[]; median_household_month_lcu?: number[] };
  between_share: number;
  national_percentile: number[];
  rural_percentile: number[];
}

// ---------------------------------------------------------------- block 2

export interface TwinSummary {
  buildings: Value<number>;
  households: Value<number>;
  persons: Value<number>;
  lit_share: Value<number>;
  served_buildings: Value<number>;
  sections: Value<number>;
  roof_material: Value;
  by_class: Record<string, number>;
  by_subtype: Record<string, number>;
  // the public facilities the country's official lists place
  official_facilities?: Value<number> | null;
}

/** One official facility list the twin read, and what it placed here. */
export interface OfficialListCount {
  list: string;
  kind: string;
  source: string;
  vintage: string;
  available: boolean;
  near_site: number;
  placed: number;
  no_footprint: number;
  parts: number;
  note: string;
}

export interface Twin {
  site_id: string;
  aoi_hash: string;
  summary: TwinSummary;
  audit: Record<string, number>;
  overrides_applied: number;
  parameters: Record<string, Value>;
  official?: OfficialListCount[];
  household_rule?: HouseholdRule;
  // the served rule's switch and what it left out; absent before it
  served_rule?: ServedRule;
}

/** How block 2 counted households, the user's choice of three. */
export interface HouseholdRule {
  chosen: string;
  used: string;
  label: string;
  chosen_label: string;
  fallback: boolean;
  min_area_m2: number | null;
  counted: number | null;
  ignored: number | null;
  households: number;
  tag: string;
  note: string;
  warning: string | null;
  national: {
    households: number;
    census_households: number;
    ratio: number | null;
    census_basis: string;
    country: string;
  } | null;
  problems: string[];
}

// ---------------------------------------------------------------- block 3

export interface Curve {
  x: number[];
  share: Band[];
  current_x: number;
  current_share: Band;
}

export interface YearRow {
  year: number;
  households: number;
  connected: Band;
  connection_share: Band;
  residential_kwh: Band;
  public_kwh: number;
  peak_kw: Band;
  peak_kw_with_margin_and_losses: Band;
}

export interface DemandBuilding {
  id: string;
  customer_class: string;
  households: number;
  connection_probability: number;
  modal_level_w: number | null;
  kwh_day: number;
  peak_kw: number;
  section: number;
}

export interface EcookingRecord {
  status: "computed" | "not_evaluated";
  case: "epc_stacking" | "full_electric_mixed" | "measured_partial_use" | "menu_events";
  case_basis: string;
  rule: string;
  method: string;
  sources: string[];
  takeup: Value<number>;
  eligible_share: Value<number>;
  template: { shares: number[]; basis: string; note: string };
  overlap: string;
  frozen_cohort: string;
  network: string;
  device: { input_kw: Value<number>; top_service_level_w: number; capability: string };
  benchmarks: { what: string; range: string; source: string; note: string; tag: string }[];
  kwh_participant_day?: Value<number>; // only when the case is evaluated
  reason?: string; // why it is not evaluated
}

export interface EcookingBundle {
  participants: Value<number>;
  kwh_day: Value<number>;
  evening_kwh_day: Value<number>;
  busiest_hour_kw: Value<number>;
  bill_usd_month: Value<number>;
}

/** "Everyone connects from year N" on the bundle, only while it is on. */
export interface EveryoneConnects {
  from_year: number;
  would_connect: Value<number>; // who would choose to connect at the offer, reported
  would_connect_share: Value<number>;
  notice: string;
}

export interface BundleResult {
  facility_loads?: FacilityLoad[];
  ecooking?: EcookingBundle;
  everyone_connects?: EveryoneConnects;
  connection_override?: Omit<EveryoneConnects, "from_year"> & { share: Value<number> };
  bundle: string;
  households_residential: Value<number>;
  connected_households: Value<number>;
  connection_share: Value<number>;
  kwh_per_connection_month: Value<number>;
  public_facilities: number;
  public_kwh_day: Value<number>;
  affordability_fee: Curve;
  affordability_tariff: Curve;
  daily_profile_kw: {
    year1_p10: number[];
    year1_p50: number[];
    year1_p90: number[];
  };
  // Year1_p50's and year5_p50's day by customer class, which add up to them: the households at each
  // service level ("households, 25 W"), each kind of public building ("public, school") and
  // electric cooking while it is on. Absent on runs before block3/42
  daily_by_class_kw?: { year1: Record<string, number[]>; year5: Record<string, number[]> };
  by_year: YearRow[];
  mtf_tiers: Record<string, number>;
  level_shares?: Record<string, number>; // the P50 draw's connected households by level
  buildings: DemandBuilding[];
  section_kwh_day: Record<string, number>;
  parameters: Record<string, Value>;
  // named sensitivities on the same draws: the other buildings of a homestead wired at USD 25 each,
  // where the site has homesteads of several buildings
  sensitivities?: Record<string, WiringSensitivity>;
}

export interface FacilityLoad {
  id: string;
  kind: string;
  label: string;
  facility_class: string | null;
  building_id: string | null;
  lon: number | null;
  lat: number | null;
  source: string;
  kwh_day: number;
  daily_kw: number[];
  peak_kw: number;
  profile: string;
  profile_source: string;
  profile_url: string;
  energy_basis: string;
  energy_source: string | null;
  /** the daily energy's tag */
  tag: Tag;
  /** "user" for a facility the user pinned, whatever its energy's tag */
  place_tag?: Tag;
  note: string;
}

export interface WiringSensitivity {
  modelled_only?: boolean;
  note?: string;
  label: string;
  wiring_extra_building_usd: number;
  edits: Record<string, number>;
  basis: string;
  connected_p50: number;
  share_p50: number;
  connected_p50_run: number;
  share_p50_run: number;
}

export interface IncomeComparison {
  design_year: number;
  bundle: string;
  residual_share: number | null;
  one_pass_unsettled: boolean;
  by_year: {
    bundle: string; year: number;
    connections_pass1: number; connections_pass2: number; connections_delta: number;
    take_up_pass1: number; take_up_pass2: number; take_up_delta: number;
    residual_share: number | null; above_one_percent: boolean;
  }[];
}

// Block 3's critical record, only while block3.critical_screen is on
export interface CriticalFacility {
  id: string;
  kind: string;
  class: string | null;
  pinned: boolean;
  share: number;
  kwh_day: number;
  critical_kwh_day: number;
  basis: string;
  tag: Tag;
}

export interface CriticalRecord {
  status: string;
  screen: string;
  rule: string;
  method: string;
  sources: string[];
  energy_basis: string;
  coverage: string;
  not_designated: string;
  not_designated_facilities?: number;
  kwh_day: Value<number>;
  share_of_public: Value<number>;
  peak_kw: Value<number>;
  facilities: CriticalFacility[];
}

export interface DemandResult {
  facility_loads?: FacilityLoad[];
  ecooking?: EcookingRecord;
  income_feedback?: IncomeComparison;
  critical?: CriticalRecord;
  site_id: string;
  aoi_hash: string;
  offer: {
    mode: string;
    structure: string;
    tariff_usd_per_kwh: Value<number>;
    connection_fee_usd: Value<number>;
    wiring_usd: Value<number>;
    // what the household pays upfront: the fee plus its share of the house wiring, which
    // it weighs against its connection WTP; absent on runs from before the wiring split
    effective_price_usd?: Value<number>;
    wiring_household_usd?: Value<number>;
    instalment_months: Value<number>;
    // the household's side of the instalments: the fee and its wiring, the upfront share at
    // connection, the rest in equal months; absent on runs from before
    upfront_share?: Value<number>;
    upfront_usd?: Value<number>;
    monthly_payment_usd?: Value<number>;
    level_prices_usd_month: number[];
    // the offer in the country's currency beside USD named alternative tariffs the country table
    // carries (Mozambique: USD 0.14 as Come Zebra et al. 2026 report it)
    sensitivities?: {
      name: string;
      tariff_usd_per_kwh: number;
      source: string;
    }[];
    // the tariff as set in the country's currency, only where a source gives it
    local?: {
      label?: string;
      currency?: string;
      fx_per_usd?: number | null;
      fx_basis?: string | null;
      tariff_per_kwh?: Value<number>;
      status?: string;
    };
  };
  household_source: { id: string; version: string; tag: Tag };
  bundles: Record<string, BundleResult>;
  already_served: Value<number>;
  served_incremental: Value;
  gender_split: Value;
  parameters: Record<string, Value>;
  warnings: string[];
  // where the wealth score came from; absent on runs from before it
  wealth?: DemandWealth | null;
  // who connects by wealth fifth at the offer, paired on the same draws with the unlinked one
  // (block 3's WhoConnects); present when the wealth link is on
  who_connects?: {
    rho: number;
    fifths: string[];
    share_connected: number[];
    share_connected_rho_0: number[];
    basis: string;
  } | null;
}

export interface DemandWealth {
  source: string; // "rwi" or "site"
  rule: string;
  between_share?: number;
  buildings?: number;
  fallback_buildings?: number;
  homestead_buildings?: number;
  rural_percentile?: number[];
  national_percentile?: number[];
}

export type PreviewOutput = Record<string, unknown>;

export interface Blocks {
  block1?: ContextSheet;
  block2?: Twin;
  block3?: DemandResult;
  block3_income?: DemandResult;
  block4_income?: PreviewOutput;
  block4?: PreviewOutput;
  block5?: PreviewOutput;
  // which plot the power house goes on: the pin, the user's point or block 7's move
  block5_pick?: PreviewOutput;
  block6_preview?: PreviewOutput;
  block6?: PreviewOutput;
  block7?: PreviewOutput;
  block7_connect?: PreviewOutput;
  // block 5's other plots, weighed after the verdict when they can matter
  block7_plots?: PreviewOutput;
  block8?: PreviewOutput;
  block9?: PreviewOutput;
  block9_rates?: PreviewOutput;
  affordability?: PreviewOutput;
  // the verdict's second line, the whole range's smallest subsidy, after the pages: merged into
  // `affordability` as it lands
  affordability_range?: PreviewOutput;
  // MicroGridsPy at the verdict's tariff, block 6's reported engine
  block6_mgpy?: PreviewOutput;
  // wind's every-count check after the pages: whether it chose the page's machines
  block6_wind_check?: PreviewOutput;
  // biomass's every-combination check after the pages: whether it chose the page's units
  block6_biomass_check?: PreviewOutput;
  grid_route?: GridRoute;
}

// the grid extension's MV route along the roads
export interface GridRouteLeg {
  label: string;
  status: string; // routed, straight
  target_id: string;
  straight_km: number;
  route_km: number;
  road_km: number;
  offroad_km: number;
  priced_km: number;
  road_share: number;
}

export interface GridRoute {
  status: string;
  message?: string | null;
  routes: Record<string, GridRouteLeg>;
  parameters: { offroad_multiplier: number; basis: string };
  roads: { segments?: number; source?: string | null };
}

export type FC = GeoJSON.FeatureCollection<
  GeoJSON.Geometry,
  Record<string, unknown>
>;

// block 2's served rule: the whole community treated as unelectrified by default; with that off, a
// building lit with a mapped line within the drop distance is served and excluded with its
// homestead
export interface ServedRule {
  unelectrified: boolean;
  label: string;
  excluded: number;
  excluded_households: number;
  served_by_mapped_line: number;
  homesteads_with_a_served_building: number;
  evidence: Record<string, number>;
  sensitivity: string;
  problems: string[];
}

// How this place has changed: GET /api/runs/{id}/history
export interface NtlRow {
  year: number;
  sum_dn: number;
  mean_dn: number | null;
  lit_share: number | null;
  source?: "li" | "black_marble";
}

export interface HistoryParam {
  value: number;
  unit: string | null;
  tag: Tag;
  basis: string;
}

export interface MigrationSensitivity {
  value: number;
  label: string;
  source: string;
  tag: Tag;
}

export interface PyramidGroup {
  age: string;
  from: number;
  female: number;
  male: number;
}

export interface History {
  code_version: string;
  site_hash: string;
  key: string;
  from_site_store: boolean;
  night_lights: {
    lit_dn: number;
    first_lit_share: number;
    join_year: number | null;
    li: NtlRow[];
    black_marble: { year: number; sum_radiance: number; mean_radiance: number | null }[];
    black_marble_as_dn: NtlRow[];
    joined: NtlRow[];
    first_lit_year: number | null;
    black_marble_first_light: number | null;
    overlap_mean_abs_gap_dn: number | null;
    overlap_years: number[];
  };
  buildings_lit: {
    threshold: number;
    buildings: number;
    series: { year: number; lit_share: number | null; lit: number | null; sampled: number }[];
    first_lit: { id: string[]; lon: number[]; lat: number[]; year: (number | null)[] };
    never_lit: number;
    not_covered: number;
    steadiness: { rolling_mean: number[]; lowest: number | null; floor: number; largest_drop: number; steady: boolean };
  };
  footprints: { years: number[]; first_seen: (number | null)[]; threshold: number } | null;
  growth: {
    ghsl: { year: number; built_ha: number; projected: boolean }[];
    open_buildings: { year: number; buildings: number | null }[];
  };
  population: {
    worldpop: { year: number; people: number }[];
    growth_rate: number | null;
    growth_period: [number, number];
    peak_year: number | null;
    peak_is_last: boolean;
    ghsl: { year: number; people: number }[];
    projection: {
      method: string;
      tag: Tag;
      central: { year: number; people: number }[];
      sensitivities: Record<
        string,
        { label: string; value: number | null; factor: number | null; series: { year: number; people: number }[]; twin: { year: number; people: number }[] | null }
      >;
      factor: number | null;
      twin: { year: number; people: number }[] | null;
      growth_class: "rural" | "urban" | null;
      smod: number | null;
      rate: number;
      rate_source: string;
      rate_held_constant: boolean;
      national_growth: number;
      anchor_year: number;
    } | null;
    buildings_estimate: number | null;
    pyramid: {
      groups: PyramidGroup[];
      total: number;
      sex_ratio: number | null;
      dependency_ratio: number | null;
      child_dependency: number | null;
      old_dependency: number | null;
    } | null;
    pyramid_year: number;
  };
  migration: {
    parameter: string;
    value: number;
    tag: Tag;
    sensitivities: Record<string, MigrationSensitivity>;
    findings: { study: string; finding: string; source: string }[];
    default_source: string;
    evidence: string;
  };
  parameters: Record<string, HistoryParam>;
  hrea_threshold: number;
  unavailable: Record<string, string | null>;
  datasets: string[];
  sources: { dataset: string; title: string; licence: string; attribution: string; homepage: string; versions: string }[];
  timings: Record<string, number>;
}

// block 11, the field verification plan: GET /api/runs/{id}/fieldplan
export interface FieldItem {
  id: string;
  title: string;
  kind: "prerequisite" | "survey" | "interview" | "observation" | "price" | "decision";
  block: string;
  method: string;
  sets: string;
  returns_to: string;
  form: string | null;
  prerequisite: boolean;
  parameter: string | null;
  swing_usd: number | null;
  width: number | null;
  width_basis: string | null;
  score: number | null;
  rank: number;
  dropped: boolean;
  team_days: number;
}

export interface FieldSchema {
  kind: string;
  title: string;
  form: string;
  slot: string;
  applies: boolean;
  note: string;
  columns: { name: string; type: string; required: boolean; choices: string[]; note: string }[];
}

export interface FieldPlan {
  site_id: string;
  items: FieldItem[];
  samples: { section: number; households: number; sample: number; rule: string }[];
  sample_total: number;
  informants: { who: string; questions: string[]; sets: string; returns_to: string }[];
  businesses: { id: string; type?: string; candidate?: boolean }[];
  // a home never leaves as a point: a sampled home, and any point within 3 m of a home, is its 100
  // m cell, kind "cell", lon and lat its centre, with its square (west, south, east, north), the
  // homes to visit there and the rule to choose them
  points: {
    id: string;
    kind: string;
    lon: number;
    lat: number;
    label: string;
    question: string;
    homes?: number | null;
    homes_in_cell?: number | null;
    rule?: string | null;
    bounds?: number[] | null;
  }[];
  // the sampled homes, all given as cells, and every cell of homes on the site
  home_sample?: number;
  home_cells?: { id: string; bounds: number[]; homes: number }[];
  prices: {
    line_id: string;
    item: string;
    unit: string;
    model_value: number | null;
    model_unit: string | null;
    amount_usd: number | null;
    share_of_capex: number | null;
  }[];
  decisions: { question: string; block: string; sets: string; asked_at: string }[];
  schedule: { day: number; tasks: string[]; interviews: number }[];
  budget: {
    central_usd: number;
    low_usd: number;
    high_usd: number;
    lines: { line: string; basis: string; usd: number }[];
    cap_usd: number | null;
    within_cap: boolean | null;
    basis: string;
  };
  desk_only: { parameter: string; range: string; swing_usd: number; why: string }[];
  notes: string[];
  parameters: Record<string, { value: unknown; unit: string | null; tag: Tag; note: string | null }>;
  schemas: FieldSchema[];
  swing_bases?: {
    engine: string;
    lens: string;
    items: Record<string, SwingBasis>;
    desk_only: Record<string, SwingBasis>;
  };
}

export interface SwingMeasure {
  outcome: "capital gap" | "net present value" | string;
  source: string[];
  denominator: { basis: string; value: number | null; unit: string; source: string | string[] };
  time_basis: string;
}

export interface SwingBasis {
  status: "identified" | "endpoints unavailable" | string;
  unit: string;
  measures: SwingMeasure[];
  multiplier: { value: number | null; unit: string; source: string } | null;
}

export interface FieldValidation {
  kind: string;
  ok: boolean;
  rows: number;
  columns: string[];
  problems: { row: number | null; column: string | null; message: string }[];
  summary: Record<string, number>;
}

export interface FieldUploadRow {
  id: string;
  kind: string;
  filename: string;
  who: string | null;
  created: string;
  rows: number | null;
  summary: Record<string, number> | null;
}

// the "Built on the DRE Atlas" panel: GET /api/runs/{id}/dre
export interface DrePanel {
  status: string;
  note?: string;
  release?: string;
  entry?: string;
  edited?: boolean | null;
  summed?: string[];
  overlaps?: {
    dre_id: string;
    name: string;
    atlas_buildings: number;
    buildings_in_outline: number;
    buildings_inside: number;
    inside_share: number;
    role: "site" | "neighbour";
  }[];
  atlas_rule_here?: { kwh_day: number; buildings: number; counts: Record<string, number>; basis: string; tag: Tag; sources: string[] };
  // the Atlas settlements the outline contains, each with at least half of its buildings inside
  //; absent on an API before it
  contained?: {
    count: number;
    settlements: { dre_id: string; name: string; buildings: number; population: number | null; inside_share: number }[];
    rule: string;
  };
  settlement?: {
    dre_id: string;
    name: string;
    attributes: {
      field: string;
      label: string;
      value: unknown;
      unit: string | null;
      tag: Tag | null;
      sources: string[];
      place: "gap" | "beside" | "info";
      status: string;
      note?: string;
    }[];
    compare: { figure: string; label: string; unit: string | null; atlas: unknown; ours: unknown; difference: number | null; flag: string | null }[];
    callouts: string[];
    adds: string[];
    published_demand_kwh_day: number | null;
    published_matches_rule: boolean | null;
  } | null;
}

// a saved study, a site and its runs: GET /api/studies
export interface Study {
  site_id: string;
  site_hash: string | null;
  name: string | null;
  iso3: string | null;
  admin1: string | null;
  admin2: string | null;
  admin3: string | null;
  area_km2: number | null;
  entry_mode: string;
  // a study, or an internal run: smoke, probe or test
  kind?: string;
  created_at: string;
  run_count: number;
  last_run_at: string | null;
  last_run: string | null;
  last_status: string | null;
  // the site's centre, for Home's map
  centroid_lon?: number | null;
  centroid_lat?: number | null;
}

// block 10, the risk register and the E&S screen: GET /api/runs/{id}/risks "review" is a referral
// for a person to check, never a severity
export type RiskLevel = "none" | "low" | "medium" | "high" | "field" | "review" | "not_assessed";

export interface RiskRow {
  id: string;
  category: "spatial" | "non_technical";
  item: string;
  level: RiskLevel;
  evidence: string;
  sources: string[];
  affects: string[];
  standards: string[];
  field_check: string;
  tag: string;
  value_tag: string | null;
  measure: Record<string, unknown>;
  threshold: string | null;
  send_to_field: boolean;
}

export interface RiskFramework {
  framework: string;
  category: string;
  top_category: string;
  scale: string[];
  reasons: string[];
  documents: string[];
}

export interface RiskRegister {
  site_id: string;
  rows: RiskRow[];
  screen: {
    level: "low" | "medium" | "high";
    standards: { ps: string; title: string; wb: string; afdb: string; why: string }[];
    frameworks: Record<"ifc" | "wb" | "afdb" | "national", RiskFramework>;
    mitigations: Record<string, string>;
    disclaimer: string;
  };
  block8_lines: { line: string; item: string; quantity: number; unit: string; usd: number; tag: string; from: string }[];
  block9_params: Record<string, string | null>;
  notes: string[];
  parameters: Record<string, { value: unknown; unit: string | null; tag: Tag; note: string | null; sources?: string[] }>;
  layers: Record<"flood" | "protected" | "heritage" | "tree_points", FC>;
}

// block 13's batches: /api/batches and /api/batches/<id>
export interface BatchSummary {
  batch_id: string;
  runs: number;
  done: number;
  failed: number;
  created_at: string;
  updated_at: string;
  // the country of its sites, null when they differ or none has one; absent from an API before it
  iso3?: string | null;
}

export interface BatchThreshold {
  key: string;
  value: number | null;
  unit: string;
  tag: Tag;
  basis: string;
  label: string;
}

export interface BatchReference {
  key: string;
  value: number;
  unit: string;
  tag: Tag;
  basis: string;
}

// a site's row: the site and its run, then each lens's figures as "<figure>@<lens>"
export type BatchRow = { [column: string]: string | number | boolean | string[] | null } & {
  n: number;
  name: string | null;
  status: string;
};

/** A batch's portfolio report zip: the job's status, as the API keeps it. */
export interface PortfolioReportJob {
  key: string;
  batch_id: string;
  lens: "planner" | "investor";
  top: number;
  threshold: number | null;
  status: "queued" | "building" | "done" | "failed";
  done: number;
  of: number | null;
  sites?: number;
  built?: number;
  bytes?: number;
  failed?: { run_id: string; error: string }[];
  error?: string;
  updated_at?: string;
}

export interface BatchTable {
  batch_id: string;
  plan: Record<string, unknown>;
  summary: Record<string, number | string | null> | null;
  threshold: BatchThreshold;
  references: BatchReference[];
  columns: string[];
  rows: BatchRow[];
  // The portfolio SPV, only when a site ran with the portfolio structure
  spv?: Record<string, unknown>;
}

// The countries side by side and the pooled curve, `/api/across`, each country's figures read off
// its own batch's table
export type AcrossLens = "planner" | "investor";

export interface AcrossThreshold {
  key: string;
  value: number | null;
  unit: string;
  tag: Tag;
  basis: string;
  label: string;
}

export interface AcrossLensFigures {
  lens: AcrossLens;
  sites: number; // finished sites with the key on this lens
  p10: number | null;
  p50: number | null;
  p90: number | null;
  clear: number | null; // null when the country has no threshold
  not: number | null;
  judged: number | null;
  share: number | null;
  connections: number;
  // What is paid, each site its need where positive and nothing where negative; the surplus of the
  // sites at a negative need, never spent on another site; and the signed sum, for the record
  paid_usd: number;
  surplus_usd: number;
  surplus_sites: number;
  need_signed_usd: number;
  // version 1's, as a view kept from before it holds them (a recording): the signed sum, the
  // positive part and the count at a negative subsidy
  need_usd?: number;
  need_positive_usd?: number;
  negative_sites?: number;
  // what the totals count: the curve's site observations, those repeating an area already on it,
  // and those without a site id
  observations?: number;
  repeats?: number;
  unidentified?: number;
  take_up?: number;
  take_up_sites?: string[];
  basis_unrecorded?: number;
}

export interface AcrossSite {
  n: number | null;
  name: string | null;
  run_id: string | null;
}

export interface AcrossFlips {
  pair: [AcrossLens, AcrossLens];
  sites: number;
  rank_correlation: number | null;
  rank_correlation_method: string;
  clear: Record<AcrossLens, number> | null;
  lost: number | null; // clears under the first lens, not the second
  gained: number | null; // clears under the second, not the first
  lost_sites: AcrossSite[];
  gained_sites: AcrossSite[];
}

export interface AcrossCoverage {
  inputs: { key: string; label: string; has: boolean }[];
  lacks: string[];
  line: string;
}

// the household size a country's sites count with: the census households of each site's district,
// or the country table's national default
export interface AcrossSizeBasis {
  basis: "census" | "country_table" | null;
  value: number | null; // persons per household, null for the census (each district its own)
  note: string;
  tag: Tag;
  secondary: boolean; // the table's note says the figure is from a secondary source
}

export interface AcrossStep {
  iso3: string | null;
  batch_id: string | null;
  n: number | null;
  name: string;
  run_id: string | null;
  site_id?: string | null; // block 0's site id, the area's identity
  repeat_of?: number | null; // the rank of the step that first put the same area on this curve
  subsidy: number; // per connection, signed
  connections: number; // whole, half up
  stored: number;
  need: number; // subsidy x stored connections, signed
  from: number;
  to: number;
  cum_need: number;
  // version 2: the site's need where positive, its surplus where negative, and what it and every
  // cheaper site are paid; absent in a view kept from before
  paid?: number;
  surplus?: number;
  cum_paid?: number;
  // the rule the site's affordable tariff came from (condition 4), "consumption" or "take_up":
  // null for a table built before the column, absent from an older answer
  basis?: string | null;
}

export interface AcrossCountry {
  iso3: string | null;
  name: string | null;
  batch_id: string | null;
  sites: number;
  done: number;
  failed: number;
  deliberate_failures: number;
  threshold: AcrossThreshold;
  lenses: Record<AcrossLens, AcrossLensFigures>;
  flips: AcrossFlips;
  coverage: AcrossCoverage;
  size_basis?: AcrossSizeBasis;
  curve: AcrossStep[];
}

export interface AcrossView {
  version: number;
  lens: AcrossLens;
  key: string;
  key_label: string;
  pair: [AcrossLens, AcrossLens];
  countries: AcrossCountry[];
  pooled: {
    label: string;
    curve: AcrossStep[];
    connections: number;
    paid_usd: number;
    surplus_usd: number;
    surplus_sites: number;
    need_signed_usd: number;
    need_usd?: number;
    need_positive_usd?: number;
    negative_sites?: number;
    observations?: number;
    repeats?: number;
    unidentified?: number;
    take_up?: number;
    take_up_sites?: string[];
    basis_unrecorded?: number;
  };
  need_rule: { rule: string; beside: string; tag: Tag; basis: string };
  // the census and facility-list asymmetry in words (condition 3), null where none differs
  asymmetry?: string | null;
  references: { key: string; value: number; unit: string; tag: Tag; basis: string }[];
  scenarios_note: string;
}
