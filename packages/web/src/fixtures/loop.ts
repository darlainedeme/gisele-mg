// The affordability loop's three outcomes as the API writes them (gisele.api.affordability,
// affordability/7), trimmed to the fields page 10 reads. The Python tests check the API produces
// each status; these fixtures check the page renders each one.

import type { Rec } from "../pages/common";

export const fixedPoint: Rec = {
  site_id: "s_fixture",
  mode: "cost_reflective",
  status: "fixed_point",
  reason: null,
  message: null,
  passes: [
    { pass: 0, tariff_usd_kwh: 0.14, cost_reflective_usd_kwh: 0.555 },
    { pass: 1, tariff_usd_kwh: 0.555, cost_reflective_usd_kwh: 0.591 },
    { pass: 2, tariff_usd_kwh: 0.588, cost_reflective_usd_kwh: 0.587 },
  ],
  fixed_point: { tariff_usd_kwh: 0.587, households: { p10: 137, p50: 148, p90: 162 } },
};

export const neverMeet: Rec = {
  site_id: "s_fixture",
  mode: "cost_reflective",
  status: "never_meet",
  reason: "above_ceiling",
  message: "price and uptake never meet: at USD 1.500/kWh the cost needs USD 2.649/kWh",
  verdict:
    "No tariff up to USD 1.500/kWh, the top of block 3's curve, covers cost: the gap still narrows there, where the system needs USD 2.649/kWh, USD 1.149/kWh above the tariff.",
  passes: [{ pass: 0, tariff_usd_kwh: 0.14, cost_reflective_usd_kwh: 1.815 }],
  least_gap: { tariff_usd_kwh: 1.5, gap_usd_kwh: 1.149, cost_reflective_usd_kwh: 2.649 },
};

// never meets, read by the least-subsidy search (affordability/10): the subsidy per connection is
// smallest at the top of block 3's curve and still falls
export const neverMeetSubsidy: Rec = {
  site_id: "s_fixture",
  mode: "cost_reflective",
  status: "never_meet",
  reason: "above_ceiling",
  message: "price and uptake never meet: at USD 1.500/kWh the cost needs USD 3.869/kWh",
  verdict: "No tariff up to the top of block 3's curve covers cost.",
  statement: {
    id: "least_subsidy",
    where: "ceiling",
    tariff_usd_kwh: 1.5,
    stable: false,
    end: "ceiling",
    second_usd_kwh: null,
    flat: false,
    near_usd_kwh: [1.20711, 1.5],
    tie_share: 0.1,
    passes: null,
  },
  verdict_supply: { kind: "least_subsidy", tariff_usd_kwh: 1.5, on: "pass" },
  passes: [{ pass: 0, tariff_usd_kwh: 0.1039, cost_reflective_usd_kwh: 1.937 }],
  least_subsidy: {
    tariff_usd_kwh: 1.5,
    subsidy_pv_per_connection_usd: 1162.52,
    gap_usd_kwh: 2.36861,
    cost_reflective_usd_kwh: 3.86861,
    searched_usd_kwh: [0.01, 1.5],
    stable: false,
    end: "ceiling",
    second: null,
    flat: false,
    near_usd_kwh: [1.20711, 1.5],
    tie_share: 0.1,
    at: { tariff_usd_kwh: 1.5, subsidy_pv_per_connection_usd: 1162.52, cost_reflective_usd_kwh: 3.86861 },
  },
};

// the same, the headline bounded by the affordable tariff: the smallest subsidy at or below it, and
// the whole range's smallest as the second line
export const neverMeetBounded: Rec = {
  ...neverMeetSubsidy,
  statement: {
    id: "least_subsidy",
    where: "affordable",
    tariff_usd_kwh: 0.5346,
    stable: false,
    end: "ceiling",
    second_usd_kwh: null,
    flat: false,
    near_usd_kwh: [0.4801, 0.5346],
    tie_share: 0.1,
    passes: null,
    connection_share_p50: 0.4529,
    bound_usd_kwh: 0.5346,
    unbounded: { where: "ceiling", tariff_usd_kwh: 1.5, end: "ceiling", flat: false, near_usd_kwh: [1.46681, 1.5] },
  },
  verdict_supply: { kind: "least_subsidy", tariff_usd_kwh: 0.5346, on: "pass" },
  least_subsidy: {
    tariff_usd_kwh: 0.5346,
    subsidy_pv_per_connection_usd: 769.03,
    gap_usd_kwh: 0.67318,
    cost_reflective_usd_kwh: 1.20778,
    searched_usd_kwh: [0.01, 1.5],
    bound_usd_kwh: 0.5346,
    bound_basis:
      "at or below USD 0.535/kWh, the affordable tariff, the highest tariff on block 3's curve at which at least 50% of all the households in the polygon still connect (P50)",
    end: "ceiling",
    flat: false,
    second: null,
    near_usd_kwh: [0.4801, 0.5346],
    tie_share: 0.1,
    unbounded: {
      tariff_usd_kwh: 1.5,
      subsidy_pv_per_connection_usd: 211.88,
      gap_usd_kwh: 0.26748,
      connection_share_p50: 0.4025,
      where: "ceiling",
      end: "ceiling",
    },
    at: { tariff_usd_kwh: 0.5346, subsidy_pv_per_connection_usd: 769.03, cost_reflective_usd_kwh: 1.20778 },
  },
};

export const neverMeetHeadline: Rec = {
  ...neverMeetBounded,
  // the words with no figure say only why no tariff covers cost until the second line lands
  verdict: "No tariff covers cost: use falls faster than tariff rises.",
  statement: { ...(neverMeetBounded.statement as Rec), unbounded: null, range: "pending" },
  least_subsidy: {
    ...(neverMeetBounded.least_subsidy as Rec),
    unbounded: null,
    range: "pending",
    curve: [{ tariff_usd_kwh: 0.5346, subsidy_pv_per_connection_usd: 769.03, from: "grid" }],
    scan: [{ pass: 3, tariff_usd_kwh: 0.5346 }],
  },
};

// its second line, the output of `affordability_range`
export const rangeOutput: Rec = {
  site_id: "s_fixture",
  status: "computed",
  unbounded: (neverMeetBounded.least_subsidy as Rec).unbounded,
  statement: (neverMeetBounded.statement as Rec).unbounded,
  where: "ceiling",
  curve: [{ tariff_usd_kwh: 1.5, subsidy_pv_per_connection_usd: 211.88, from: "grid" }],
  scan: [{ pass: 4, tariff_usd_kwh: 1.5 }],
};

// block 7 found no design: affordability/25's label
export const noNetwork: Rec = {
  site_id: "s_fixture",
  mode: "cost_reflective",
  status: "infeasible",
  reason: "block7",
  code_version: "affordability/25",
  message:
    "not computed: no feasible network for this outline: no feeder count passes the checks; nor does an MV backbone",
  infeasible: {
    step: "block7",
    title: "Network design",
    page: "network",
    reason: "no feeder count passes the checks; nor does an MV backbone",
    tariff_usd_kwh: null,
    label: "not computed: no feasible network for this outline",
  },
};

export const infeasible: Rec = {
  site_id: "s_fixture",
  mode: "cost_reflective",
  status: "infeasible",
  reason: "block9",
  message:
    "infeasible: business model (block9) could not compute: TypeError: int() argument must be a string, a bytes-like object or a real number, not 'NoneType'",
  infeasible: {
    step: "block9",
    title: "Business model",
    page: "business",
    reason: "TypeError: int() argument must be a string, a bytes-like object or a real number, not 'NoneType'",
    tariff_usd_kwh: null,
  },
  passes: [],
};

export const fixedOffer: Rec = {
  site_id: "s_fixture",
  mode: "fixed_offer",
  status: "fixed_offer",
  message: "fixed-offer mode: the gap at the offer, no loop",
};
