// Study options: every switch of the board in its group, in one of three states, and a fourth for a
// switch live on another page. Wired: it sets a run parameter the run reads today, and a change
// starts a run as the drawer's do. Locked on: the feature runs on every study but no parameter
// switches it, so it is drawn on with "always runs, not yet switchable". Live elsewhere: the
// feature is built and shown on another tab, which the switch names, and Study options does not set
// it yet, so it is drawn off. A view row only changes what the pages and the report show of what
// every run already computes: it starts no run, and its choice is this browser's (views.ts). What a
// wired switch re-runs comes from the run graph (/api/graph), by the server's own rule
// (gisele.core.graph.readers and downstream), never typed.

import type { GraphExport, RunParams } from "./types";
import type { ViewId } from "./views";

export type SwitchState = "wired" | "view" | "locked" | "elsewhere" | "planned";

export type GroupId = "who" | "demand" | "supply" | "network" | "money" | "data";

export const GROUPS: { id: GroupId; title: string }[] = [
  { id: "who", title: "Who gets what" },
  { id: "demand", title: "Demand" },
  { id: "supply", title: "Supply" },
  { id: "network", title: "Network" },
  { id: "money", title: "Money" },
  { id: "data", title: "Data and sharing" },
];

/** The board's sections: the six groups gathered under five headings, each a fold of the accordion,
 * closed but for the one holding the switch last changed. The groups keep their titles inside
 * their section, and no switch moves group. */
export type SectionId = "demand" | "supply" | "costs" | "money" | "risk";

export const SECTIONS: { id: SectionId; title: string; groups: GroupId[] }[] = [
  { id: "demand", title: "Demand", groups: ["demand"] },
  { id: "supply", title: "Supply", groups: ["supply"] },
  { id: "costs", title: "Costs", groups: ["network"] },
  { id: "money", title: "Money", groups: ["who", "money"] },
  { id: "risk", title: "Risk", groups: ["data"] },
];

/** The section a switch sits in. */
export function sectionOf(sw: Pick<Switch, "group">): SectionId {
  return (SECTIONS.find((x) => x.groups.includes(sw.group)) ?? SECTIONS[0]).id;
}

export const LOCKED_NOTE = "always runs, not yet switchable";

/** A value the page holds for a wired switch: a toggle's on or off, or a choice's id. */
export type OptValue = boolean | string;

/** What the page reads a wired switch from: the run's parameters and its Assumptions rows'
 * current values (an edit's default comes from its row, never typed here). */
export interface OptContext {
  params: Partial<RunParams>;
  value: (key: string) => unknown;
  // the input's default in the run's Assumptions rows, the register's (absent until they load)
  defaultOf?: (key: string) => unknown;
}

export interface Choice {
  id: string;
  label: string;
  // a choice not built yet: drawn disabled, with the milestone that brings it
  milestone?: string;
  // keeps this label where the switch's names come from the register (choicesFrom)
  ownLabel?: boolean;
}

/** A choice's name: the register's, where the switch reads its names from an Assumptions row, else
 * its own. */
export function choiceLabel(c: Choice, rowChoices?: { value: string; label: string }[]): string {
  return (!c.ownLabel && rowChoices?.find((r) => r.value === c.id)?.label) || c.label;
}

interface Base {
  id: string;
  group: GroupId;
  label: string;
  // a line under the label, in the board's small type
  sub?: string;
}

export interface WiredSwitch extends Base {
  state: "wired";
  // the keys a change sets, as the Assumptions drawer and the graph name them
  keys: string[];
  choices?: Choice[]; // a choice (optsel); a toggle without
  // its choices in a dropdown rather than side by side, where they are many or long (electric
  // cooking's cases)
  dropdown?: boolean;
  // the Assumptions row whose choices name this switch's, so a register change reaches the page;
  // the labels here stand in until the rows load
  choicesFrom?: string;
  // the switch this one only matters with: off while that one is off, and its held change dropped
  // when that one is turned off
  enabledBy?: string;
  read: (c: OptContext) => OptValue;
  // the run parameters that set `v`, on top of the run's own
  apply: (v: OptValue, c: OptContext) => Partial<RunParams>;
  // an edit the switch shows and links to rather than sets: its value is changed on its Assumptions
  // row
  // `edited`: the line under it once the user has entered a value (lever 2's note)
  shows?: { key: string; label: string; edited?: string };
  // where a switch's rule comes from, shown beside it with its tag: the reference, in short and in
  // full on hover, and the Assumptions row whose tag it carries where the value comes from: `text`
  // as the team writes it, `reader` in plain words where that names a team code (no internal names
  // for a reader), and `full` on hover with working notes on
  source?: { key: string; text: string; reader?: string; full: string };
}

// a line drawn from what every run computes, on or off in this browser (views.ts): no run
export interface ViewSwitch extends Base {
  state: "view";
  view: ViewId;
}

export interface LockedSwitch extends Base {
  state: "locked";
}

// live on another page's tab, not set from here yet: drawn off, naming the tab
export interface ElsewhereSwitch extends Base {
  state: "elsewhere";
  where: string; // the tab it is live on, beside the switch
  note: string; // what is live there and its label, in full on hover
}

export interface PlannedSwitch extends Base {
  state: "planned";
  milestone: string;
  choices?: Choice[];
}

export type Switch = WiredSwitch | ViewSwitch | LockedSwitch | ElsewhereSwitch | PlannedSwitch;

/** The run's Assumptions edits with `key` set to `v`, or left to its default when `v` is
 * the default (so a switch back to the default leaves no edit behind). */
function edit(c: OptContext, key: string, v: unknown, isDefault: boolean): Partial<RunParams> {
  const assumptions = { ...(c.params.assumptions ?? {}) };
  if (isDefault) delete assumptions[key];
  else assumptions[key] = v;
  return { assumptions };
}

const UNELECTRIFIED = "block2.whole_community_unelectrified";
export const HOUSEHOLD_SIZE = "block2.household_size_source";
// Block 3 draws households from the household demand library, placeholder types (D)
export const HOUSEHOLD_LIBRARY = "block3.household_library";
export const INCOME_FEEDBACK = "ws03.productive_income_feedback";
// Electric cooking, one selected case, off by default, and its take-up
export const ECOOKING = "block3.ecooking";
export const ECOOKING_CASE = "block3.ecooking_case";
export const ECOOKING_PRESET = "block3.ecooking_takeup_preset";
export const ECOOKING_TAKEUP = "block3.ecooking_takeup";
/** Electric cooking's value on the board: "off", or the case it runs, as the run's Assumptions
 * rows give it (no case of its own here: the register's default reaches the page). */
export function cookingCase(c: OptContext): string {
  if (c.value(ECOOKING) !== true) return "off";
  return String(c.value(ECOOKING_CASE) ?? c.defaultOf?.(ECOOKING_CASE) ?? "off");
}

/** The run's Assumptions edits for electric cooking off or on one case: off, or on the
 * register's default case, leaves no edit behind for what is the default, so choosing it again
 * lands on that run. */
export function cookingEdits(v: OptValue, c: OptContext): Partial<RunParams> {
  const assumptions = { ...(c.params.assumptions ?? {}) };
  if (v === "off") {
    delete assumptions[ECOOKING];
    delete assumptions[ECOOKING_CASE];
  } else {
    assumptions[ECOOKING] = true;
    if (v === c.defaultOf?.(ECOOKING_CASE)) delete assumptions[ECOOKING_CASE];
    else assumptions[ECOOKING_CASE] = v;
  }
  return { assumptions };
}

/** The share of households cooking on electricity is a choice only while cooking is on. */
export function offWith(s: WiredSwitch, valueOf: (s: WiredSwitch) => OptValue): boolean {
  if (!s.enabledBy) return false;
  const on = SWITCHES.find((x): x is WiredSwitch => x.id === s.enabledBy && x.state === "wired");
  if (!on) return false;
  const v = valueOf(on);
  return v === "off" || v === false;
}
export const ENTREPRENEURS = "block4.household_entrepreneurs";
// lever 2's share of connected households, 0% unless the user enters one
export const LEVER2_SHARE = "block4.lever2_share";
export const SEASONALITY = "block4.productive_seasonality";
export const PRICE_RESPONSE = "block4.elasticity";
export const APPLIANCE_FINANCE = "ws03.appliance_finance";
export const CANDIDATES_REALISED = "block4.candidates_realised";
export const POPULATION_PRODUCTIVE = "block4.population_productive";
// the price response's named scenario, the elasticity the switch sets when on: block 4's
// ELASTICITY_SCENARIO, which the graph fixture carries and the tests check this against; off, the
// default, the elasticity is 0
export const PRICE_RESPONSE_SCENARIO = -0.5;
const MV = "block7.mv_option";
const CAP_ON = "block7.connection_cost_cap_on";
export const CAP_USD = "block7.connection_cost_cap_usd";
export const REUSE_LV = "block7.reuse_existing_lv";
export const RELIABILITY = "block6.max_unserved_share";
export const SOLAR_FALLBACK = "block5.solar_fallback_nasa";
export const SOLAR_UNCERTAINTY = "block5.solar_uncertainty";
// the plot-PV loop: on by default
export const PLOT_FIT = "block5.plot_fit_loop";
export const PV_SITING = "pv_siting.activation";
export const WIND_OPTION = "block5.wind_option";
// the biomass reading: on by default; on, block 5 reads the crop residues and the cattle dung in
// the disk around the site, at placeholder ratios
export const BIOMASS_OPTION = "block5.biomass_option";
// the hydro screening reading: on by default; on, block 5 reads the mapped streams within 5 km and
// the largest fall along each, with no flow and no power
export const HYDRO_OPTION = "block5.hydro_option";
// the seasonal residue limit: on by default; on, with the biomass reading on, the residues arrive
// at each crop's GGCMI maturity day and keep six months
export const RESIDUE_SEASONAL = "block5.residue_seasonal";
// the tool proposes a river reach, on by default: with the hydro reading on, the reaches near the
// site are ranked and numbered and the first is proposed
export const HYDRO_PROPOSE = "block5.hydro_propose";
export const ASSET_AGEING = "ws05.asset_ageing_enabled";
export const SAFETY_MARGIN = "block6.serve_safety_margin";
export const POWER_FLOOR = "block6.power_floor";
export const FLOOR_COINCIDENCE = "block6.power_floor_coincidence";
export const INSTRUMENT_SCENARIO = "ws07.instrument_scenario";
export const DEBT_CURRENCY = "finance.debt_currency";
export const RATE_SCENARIOS = "ws10.rate_scenarios_enabled";
// the wealth-linked connection draw: rho 0, the original draw, by default; on, the labelled 0.30
// until owner item the replication data
export const WEALTH_LINK = "block3.wealth_link_rho";
export const WEALTH_LINK_ON = 0.3;
// Every household connects from year N (0, the default, models who is likely to connect); the
// switch's value is "model" or "everyone@N"
export const EVERYONE = "block3.everyone_connects_from_year";
export const CONNECTION_SHARE = "block3.connection_share_override";
/** The year a switch value names, "everyone@3" is 3, or null for "model". */
export function everyoneYear(v: OptValue | undefined): number | null {
  if (typeof v !== "string" || !v.startsWith("everyone")) return null;
  const n = Number(v.split("@")[1] ?? 1);
  return Number.isInteger(n) && n >= 1 ? n : 1;
}

const GROWTH: Choice[] = [
  { id: "central", label: "central" },
  { id: "low", label: "low" },
  { id: "high", label: "high" },
  { id: "all", label: "all three" },
];

function growthOf(bundles: string[] | undefined): string {
  const b = bundles ?? ["central"];
  if (b.length === 1) return b[0];
  return "all";
}

export const CLOSING_THE_GAP = "Closing the gap";

/** A de-risking toggle of block 9, live on Business model's Closing the gap. */
function onClosingTheGap(what: string): Pick<ElsewhereSwitch, "state" | "where" | "note"> {
  return {
    state: "elsewhere",
    where: CLOSING_THE_GAP,
    note:
      `Live on Business model, ${CLOSING_THE_GAP}: ${what}, its effect computed in every run, with ` +
      "placeholder deltas until an instrument table is sourced",
  };
}

export const SWITCHES: Switch[] = [
  // Who gets what
  { id: "minigrid", group: "who", label: "Mini-grid on the LV network", state: "locked" },
  { id: "grid", group: "who", label: "Compare with grid extension", state: "locked" },
  {
    id: "shs-unreached",
    group: "who",
    label: "Solar home systems for homes the network does not reach",
    state: "planned",
    milestone: "later",
  },
  {
    id: "shs-unaffordable",
    group: "who",
    label: "Solar home systems for homes that cannot afford the tariff",
    state: "planned",
    milestone: "later",
  },
  {
    id: "mixed",
    group: "who",
    label: "Allow a mixed outcome: LV core plus solar home systems",
    state: "planned",
    milestone: "later",
  },
  {
    id: "not-minigrid",
    group: "who",
    label: "The verdict may say “not a mini-grid site”",
    state: "planned",
    milestone: "later",
  },
  {
    id: "universal",
    group: "who",
    label: "Serve everyone whatever it costs",
    sub: "universal service",
    state: "planned",
    milestone: "not yet scheduled",
  },
  {
    // who connects by wealth fifth: the run reruns from block 3 with the link on, and Demand and
    // the report show the fifths beside the unlinked draw
    id: "wealth-link",
    group: "who",
    label: "Who connects by wealth",
    state: "wired",
    keys: [WEALTH_LINK],
    source: {
      key: WEALTH_LINK,
      text: "a design choice",
      full:
        "Each household's connection draw linked to its wealth rank, a rank " +
        "correlation of 0.30, so richer households connect more often at the same offer. Off, the " +
        "default, the draw is the original one (rho 0); 0.30 is a labelled assumption. " +
        "Demand and the report show who connects by wealth fifth, beside " +
        "the unlinked draw on the same households.",
    },
    read: (c) => Number(c.value(WEALTH_LINK) ?? 0) > 0,
    apply: (v, c) => edit(c, WEALTH_LINK, v ? WEALTH_LINK_ON : 0, v !== true),
  },
  {
    // The run sized for the whole community from year N, who would choose to connect still computed
    // and shown beside it, never enforced. Buildings that look electrified are already in demand by
    // default, so it has no tick box
    id: "everyone",
    group: "who",
    label: "Who connects",
    state: "wired",
    keys: [EVERYONE],
    dropdown: true,
    source: { key: EVERYONE, text: "User sizing assumption", full: "Off by default; every household connects from the chosen year, regardless of affordability. Universal payment is unlikely." },
    choices: [
      { id: "model", label: "Model who is likely to connect" },
      { id: "everyone", label: "Everyone connects" },
    ],
    read: (c) => {
      const n = Number(c.value(EVERYONE) ?? 0);
      return n >= 1 ? `everyone@${n}` : "model";
    },
    apply: (v, c) => {
      const n = everyoneYear(v);
      return edit(c, EVERYONE, n ?? 0, n === null);
    },
  },
  // Demand
  {
    id: "connection-share",
    group: "who",
    label: "Connection share",
    sub: "Set the percentage in Assumptions",
    state: "wired",
    keys: [CONNECTION_SHARE],
    dropdown: true,
    choices: [{ id: "model", label: "Model who is likely to connect" }, { id: "custom", label: "100% (change it in Assumptions)" }],
    source: { key: CONNECTION_SHARE, text: "User sizing assumption", full: "Off by default; 0 to 100% from year 1 without an adoption ramp, until everyone connects. Surveyed and pinned connections stay connected." },
    read: (c) => {
      const share = Number(c.value(CONNECTION_SHARE) ?? -1);
      return share >= 0 ? `custom@${Math.round(share * 10000) / 100}` : "model";
    },
    apply: (v, c) => edit(c, CONNECTION_SHARE, v === "model" ? -1 : 1, v === "model"),
  },
  {
    id: "demand-source",
    group: "demand",
    label: "Demand source",
    state: "planned",
    milestone: "later",
    choices: [
      { id: "archetypes", label: "GISEle archetypes" },
      { id: "layer", label: "External building-level layer" },
      { id: "survey", label: "Uploaded survey" },
    ],
  },
  {
    id: "productive",
    group: "demand",
    label: "Productive use",
    state: "wired",
    keys: ["run.productive_v2"],
    choices: [
      { id: "on", label: "All candidates that pass" },
      { id: "found_only", label: "What exists today only" },
      { id: "none", label: "None" },
    ],
    read: (c) => c.params.productive_v2 ?? "on",
    apply: (v) => ({ productive_v2: v as RunParams["productive_v2"] }),
  },
  {
    id: "population-productive",
    group: "demand",
    label: "Productive users from population",
    sub: "One total, with a 5 to 15 per 100 households range",
    state: "wired",
    keys: [POPULATION_PRODUCTIVE],
    source: {
      key: "block4.productive_users_per_100_households",
      text: "Tanzania census 2022; Come Zebra et al. 2026; AMDA 2024",
      full: "Central 8, low 5, high 15 productive users per 100 households, including found " +
        "businesses and household entrepreneurs. The same at every settlement size: no study " +
        "gives a share by size. Count the businesses on the field visit. On by default; " +
        "it needs productive use v2 on.",
    },
    read: (c) => c.value(POPULATION_PRODUCTIVE) !== false,
    apply: (v, c) => edit(c, POPULATION_PRODUCTIVE, v, v === (c.defaultOf?.(POPULATION_PRODUCTIVE) ?? true)),
  },
  {
    id: "all-public-facilities", group: "demand", label: "Every public facility",
    state: "wired", keys: ["block3.all_public_facilities"],
    source: {
      key: "block3.all_public_facilities", text: "RAMP and REopt schedules",
      // a reader meets the schedules in plain words; the card's sources drawer names them
      reader: "published facility schedules",
      full: "Include all public facility types and points without a footprint. Each load has a stored daily profile, " +
        "map label and separate timing and energy sources. Proxy schedules and unsourced energies are labelled.",
    },
    read: (c) => c.value("block3.all_public_facilities") === true,
    apply: (v, c) => edit(c, "block3.all_public_facilities", v, v === (c.defaultOf?.("block3.all_public_facilities") ?? false)),
  },
  {
    // the household-entrepreneur rule: block 4's lever 2 back on top of the businesses the run
    // sizes, off by default; with productive use "None" there is nothing to add it to
    id: "entrepreneurs",
    group: "demand",
    label: "Household entrepreneurs",
    sub: "new micro-businesses on top of the ones found",
    state: "wired",
    keys: [ENTREPRENEURS],
    // no preset share: 0% unless the user enters one on its Assumptions row, which then carries the
    // note wherever it shows
    source: {
      key: LEVER2_SHARE,
      text: "0% unless you enter a share",
      full:
        "No additional businesses: 0% of connected households start a small business by year 5, the named " +
        "default scenario. No study at rural mini-grid sites supports a positive share: Lee, " +
        "Miguel and Wolfram 2020, the one randomised trial, find no significant effect of a connection on " +
        "business ownership in Kenya; Masselus et al. 2025 measure grid households earning money with " +
        "appliances in Rwanda and find no noteworthy enterprise creation; Carabajal et al. 2024 have no " +
        "comparison group. A share you enter is yours, and says so wherever it shows.",
    },
    shows: {
      key: LEVER2_SHARE,
      label: "Households starting a business",
      edited: "No study at rural mini-grid sites yet supports a positive share; this figure is the user's own.",
    },
    read: (c) => c.value(POPULATION_PRODUCTIVE) === true && !(ENTREPRENEURS in (c.params.assumptions ?? {}))
      ? true : c.value(ENTREPRENEURS) === true,
    apply: (v, c) => edit(c, ENTREPRENEURS, v, v === (c.value(POPULATION_PRODUCTIVE) === true)),
  },
  {
    id: "income-feedback",
    group: "demand",
    label: "Income feedback",
    state: "wired",
    keys: [INCOME_FEEDBACK],
    source: {
      key: INCOME_FEEDBACK,
      text: "placeholder (D)",
      reader: "placeholder",
      full: "Low 0, central 0.10, high 0.20 of an owning household's stored monthly business margin. " +
        "Placeholder (D): no sourced share was found. " +
        "The first project year uses baseline cash; blocks 3 and 4 run once more.",
    },
    read: (c) => c.value(INCOME_FEEDBACK) === true,
    apply: (v, c) => edit(c, INCOME_FEEDBACK, v, v === false),
  },
  {
    // productive seasonality: built as a switch, on by default; on, the processing loads follow the
    // harvest months, each business's year of energy unchanged; off, one productive day repeats all
    // year
    id: "seasonality",
    group: "demand",
    label: "Harvest seasons for mills",
    state: "wired",
    keys: [SEASONALITY],
    source: {
      key: SEASONALITY,
      text: "FEWS NET calendar",
      full:
        "FEWS NET's Mozambique Seasonal Calendar (October 2024), the main harvest by zone: mid-March to May in the " +
        "south, April to mid-June in the centre, May to mid-July in the north (productive use v2's calendar table). " +
        "On, a mill or rice huller found or among v2's candidates runs at v2's off-season factor (0.825, E4I20) " +
        "outside the harvest and a sheller or dryer only in it, each keeping its year's energy; off, one productive " +
        "day repeats all year. On by default. Credit FEWS NET.",
    },
    read: (c) => c.value(SEASONALITY) !== false,
    apply: (v, c) => edit(c, SEASONALITY, v, v === true),
  },
  {
    // the productive price response: off by default, elasticity 0, as households' is; on, the named
    // scenario -0.5 on the businesses found and the expected users, never on anchors or pins.
    // Another value is set on its Assumptions row, and reads on here
    id: "price-response",
    group: "demand",
    label: "Productive price response",
    state: "wired",
    keys: [PRICE_RESPONSE],
    source: {
      key: PRICE_RESPONSE,
      text: "-0.5, no local estimate",
      full:
        "Off by default, as for households, so the businesses found keep " +
        "their energy at any tariff. On, the named scenario: their daily energy times (tariff / AMDA 2024's average " +
        "commercial tariff at 2025 prices, USD 0.4015 in Eastern and Southern Africa and 0.2641 in Western and Central, " +
        "AMDA's 2023 USD 0.38 and 0.25 times 1.056583)^-0.5, within 0.5 " +
        "and 2 times, with the range -1.0 to -0.2 beside it; anchors and pins never respond. No small-business " +
        "estimate for sub-Saharan Africa was reachable; the all-customer mini-grid evidence brackets it, from about " +
        "-0.15 (Nepal micro-hydro) to about -0.9 (CrossBoundary Tanzania).",
    },
    read: (c) => {
      const v = c.value(PRICE_RESPONSE);
      return typeof v === "number" && v !== 0;
    },
    apply: (v, c) => edit(c, PRICE_RESPONSE, PRICE_RESPONSE_SCENARIO, v === false),
  },
  {
    id: "appliance-finance",
    group: "demand",
    label: "Appliance finance",
    state: "wired",
    keys: [APPLIANCE_FINANCE],
    choices: [
      { id: "off", label: "off" },
      { id: "paygo", label: "paygo" },
      { id: "mfi", label: "mfi" },
      { id: "operator-owned", label: "operator-owned" },
    ],
    source: {
      key: APPLIANCE_FINANCE,
      text: "Lukuyu et al. 2021",
      full: "D_uptake row 6b; Lukuyu et al. 2021 p.6, measured SSA: financed users only gain " +
        "15%, 35% or 65% by growth bundle in year 1, half in year 2 and a quarter from year 3. " +
        "Eligibility follows each activity's catalogue payment models; household entrepreneurs are unchanged.",
    },
    read: (c) => String(c.value(APPLIANCE_FINANCE) ?? "off"),
    apply: (v, c) => edit(c, APPLIANCE_FINANCE, v, v === "off"),
  },
  {
    id: "candidates-realised",
    group: "demand",
    label: "Candidates realised",
    state: "wired",
    keys: [CANDIDATES_REALISED],
    source: {
      key: CANDIDATES_REALISED,
      text: "scenario constants (D)",
      reader: "scenario constants",
      full: "Lever 3: on keeps the top 0, 1 or 2 uncommitted strong " +
        "candidates by v2's score in the low, central and high bundles, at 10%, 30% or 60% of their " +
        "variable throughput in years 1 to 3 and in full from year 4. D scenario constants, not " +
        "adoption probabilities; off keeps every strong candidate.",
    },
    read: (c) => c.value(CANDIDATES_REALISED) === "on",
    apply: (v, c) => edit(c, CANDIDATES_REALISED, "on", v === false),
  },
  {
    id: "growth",
    group: "demand",
    label: "Growth",
    state: "wired",
    keys: ["run.bundles"],
    choices: GROWTH,
    read: (c) => growthOf(c.params.bundles),
    apply: (v) => ({ bundles: v === "all" ? ["low", "central", "high"] : [String(v)] }),
  },
  {
    id: "unelectrified",
    group: "demand",
    label: "Treat the whole community as unelectrified",
    state: "wired",
    keys: [UNELECTRIFIED],
    read: (c) => c.value(UNELECTRIFIED) !== false,
    apply: (v, c) => edit(c, UNELECTRIFIED, v, v === true),
  },
  {
    // one persons per household for the community, demand and productive use: the census lookup by
    // default, the DHS 2022-23 province mean as the named sensitivity. One line on the board, which
    // is full at 1440 x 900: the source's hover says the rest
    id: "household-size",
    group: "demand",
    label: "Household size",
    state: "wired",
    keys: [HOUSEHOLD_SIZE],
    choices: [
      { id: "census", label: "Census" },
      { id: "dhs_2022_23", label: "DHS 2022-23" },
    ],
    source: {
      key: HOUSEHOLD_SIZE,
      text: "INE 2017 census",
      full:
        "One persons per household for blocks 2, 3 and 4, from " +
        "INE's 2017 census, the private-dwelling population over the households of the site's district (all " +
        "residences: the census by district has no urban and rural split), else the province with the site's " +
        "residence, else the country. The DHS 2022-23 mean of the site's province, the figure the demand used before, " +
        "is the named sensitivity. Where neither covers the country, each block keeps its own value. Credit INE, " +
        "under its Open License Agreement.",
    },
    read: (c) => (c.value(HOUSEHOLD_SIZE) === "dhs_2022_23" ? "dhs_2022_23" : "census"),
    apply: (v, c) => edit(c, HOUSEHOLD_SIZE, v, v === "census"),
  },
  {
    id: "household-library",
    group: "demand",
    label: "Household demand library",
    state: "wired",
    keys: [HOUSEHOLD_LIBRARY],
    source: {
      key: HOUSEHOLD_LIBRARY,
      text: "placeholder types (D)",
      reader: "placeholder types",
      full:
        "On, block 3 draws each household's desired level from the household demand library, " +
        "its household types, baskets and desired-service bridge. The types are placeholders (D): " +
        "one type, all households, whose basket is the default ladder's level shares for the region, so every " +
        "number is the default ladder's until admitted aggregates arrive, and only block 3's source and tag " +
        "change. No household record is served. Off draws from the default ladder as before.",
    },
    read: (c) => c.value(HOUSEHOLD_LIBRARY) === "on",
    apply: (v, c) => edit(c, HOUSEHOLD_LIBRARY, "on", v === false),
  },
  {
    // Chosen from a dropdown, here and on Demand's Electric cooking, the cases named as the tab
    // names them
    id: "ecooking",
    group: "demand",
    label: "Electric cooking",
    sub: "a sensitivity, not a forecast",
    state: "wired",
    dropdown: true,
    keys: [ECOOKING, ECOOKING_CASE],
    // the cases named as the tab names them, EPC spelled out
    choices: [
      { id: "off", label: "Off" },
      { id: "epc_stacking", label: "Electric pressure cookers beside other fuels" },
      { id: "full_electric_mixed", label: "Full electric, mixed menu" },
      { id: "measured_partial_use", label: "Measured partial use" },
      { id: "menu_events", label: "Menu events", milestone: "no recipe records admitted yet" },
    ],
    read: cookingCase,
    apply: cookingEdits,
  },
  {
    // The offer-labelled presets, D, sensitivities and not forecasts; with none, the share the user
    // enters on its Assumptions row, 0 until entered
    id: "ecooking-takeup",
    group: "demand",
    label: "Households cooking on electricity",
    sub: "while electric cooking is on",
    state: "wired",
    dropdown: true,
    enabledBy: "ecooking",
    keys: [ECOOKING_PRESET],
    // the presets' shares and names are the register's, read from the run's Assumptions row; these
    // stand in, with no share, until it loads. "None" keeps its own words: the register's says
    // "entered below", which is the drawer's layout
    choicesFrom: ECOOKING_PRESET,
    choices: [
      { id: "none", label: "Your own share, none until you enter one", ownLabel: true },
      { id: "cash_retail", label: "Cash retail, no programme" },
      { id: "appliance_finance", label: "Appliance finance with training" },
      { id: "subsidised_epc", label: "Free or subsidised electric pressure cookers with training" },
    ],
    shows: { key: ECOOKING_TAKEUP, label: "Your own share" },
    read: (c) => String(c.value(ECOOKING_PRESET) ?? "none"),
    apply: (v, c) => edit(c, ECOOKING_PRESET, v, v === "none"),
  },
  { id: "emobility", group: "demand", label: "Electric mobility charging", state: "planned", milestone: "later" },
  {
    id: "viability-gate",
    group: "demand",
    label: "Tariff-viability gate on productive loads",
    state: "planned",
    milestone: "later",
  },
  // Supply
  {
    id: "asset-ageing",
    group: "supply",
    label: "Asset ageing",
    state: "wired",
    keys: [ASSET_AGEING],
    source: {
      key: ASSET_AGEING,
      text: "ageing rates (D)",
      reader: "ageing rates",
      full: "PV cohorts at (1 - 0.006)^age; battery SOH = 1 - 0.20 × max(age/10, EFC/4500), " +
        "replaced at 0.80; binding design year 20. Off by default.",
    },
    read: (c) => c.value(ASSET_AGEING) === true,
    apply: (v, c) => edit(c, ASSET_AGEING, v, v === false),
  },
  { id: "diesel", group: "supply", label: "Diesel generator allowed", state: "locked" },
  {
    id: "mgpy",
    group: "supply",
    // The lexicon, part B (run.supply_engine)
    label: "Detailed sizing for the reported result",
    sub: "off in batches",
    state: "wired",
    keys: ["run.supply_engine"],
    // on: MicroGridsPy sizes and re-costs the verdict's point (or the loop runs on it);
    // off: block 6's LP alone, a batch run's default
    read: (c) => c.params.supply_engine !== "preview_only",
    apply: (v, c) =>
      v ? { supply_engine: c.params.supply_engine === "mgpy" ? "mgpy" : "preview" } : { supply_engine: "preview_only" },
  },
  {
    id: "solar-fallback",
    group: "supply",
    label: "Solar source when the EU's sunshine service is down",
    sub: "NASA POWER's year in its place; off, the run stops",
    state: "wired",
    keys: [SOLAR_FALLBACK],
    // off by default: a PVGIS that gives no year for ten minutes, or refuses the point, fails the
    // run rather than size it on another solar year
    source: {
      key: SOLAR_FALLBACK,
      text: "NASA POWER, hourly 2023",
      full:
        "NASA POWER's hourly 2023 irradiance and temperature at the point, turned into PV output by a simple model " +
        "(isotropic sky, NOCT cell temperature, PVGIS's 14% losses), tagged proxy. PVGIS's typical year, tagged " +
        "measured, is the default; with this off a PVGIS outage longer than ten minutes, or a point PVGIS refuses, " +
        "stops the run and says so.",
    },
    read: (c) => c.value(SOLAR_FALLBACK) === true,
    apply: (v, c) => edit(c, SOLAR_FALLBACK, v, v === false),
  },
  {
    // the plot-PV loop: on by default; a field and power house the chosen plot
    // does not hold re-run block 5 once for block 6's PV
    id: "plot-fit",
    group: "supply",
    // The lexicon, part B (block5.plot_fit_loop)
    label: "Size the plot for the sized solar array",
    sub: "re-runs the plot search once when the field does not fit",
    state: "wired",
    keys: [PLOT_FIT],
    source: {
      key: PLOT_FIT,
      text: "a design choice",
      full:
        "Block 5 sizes the power-house plot for a first guess of the PV, 1.5 times over. On, once block 6 has sized the PV on " +
        "both lenses, a field and power house (the larger lens's PV x 8 m2 a kWp x 1.5 spacing, plus 60 m2) the chosen plot " +
        "does not hold, or no plot at all, run the plot search again once with that PV. No plot of the full size within " +
        "500 m takes the largest the suitable ground holds and says how much land is short; no suitable cell within 500 m " +
        "takes a wider search, 1 km (a placeholder); nothing found there roots the network at the load centre and says " +
        "so. The PV is never cut to fit the land, and the Field plan gains a row to find it. On by default from the P1 " +
        "freeze; off, the plot is sized for the first guess alone.",
    },
    read: (c) => c.value(PLOT_FIT) !== false,
    apply: (v, c) => edit(c, PLOT_FIT, v, v === true),
  },
  {
    id: "pv-siting",
    group: "supply",
    label: "Fit the solar field on mapped open land",
    sub: "after the run, three plots ranked by cost; the run continues on the 1st",
    state: "wired",
    keys: [PV_SITING],
    source: {
      key: PV_SITING,
      text: "a design choice",
      full:
        "Off, the default, the power house stands on the plot finder's plot, sized at 8 m2 a kWp. On, once the run is " +
        "done, a job of its own fits the panels, fence, power house and access track on open land clear of trees, " +
        "buildings, roads, streams and low or steep ground, and ranks three plots at least 300 m apart by cost. When " +
        "the plots land, the run continues on the 1st: its power house, fitted fence and site works. The study's pages " +
        "never wait on the job, and a search too large for it keeps the preview's plot.",
    },
    read: (c) => c.value(PV_SITING) === true,
    apply: (v, c) => edit(c, PV_SITING, v, v === false),
  },
  { id: "staged", group: "supply", label: "Staged build: phase 1 now, expand on observed demand", state: "planned", milestone: "later" },
  { id: "shed", group: "supply", label: "Shed non-critical load before critical load", state: "planned", milestone: "later" },
  {
    // the wind reading: on by default and provisional; the hub-height mean at the
    // plot (the default reading) and on the windiest cell nearby (the optimistic case), each with
    // the entry rule, on Site and resource; each passing class is sized beside the PV on Supply
    id: "wind",
    group: "supply",
    label: "Wind reading at the hub",
    sub: "at the plot, and the windiest cell nearby as the optimistic case",
    state: "wired",
    keys: [WIND_OPTION],
    source: {
      key: WIND_OPTION,
      text: "Global Wind Atlas, ERA5 hours",
      full:
        "The Global Wind Atlas's 10 m and 50 m means at the atlas cell, carried by the power law to each turbine class's own " +
        "tower (5 kW on 18 m, 20 kW on 24 m, 50 kW on 36 m), and the solar typical year's hours scaled to each mean: ERA5's " +
        "10 m wind from PVGIS's typical year, or NASA POWER's 50 m wind where the solar year is NASA POWER's. Read at the cell " +
        "that holds the power-house plot (the default) and on the windiest cell within 2 km, at least 150 m from any building, " +
        "labelled the optimistic case. A class enters the sizing where its hub mean reaches 4.5 m/s. The towers, the threshold, " +
        "the distances and the generic turbine scenario are placeholders until researched values replace them. Wind is never " +
        "firm power. On by default and provisional until the wind sizing passes its validation; off, nothing is read.",
    },
    read: (c) => c.value(WIND_OPTION) !== false,
    apply: (v, c) => edit(c, WIND_OPTION, v, v === true),
  },
  {
    // the biomass reading: on by default and provisional; MapSPAM's cereal residues
    // and GLW4's cattle dung in the disk around the site, as tonnes and as a gasifier's and a
    // biogas genset's electricity a year, on Site and resource, sized in whole units on Supply
    id: "biomass",
    group: "supply",
    label: "Biomass reading",
    sub: "crop residues and cattle dung around the site",
    state: "wired",
    keys: [BIOMASS_OPTION],
    source: {
      key: BIOMASS_OPTION,
      text: "MapSPAM 2020, GLW4",
      full:
        "MapSPAM 2020's maize, rice, sorghum and millet tonnes and GLW4's cattle in a disk of the outline's equivalent radius " +
        "plus 5 km around its centre, each cell counted by its share inside the disk, as productive use reads its " +
        "catchments. Residues: the cereal tonnes times a residue ratio of 1.0, a recoverable share of 0.25, and 1.3 kg of " +
        "dry residue per kWh in a gasifier genset. Biogas: the heads times 10 kg of dung a day, 0.25 collected, 0.04 m3 of " +
        "biogas a kg and 1.8 kWh a m3, over the year. Every ratio is a placeholder until a researched value replaces it. " +
        "MapSPAM's tonnes are CC BY-SA 4.0 (IFPRI). On by default and provisional until the biomass sizing passes its " +
        "validation; off, nothing is read.",
    },
    read: (c) => c.value(BIOMASS_OPTION) !== false,
    apply: (v, c) => edit(c, BIOMASS_OPTION, v, v === true),
  },
  {
    // the seasonal residue limit: on by default and provisional; with the biomass
    // reading on, each crop's residue arrives at its GGCMI maturity day and keeps six calendar
    // months, and the gasifier genset burns only what has arrived and not yet expired, on the full
    // year
    id: "residue-season",
    group: "supply",
    label: "Seasonal residue limit",
    sub: "with the biomass reading: residues by harvest, kept six months",
    state: "wired",
    keys: [RESIDUE_SEASONAL],
    source: {
      key: RESIDUE_SEASONAL,
      text: "GGCMI Phase 3 calendar",
      full:
        "GGCMI Phase 3's rainfed crop calendars (Jaegermeyr et al. 2021, CC BY 4.0): each crop's residue in each MapSPAM cell is " +
        "released on its maturity day, a static, gap-filled growing period and not this year's observed harvest. A cohort " +
        "is usable from its arrival day and unusable from the same date six calendar months later, in the zero-loss scenario " +
        "(no storage loss rate is researched), and the gasifier genset burns only what has arrived and not yet expired, " +
        "cohort by cohort, on the full year. A crop with no calendar is left out with its reason. Dung keeps its annual " +
        "budget. Read only with the biomass reading on. On by default and provisional; off, the gasifier keeps its annual " +
        "fuel budget.",
    },
    read: (c) => c.value(RESIDUE_SEASONAL) !== false,
    apply: (v, c) => edit(c, RESIDUE_SEASONAL, v, v === true),
  },
  {
    // the hydro screening reading: on by default and provisional; Overture's mapped
    // streams within 5 km and the largest fall along each on GLO-30, on Site and resource; a scheme
    // is sized only once its user confirms it
    id: "hydro",
    group: "supply",
    label: "Hydro reading",
    sub: "mapped streams near the site and their fall",
    state: "wired",
    keys: [HYDRO_OPTION],
    source: {
      key: HYDRO_OPTION,
      text: "Overture water lines, Copernicus GLO-30",
      full:
        "Overture's water lines within 5 km of the outline, class river or stream and not marked intermittent, each " +
        "sampled every 30 m on Copernicus GLO-30 with a 90 m running median, and the largest fall over at most 1 km of " +
        "one line in its drawn direction: a mapped head on a surface model, never a surveyed one. A line carries no flow, " +
        "so no kW is estimated until the reaches with RiverATLAS's discharge. Every setting is a placeholder until a " +
        "researched value replaces it. On by default and provisional; a hydro scheme is sized only on one its user confirms. " +
        "Off, nothing is read.",
    },
    read: (c) => c.value(HYDRO_OPTION) !== false,
    apply: (v, c) => edit(c, HYDRO_OPTION, v, v === true),
  },
  {
    // the tool proposes a river reach, on by default: with the hydro reading on, the reaches
    // are ranked and numbered and the first proposed, sized beside the run when it passes every
    // test of the screening; the user's confirmation still makes it the run's sizing
    id: "hydro-propose",
    group: "supply",
    label: "Propose a river reach",
    sub: "rank the reaches near the site and size the first beside the run",
    state: "wired",
    keys: [HYDRO_PROPOSE],
    source: {
      key: HYDRO_PROPOSE,
      text: "HydroRIVERS, RiverATLAS, Copernicus GLO-30",
      full:
        "With the hydro reading on, the reaches within 5 km are ranked: those that pass every test of the screening first, by " +
        "the power their driest flow would give, then by fall; then those the data can't test, by fall and nearest first; then " +
        "those that fail a test. They are numbered 1 to N and the first is proposed. If it passes, it is sized beside the run on " +
        "the river data's driest month, a provisional flow, beside the run; confirming it, or entering a measured flow, submits " +
        "it for comparison with the run's other supply options. If it doesn't pass, or its rating is outside the 1 to 1,000 kWe " +
        "the cost model prices, one sentence says why and what it needs. On by default; off, the reaches are listed as before.",
    },
    read: (c) => c.value(HYDRO_PROPOSE) === true,
    apply: (v, c) => edit(c, HYDRO_PROPOSE, v, v === false),
  },
  { id: "other-resources", group: "supply", label: "Micro-hydro sizing", state: "planned", milestone: "later" },
  {
    // block 3's safety margin served on top of the meters' load, off by default until the 10% has a
    // public source: off, both engines serve the meters' load and the network's losses; on, block
    // 3's margin on top, its value on block 3's row
    id: "safety-margin",
    group: "supply",
    label: "Safety margin on the load",
    state: "wired",
    keys: [SAFETY_MARGIN],
    source: {
      key: SAFETY_MARGIN,
      text: "no public source yet",
      full:
        "A safety margin, 10% by default, on the energy block 6 sees, tagged default until a " +
        "public source is pinned. Off, the default, block 6 and MicroGridsPy serve the meters' load " +
        "and the network's losses. On, they serve block 3's margin on top of the meters' load; its value is set on " +
        "block 3's Assumptions row. Blocks 7, 8 and 9 read the load without it either way.",
    },
    read: (c) => c.value(SAFETY_MARGIN) === true,
    apply: (v, c) => edit(c, SAFETY_MARGIN, v, v === false),
  },
  {
    id: "power-floor",
    group: "supply",
    label: "Power floor on the inverter and generator",
    sub: "the night-time peak of what the supply serves",
    state: "wired",
    keys: [POWER_FLOOR],
    source: {
      key: POWER_FLOOR,
      text: "a design choice",
      full:
        "On, the default, the battery inverter-charger and the generators carry at least the design year's " +
        "night-time peak of what the supply serves, over the hours of the day with zero PV output on every day of the " +
        "site's typical year; PV counts for none of it. The households' part is lifted by block 3's " +
        "coincidence factor only with the coincidence uplift on, off by default. Off, block 6 sizes " +
        "as before and the Supply page shows the floor beside the sizes. MicroGridsPy's sizing is checked " +
        "against the floor, not sized on it.",
    },
    read: (c) => c.value(POWER_FLOOR) !== false,
    apply: (v, c) => edit(c, POWER_FLOOR, v, v === true),
  },
  {
    // block 3's coincidence factor on the power floor, its own switch, off by default until the
    // factor has a source: off, the factor is 1 at every site
    id: "floor-coincidence",
    group: "supply",
    label: "Coincidence uplift on the power floor",
    state: "wired",
    keys: [FLOOR_COINCIDENCE],
    source: {
      key: FLOOR_COINCIDENCE,
      text: "no source yet",
      full:
        "A coincidence factor by connected households, 1.6 at 20 or fewer, 1.0 from 200, " +
        "log-linear between, a placeholder table. On, the power floor lifts the households' part of the load by " +
        "it. Off, the default until the factor has a source, the factor is 1 at every site and the " +
        "floor is the night-time peak of what the supply serves; the Supply page still names block 3's factor.",
    },
    read: (c) => c.value(FLOOR_COINCIDENCE) === true,
    apply: (v, c) => edit(c, FLOOR_COINCIDENCE, v, v === false),
  },
  {
    id: "reliability",
    group: "supply",
    label: "Reliability target",
    state: "wired",
    keys: [RELIABILITY],
    // the custom value is block 6's own, shown here and changed on its Assumptions row; the country
    // preset is not built
    choices: [
      { id: "country", label: "Country preset", milestone: "later · reliability and regulator rules" },
      { id: "custom", label: "Custom" },
    ],
    shows: { key: RELIABILITY, label: "Unmet energy" },
    read: () => "custom",
    apply: () => ({}),
  },
  {
    id: "regret",
    group: "supply",
    label: "Size on P10, P50 and P90 demand with regret",
    state: "planned",
    milestone: "not yet scheduled",
  },
  // Network
  {
    id: "mv",
    group: "network",
    label: "MV backbone when LV cannot reach",
    state: "wired",
    keys: [MV],
    // on: automatic (or the MV design forced in the drawer); off: the LV-only network
    read: (c) => c.value(MV) !== "lv_only",
    apply: (v, c) => {
      const now = c.value(MV);
      if (v) return edit(c, MV, now === "mv" ? "mv" : "automatic", now !== "mv");
      return edit(c, MV, "lv_only", false);
    },
  },
  {
    id: "cap",
    group: "network",
    label: "Connection cost cap, investor lens",
    state: "wired",
    keys: [CAP_ON, CAP_USD],
    // on, the default: by each lens's operating model, on for the investor's private ones and
    // off for the planner's public one (block 7); off: no cap on either lens
    read: (c) => (c.params.assumptions ?? {})[CAP_ON] !== false,
    apply: (v, c) => edit(c, CAP_ON, false, v === true),
  },
  {
    // a mapped LV line the route follows, off by default: off, its cable, poles and trench are
    // bought as new, since a mapped line is often the utility's; on, a brownfield site's own
    // network is reused at no cost
    id: "reuse-lv",
    group: "network",
    label: "Reuse mapped LV lines at no cost",
    state: "wired",
    keys: [REUSE_LV],
    read: (c) => c.value(REUSE_LV) === true,
    apply: (v, c) => edit(c, REUSE_LV, v, v === false),
  },
  {
    id: "three-phase",
    group: "network",
    label: "Three-phase feeders where a mill needs them",
    state: "planned",
    milestone: "later · meters, poles and phases",
  },
  {
    id: "meter",
    group: "network",
    label: "Meter",
    state: "planned",
    milestone: "later · meters, poles and phases",
    choices: [
      { id: "house", label: "House meter" },
      { id: "split", label: "Split prepaid" },
      { id: "cabinet", label: "Pole cabinet" },
    ],
  },
  { id: "grid-compatible", group: "network", label: "Grid-compatible build", state: "planned", milestone: "not yet scheduled" },
  {
    id: "clusters",
    group: "network",
    label: "Link neighbouring settlements by MV",
    sub: "clusters",
    state: "planned",
    milestone: "unscheduled · clusters · no established method",
  },
  {
    id: "no-go",
    group: "network",
    label: "Reroute around no-go zones drawn on the map",
    state: "planned",
    milestone: "later",
  },
  // Money
  { id: "lenses", group: "money", label: "Planner and investor lenses in one run", state: "locked" },
  {
    id: "rate-scenarios",
    group: "money",
    label: "Discount-rate scenarios",
    sub: "Five real rates on the headline's fixed design",
    state: "wired",
    keys: [RATE_SCENARIOS],
    read: (c) => Boolean(c.value(RATE_SCENARIOS) ?? true),
    apply: (v, c) => edit(c, RATE_SCENARIOS, Boolean(v), Boolean(v)),
    source: {
      key: RATE_SCENARIOS,
      text: "what-if rates",
      reader: "what-if rates",
      full: "6%, 10%, 12.06% and a 15.6% stress case, real per year. Block 9 only, at the headline's affordable-tariff " +
        "design, without sizing the plant again. On by default. " +
        "Your country's own rate is an input: fill ws10.country_rate_real in the Assumptions and it joins the table.",
    },
  },
  {
    // block 9's regulated tariff, computed in every run, beside the headline on
    // Business and in the report; on by default
    id: "regulator",
    group: "money",
    label: "Regulated tariff line",
    sub: "a generic comparator, not a regulator's approval",
    state: "view",
    view: "regulator",
  },
  {
    id: "instalments",
    group: "money",
    label: "Connection fee in instalments",
    state: "elsewhere",
    where: "Demand",
    note:
      "Set on Demand, the offer: the instalment months (0 to 60, none by default), with the household's " +
      "upfront and monthly payments shown there and in the report",
  },
  {
    id: "shs-eligibility",
    group: "money",
    label: "Solar home kit eligibility",
    state: "wired",
    keys: ["block9.shs_eligibility"],
    read: (c) => c.value("block9.shs_eligibility") === true,
    apply: (v, c) => edit(c, "block9.shs_eligibility", v, v === false),
    source: {
      key: "block9.shs_eligibility",
      text: "product facts",
      reader: "kit makers' product facts",
      full: "Off by default (D), keeping the nearest-label proxy. " +
        "On, compare kits only with sourced product facts and passing tests for the exact reference service. " +
        "Missing facts mean not established; today no kit is established.",
    },
  },
  {
    id: "instrument-scenario",
    group: "money",
    label: "Dated grant and loan ledgers",
    sub: "Contract inputs in Assumptions; missing terms leave the scenario not computed.",
    state: "wired",
    keys: [INSTRUMENT_SCENARIO],
    choices: [
      { id: "none", label: "none" },
      { id: "rbf", label: "DARES-type RBF" },
      { id: "vgf", label: "viability-gap grant" },
      { id: "concessional", label: "concessional debt" },
      { id: "guarantee", label: "guarantee" },
      { id: "hedge", label: "currency hedge" },
      { id: "combined", label: "combined" },
    ],
    read: (c) => String(c.value(INSTRUMENT_SCENARIO) ?? "none"),
    apply: (v, c) => edit(c, INSTRUMENT_SCENARIO, v, v === "none"),
    source: {
      key: INSTRUMENT_SCENARIO,
      text: "contract receipts",
      reader: "contract receipts",
      full: "Dated contract receipts counted once, with DARES 80/20 timing only for DARES-type RBF. Nine blank contract inputs are U. Default none.",
    },
  },
  // block 9's de-risking toggles: each one's effect is computed in every run and shown on Closing
  // the gap, with placeholder deltas
  { id: "capital-grant", group: "money", label: "Capital grant", ...onClosingTheGap("the viability-gap grant, a share of the initial capex") },
  { id: "rbf", group: "money", label: "Results-based grant per connection", ...onClosingTheGap("results-based financing per connection") },
  {
    id: "concessional",
    group: "money",
    label: "Concessional debt and guarantee",
    ...onClosingTheGap("concessional debt for a tranche and a partial credit guarantee"),
  },
  {
    id: "finance",
    group: "money",
    label: "Finance",
    state: "planned",
    milestone: "later",
    choices: [
      { id: "corporate", label: "Corporate" },
      { id: "project", label: "Single-site project finance" },
      { id: "spv", label: "Portfolio SPV" },
    ],
  },
  { id: "arrival", group: "money", label: "Grid arrives in year N, as a scenario", state: "planned", milestone: "later" },
  {
    id: "tax-carbon",
    group: "money",
    label: "Tax and duty exemption · carbon revenue",
    state: "planned",
    milestone: "not yet scheduled",
  },
  // Data and sharing
  {
    id: "commercial",
    group: "data",
    label: "Commercial use",
    sub: "turns off census, DHS and RWI layers",
    state: "planned",
    milestone: "not yet scheduled",
  },
  { id: "keyed", group: "data", label: "Keyed sources when a key is present", state: "planned", milestone: "keyed sources" },
  { id: "reuse-edits", group: "data", label: "Reuse other users’ map edits at this site", state: "planned", milestone: "later" },
  {
    id: "share-meters",
    group: "data",
    label: "Share this site’s meter data",
    sub: "later recalibrates the demand library",
    state: "planned",
    milestone: "later",
  },
  { id: "outline-desk", group: "data", label: "Outline desk-based values in amber", state: "planned", milestone: "not yet scheduled" },
  {
    // the one-year solar yield's P50 to P99 beside the typical year, on by default: off, block 5
    // reports no probability label; either way block 6 sizes on the typical year and no number
    // moves
    id: "solar-uncertainty",
    group: "data",
    label: "Solar yield P50 to P99",
    state: "wired",
    keys: [SOLAR_UNCERTAINTY],
    source: {
      key: SOLAR_UNCERTAINTY,
      text: "PVGIS, 19 years",
      full:
        "Beside the typical year the PV is sized on, the one-year yield exceeded in 50, 90, 95 and 99% of years (P90 the " +
        "10th percentile): from PVGIS-SARAH3's 19 years (2005 to 2023), normal from PVGIS's SD_y, and, labelled apart, " +
        "with 5% satellite, 2% model and 2% loss uncertainty added (tagged " +
        "default). Reports only: off, no probability label is shown, and either way block 6 sizes on the typical year.",
    },
    read: (c) => c.value(SOLAR_UNCERTAINTY) !== false,
    apply: (v, c) => edit(c, SOLAR_UNCERTAINTY, v, v === true),
  },
  {
    // block 9's Monte Carlo band of the capital gap per connection, beside the headline's point on
    // Business and in the report's key box
    id: "range",
    group: "data",
    label: "Verdict as a range, P10 to P90",
    sub: "block 9's Monte Carlo band beside the subsidy",
    state: "view",
    view: "range",
  },
  {
    // Business's money tiles and the report's tariff section in the country's currency at block 9's
    // year-0 rate, the USD beside each amount; off by default, a display row beside the verdict's
    // range (the Money section is full at 1440 x 900)
    id: "local-currency",
    group: "data",
    label: "Money in local currency",
    sub: "at the year-0 exchange rate, the USD beside",
    state: "view",
    view: "local",
  },
  // the debt's currency, beside the money view: Money is full at 1440 x 900, the reason the
  // local-currency view sits here too
  {
    id: "debt-currency",
    group: "data",
    label: "The debt's currency",
    sub: "Local needs the country's local lending rate; none has one yet, so it stays hard, with a note.",
    state: "wired",
    keys: [DEBT_CURRENCY],
    choices: [
      { id: "hard", label: "hard currency" },
      { id: "local", label: "local currency" },
      { id: "hard_hedged", label: "hard, hedged" },
    ],
    read: (c) => String(c.value(DEBT_CURRENCY) ?? "hard"),
    apply: (v, c) => edit(c, DEBT_CURRENCY, v, v === "hard"),
    source: {
      key: DEBT_CURRENCY,
      text: "placeholder rates (D)",
      reader: "placeholder rates",
      full:
        "Hard by default, today's. Local services the debt in local currency at the country table's local_lending_rate_real, " +
        "refused with a note where the country has none. Hard, hedged adds finance.hedge_cost_points (5 points, a placeholder) to the debt rate. " +
        "Either one sets aside the currency hedge toggle, with a note on Closing the gap.",
    },
  },
  {
    id: "national-plan",
    group: "data",
    label: "Check the verdict against the national plan",
    state: "planned",
    milestone: "later",
  },
];

export const PRESETS = ["Developer screening", "Planner: serve everyone", "Programme design", "Lender check", "Custom"];
export const PRESETS_MILESTONE = "later";

export function wired(): WiredSwitch[] {
  return SWITCHES.filter((s): s is WiredSwitch => s.state === "wired");
}

// --- what a change re-runs, from the run graph, by the server's rule ---------------------

const RUN_PREFIXES = new Set(["offer", "supply", "run"]);

function readsEdit(edits: string[], key: string): boolean {
  return edits.some((e) => (e.endsWith("*") ? key.startsWith(e.slice(0, -1)) : key === e));
}

/** The steps whose key reads `key`: gisele.core.graph.readers, on block 6's LP (the
 * engine's own switch re-keys the sizing steps on either engine). */
export function readersOf(g: GraphExport, key: string): string[] {
  const [prefix, ...rest] = key.split(".");
  const name = rest.join(".");
  const inputs = new Map(g.inputs.map((i) => [i.id, i]));
  const out: string[] = [];
  for (const n of g.nodes) {
    for (const id of n.inputs) {
      if (id === "derived.engine" && key !== "run.supply_engine") continue;
      const inp = inputs.get(id);
      if (!inp) continue;
      let hit: boolean;
      if (RUN_PREFIXES.has(prefix)) {
        const field = prefix === "offer" ? "offer" : prefix === "supply" ? "supply" : name;
        hit = inp.params.includes(field);
        if (prefix === "supply" && id === "run.configuration") hit = name === "configuration";
      } else {
        hit = readsEdit(inp.edits, key);
      }
      if (hit) {
        out.push(n.id);
        break;
      }
    }
  }
  return out;
}

/** Every step whose key can change when the steps in `start` change: through the keyed
 * upstream and soft edges and the upstream of derived inputs (gisele.core.graph.downstream),
 * in the graph's order. */
export function downstreamOf(g: GraphExport, start: string[]): string[] {
  const edges = new Map<string, Set<string>>(g.nodes.map((n) => [n.id, new Set<string>()]));
  const inputs = new Map(g.inputs.map((i) => [i.id, i]));
  for (const n of g.nodes) {
    for (const d of [...n.key_upstream, ...n.key_soft]) edges.get(d)?.add(n.id);
    for (const i of n.inputs) for (const d of inputs.get(i)?.upstream ?? []) edges.get(d)?.add(n.id);
  }
  const seen = new Set(start);
  const todo = [...start];
  while (todo.length) {
    const cur = todo.pop() as string;
    for (const nxt of [...(edges.get(cur) ?? [])].sort()) {
      if (!seen.has(nxt)) {
        seen.add(nxt);
        todo.push(nxt);
      }
    }
  }
  return g.nodes.map((n) => n.id).filter((id) => seen.has(id));
}

/** What a change to any of `keys` re-runs, in the graph's order. */
export function rerunsOf(g: GraphExport, keys: string[]): string[] {
  return downstreamOf(g, [...new Set(keys.flatMap((k) => readersOf(g, k)))]);
}

/** The pages the steps fill, in the rail's order, by the graph's page titles. */
export function pagesOf(g: GraphExport, steps: string[]): string[] {
  const wanted = new Set(g.nodes.filter((n) => steps.includes(n.id) && n.page).map((n) => n.page as string));
  return Object.keys(g.pages)
    .filter((p) => wanted.has(p))
    .map((p) => g.pages[p]);
}

/** "supply, network, costs and business model". */
export function inWords(items: string[]): string {
  const xs = items.map((s) => s.toLowerCase());
  if (xs.length === 0) return "nothing";
  if (xs.length === 1) return xs[0];
  return `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
}
