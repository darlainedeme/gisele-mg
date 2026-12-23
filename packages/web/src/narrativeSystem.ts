// The narrative block's figures for Resources and site, Supply and Business model: The second
// sentence pass for pages 5 to 13, the rows bound to the fields the run stores. Each figure is read
// where the page's own tables read it, and a figure the run does not hold is left out, so fill()
// drops its sentence. Four are Not held on purpose (the rank of the sun and the wind among
// comparable places, the drawn PV layout's panels and area): the two ranks fill an empty clause,
// the layout's two drop the sentence.

import { annualTotal } from "./pages/businessData";
import { fmt, fmtGrouped, fmtShare } from "./components/Num";
import type { Values } from "./narrative";
import { at, num, powerHouse, str, type Rec } from "./pages/common";
import { classesOf, placementWhere, placementsOf, windOf } from "./pages/windReading";
import { reachesOf } from "./pages/hydroReaches";
import { criticalOf } from "./pages/supplyCritical";
import { biomassOf } from "./pages/biomassReading";
import { deskLabel, fieldWords } from "./pages/fieldPlanContent";
import type { Study } from "./study";
import { minimumCoverWords } from "./viewLines";

/** Block 9's year-by-year table, by column, as the Business page reads it. */
export type Annual = Record<string, (number | string | null)[]>;

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const ok = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const n0 = (v: unknown) => (ok(v) ? fmt(v, 0) : null);
const n1 = (v: unknown) => (ok(v) ? fmt(v, 1) : null);
const n2 = (v: unknown) => (ok(v) ? fmt(v, 2) : null);
const grouped = (v: unknown) => (ok(v) ? fmtGrouped(v) : null);
const share = (v: unknown) => (ok(v) ? fmtShare(v) : null);
const usd = (v: unknown) => (ok(v) ? fmt(v, Math.abs(v) < 10 ? 3 : 0) : null);
const sum = (xs: unknown): number | null => (Array.isArray(xs) && xs.length ? xs.reduce((s: number, x) => s + (ok(x) ? x : 0), 0) : null);
/** "a, b and c" */
const list = (xs: string[]): string | null => (xs.length ? (xs.length === 1 ? xs[0] : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`) : null);
const p50 = (o: unknown): number | null => {
  if (ok(o)) return o;
  const v = (o as Rec | null | undefined)?.p50 ?? (o as Rec | null | undefined)?.value;
  return ok(v) ? v : null;
};

export const FIXED_FIGURES_HELD = false;

/** The dated country comparisons on Sun, Wind, Water and Biomass hold for Mozambique only: an
 * empty gate there, none elsewhere, so the sentence drops for any other country (FILL_RULES 13),
 * and everywhere while the hold stands. */
export function inMozambique(study: Study, held = FIXED_FIGURES_HELD): string | null {
  if (held) return null;
  return study.site?.site?.country?.value === "MOZ" ? "" : null;
}

// ---------------------------------------------------------------- Resources and site

/** The turbine class the sentence names: the one block 6's wind record builds, else the tallest
 * (each class stands on its own tower). */
function namedClass(study: Study, plot: Rec): Rec | null {
  const cls = classesOf(plot);
  if (!cls.length) return null;
  const b6 = (study.blocks.block6 ?? study.blocks.block6_preview) as Rec | undefined;
  const built = str(b6, "wind", "default", "turbine_class");
  return cls.find((c) => built && c.turbine_class === built) ?? [...cls].sort((a, b) => Number(b.hub_m ?? 0) - Number(a.hub_m ?? 0))[0];
}

function windValues(study: Study): Values {
  const w = windOf(study.blocks.block5);
  if (!w) return {};
  const places = placementsOf(w);
  const plot = places.find((p) => p.placement === "plot");
  const windiest = places.find((p) => p.placement === "windiest");
  const c = plot ? namedClass(study, plot) : null;
  const cls = plot ? classesOf(plot) : [];
  const threshold = Number((cls[0]?.entry as Rec | undefined)?.threshold_ms ?? Number.NaN);
  const passing = cls.filter((x) => (x.entry as Rec | undefined)?.passes === true).map((x) => String(x.turbine_class));
  return {
    wind_speed_m_s: n2(num(c, "hub_mean_ms")),
    hub_height_m: n0(num(c, "hub_m")),
    // the optimistic case always says so (placementName's rule)
    wind_location_summary: windiest ? `the windiest cell nearby (optimistic case), ${placementWhere(windiest)}` : null,
    wind_screen_result: cls.length && ok(threshold)
      ? passing.length
        ? `a pass for the ${list(passing)} ${passing.length === 1 ? "class, which reaches" : "classes, which reach"} ${fmt(threshold, 1)} m/s at its own tower`
        : `no pass: no turbine class reaches ${fmt(threshold, 1)} m/s at its own tower`
      : null,
    wind_rank_clause: "",
  };
}

function waterValues(study: Study): Values {
  const b5 = study.blocks.block5 as Rec | undefined;
  const r = reachesOf(b5);
  if (!r) return {};
  const proposal = (r.proposal ?? null) as Rec | null;
  const confirmed = ok(r.confirmed_reach) ? r.confirmed_reach : null;
  const id = confirmed ?? (ok(proposal?.reach_id) ? (proposal?.reach_id as number) : null);
  const reach = ((r.reaches ?? []) as Rec[]).find((x) => x.reach_id === id);
  const scheme = ((r.schemes ?? []) as Rec[]).find((x) => x.reach_id === id);
  const own = num(b5, "parameters", "hydro_natural_flow_m3s");
  const flow = own !== null && own > 0 ? own : num(reach, "flow", "lowest_month_m3s");
  const gross = num(scheme, "gross_head_m");
  const kept = num(scheme, "retained_head");
  const days = sum(scheme?.available_kw);
  // the second wording, only where the reach's own figures are not held: how many reaches the river
  // map gives within the run's radius, and how many pass the first checks
  const held = id !== null && flow !== null && gross !== null && kept !== null;
  const radius = num(r, "radius_km");
  const counted = num(r, "counted") ?? (Array.isArray(r.reaches) ? (r.reaches as unknown[]).length : null);
  return {
    no_reach: held ? null : "",
    n_reaches: counted !== null ? fmt(counted, 0) : null,
    within_radius: radius !== null ? ` within ${fmt(radius, 0)} km of the site` : "",
    n_pass: n0(num(r, "admitted")),
    dry_flow_m3_s: id !== null ? n2(flow) : null,
    net_head_m: gross !== null && kept !== null ? n1(gross * kept) : null,
    hydro_capacity_kw: n1(num(scheme, "rating_kw")),
    hydro_annual_kwh: days !== null ? grouped(days * 24) : null,
  };
}

// a figure of a hundred or more with its thousands and no decimal, a smaller one to one decimal
const big = (v: number | null): string | null => (v === null ? null : v >= 100 ? fmtGrouped(v) : fmt(v, 1));

/** Residues by season: the crops whose residue the seasonal limit counts, the largest by dry
 * residue, and the electricity they could give a year, as the tab's own table labels it. */
function residueValues(study: Study): Values {
  const season = at(biomassOf(study.blocks.block5), "residues", "season") as Rec | undefined;
  const cohorts = ((at(season, "cohorts") ?? []) as Rec[]).filter((c) => typeof c.crop === "string");
  if (!cohorts.length) return {};
  const top = [...cohorts].sort((a, b) => (num(b, "residue_t") ?? 0) - (num(a, "residue_t") ?? 0))[0];
  const kwh = num(season, "kwh_year");
  return {
    n_crops: fmt(new Set(cohorts.map((c) => c.crop)).size, 0),
    top_crop: String(top.crop),
    top_crop_t: big(num(top, "residue_t")),
    residue_mwh: kwh !== null ? big(kwh / 1000) : null,
  };
}

/** Cells left out: the share of the plot finder's cells it left out, and the rule that left out the
 * most, each cell counted once by the first rule that excludes it. */
function cellsLeftOutValues(study: Study): Values {
  const b = study.blocks.block5 as Rec | undefined;
  const by = (at(b, "grid", "excluded_by") ?? {}) as Record<string, number>;
  const total = num(b, "grid", "cells");
  const rows = Object.entries(by).filter(([, v]) => ok(v) && v > 0).sort((a, x) => x[1] - a[1]);
  if (!rows.length || !total) return {};
  const out = rows.reduce((t, [, v]) => t + v, 0);
  return { share_left_out: share(out / total), top_rule: rows[0][0], top_rule_share: share(rows[0][1] / total) };
}

function biomassValues(study: Study): Values {
  const b = biomassOf(study.blocks.block5);
  if (!b) return {};
  const fuels = [b.residues, b.biogas].filter((f): f is Rec => Boolean(f) && (f as Rec).available === true);
  const kwh = fuels.reduce((s, f) => s + (ok(f.kwh_year) ? f.kwh_year : 0), 0);
  return {
    feedstock_summary: list(fuels.map((f) => `${String(f.fuel)} (${grouped(f.fuel_amount)} ${String(f.fuel_unit)})`)),
    collection_radius_km: n1(num(b, "radius_km")),
    biomass_output_kwh: fuels.length ? grouped(kwh) : null,
  };
}

const PICKED: Record<string, string> = {
  plot_finder: "The plot finder's score",
  saved_before_the_pick_step: "The plot finder's score",
  picked_by_user: "Your choice among the assessed plots",
  placed_by_user: "Your own placement",
  placed_on_pv_plot: "The PV siting's ranking of fitted plots by cost",
};

function powerHouseValues(study: Study): Values {
  const ph = powerHouse(study);
  const loadKm = num(ph.plot, "components", "load_km");
  return {
    power_house_location:
      ph.how === "placed_by_user"
        ? "the point you placed"
        : ph.how === "placed_on_pv_plot"
          ? "the PV siting's 1st plot, fitted on mapped open land"
          : ph.rank !== null && loadKm !== null
          ? `plot ${ph.rank}, ${fmt(loadKm * 1000, 0)} m from the centre of the load`
          : null,
    usable_plot_area_m2: grouped(num(ph.plot, "area_m2")),
    plot_selection_reason: PICKED[ph.how ?? "plot_finder"] ?? null,
  };
}

/** Resources and site's figures, by sub-page. */
export function resourceValues(study: Study, tab: string): Values {
  const gate = { in_mozambique: inMozambique(study) };
  if (tab === "sun") return { ...gate, solar_rank_clause: "" };
  if (tab === "wind") return { ...gate, ...windValues(study) };
  if (tab === "water") return { ...gate, ...waterValues(study) };
  if (tab === "biomass") return { ...gate, ...biomassValues(study) };
  if (tab === "power-house-and-plots") return powerHouseValues(study);
  // the PV layout is planned: its panels and area are Not held, so its sentence drops
  if (tab === "residues-by-season") return residueValues(study);
  if (tab === "cells-left-out") return cellsLeftOutValues(study);
  if (tab === "pv-layout") {
    const b6 = (study.blocks.block6 ?? study.blocks.block6_preview) as Rec | undefined;
    return { array_capacity_kwp: n1(num(b6, "sizes", "pv_kwp")), panel_count: null, layout_area_m2: null };
  }
  return {};
}

// ---------------------------------------------------------------- Supply

/** What a sizing builds, each in its unit, those above 0 only. */
export function capacityText(s: { pv?: number | null; battery?: number | null; genset?: number | null; wind?: number | null; biomass?: number | null; hydro?: number | null }): string | null {
  const parts = [
    ok(s.pv) && s.pv > 0 ? `${fmt(s.pv, 1)} kW of solar panels` : null,
    ok(s.battery) && s.battery > 0 ? `${fmt(s.battery, 1)} kWh of batteries` : null,
    ok(s.wind) && s.wind > 0 ? `${fmt(s.wind, 1)} kW of wind` : null,
    ok(s.biomass) && s.biomass > 0 ? `${fmt(s.biomass, 1)} kW of biomass gensets` : null,
    ok(s.hydro) && s.hydro > 0 ? `${fmt(s.hydro, 1)} kW of hydro` : null,
    ok(s.genset) && s.genset > 0 ? `a ${fmt(s.genset, 1)} kW generator` : null,
  ].filter((x): x is string => x !== null);
  return list(parts);
}

/** MicroGridsPy's steps: the first step's sizes, then what each later one adds, with its year. */
export function stepValues(steps: unknown): Values {
  if (!Array.isArray(steps) || !steps.length) return {};
  const of = (x: Rec) => ({
    pv: num(x, "pv_kwp"),
    battery: num(x, "battery_kwh"),
    genset: num(x, "genset_kw"),
    wind: num(x, "wind_kw"),
    biomass: (num(x, "gasifier_kw") ?? 0) + (num(x, "biogas_kw") ?? 0),
    hydro: num(x, "hydro_kw"),
  });
  const first = of(steps[0] as Rec);
  const adds: string[] = [];
  for (let i = 1; i < steps.length; i++) {
    const [a, b] = [of(steps[i - 1] as Rec), of(steps[i] as Rec)];
    const d = (k: keyof typeof a) => ((b[k] ?? 0) as number) - ((a[k] ?? 0) as number);
    const text = capacityText({ pv: d("pv"), battery: d("battery"), genset: d("genset"), wind: d("wind"), biomass: d("biomass"), hydro: d("hydro") });
    const year = num(steps[i], "from_year");
    if (text && year !== null) adds.push(`${text} from year ${year}`);
  }
  return {
    initial_capacity_summary: capacityText(first),
    expansion_summary: adds.length ? adds.join(", then ") : "no further capacity within the study period",
  };
}

const WEEK_PARTS: [string, string][] = [
  ["pv_used", "solar panels"],
  ["battery_net", "the battery"],
  ["wind_used", "wind"],
  ["biomass", "biomass gensets"],
  ["hydro_used", "hydro"],
  ["genset", "the generator"],
];

/** Supply's figures. */
export function supplyValues(study: Study): Values {
  const b6 = (study.blocks.block6 ?? study.blocks.block6_preview) as Rec | undefined;
  const b4 = study.blocks.block4 as Rec | undefined;
  const dy = num(b6, "design_year");
  const unserved = num(b6, "shares", "unserved");
  const atMeters = num(b6, "energy_kwh", "load_at_meters");
  const productive = dy !== null ? p50(at((at(b4, "by_year") ?? []) as unknown[], String(dy - 1), "kwh")) : null;
  const week = (at(b6, "first_week") ?? {}) as Rec;
  const load = sum(week.load);
  // each source's share of the energy the sources put out that week, the chart's stack above zero:
  // only the battery's discharge counts, and the panels' output that charged it is in the panels'
  // share, so the shares sum to 100%. Over the load they would not: the battery gives back what the
  // panels already gave
  const weekSums = WEEK_PARTS.map(([k, label]) => {
    const xs = Array.isArray(week[k]) ? (week[k] as unknown[]) : [];
    return { label, s: xs.reduce((t: number, x) => t + (ok(x) && (k !== "battery_net" || x > 0) ? x : 0), 0) };
  }).filter((x) => x.s > 0);
  const supplied = weekSums.reduce((t, x) => t + x.s, 0);
  const weekParts = supplied > 0 ? weekSums.map((x) => `${x.label} ${fmtShare(x.s / supplied)}`) : [];
  const months = (at(b6, "monthly_mix_kwh") ?? {}) as Rec;
  const servedByMonth = Array.isArray(months.load)
    ? (months.load as unknown[]).map((l, m) => (ok(l) ? l - Number((months.network_losses as unknown[] | undefined)?.[m] ?? 0) - Number((months.unserved as unknown[] | undefined)?.[m] ?? 0) : Number.NaN))
    : [];
  const best = servedByMonth.length === 12 ? servedByMonth.indexOf(Math.max(...servedByMonth)) : -1;
  const worst = servedByMonth.length === 12 ? servedByMonth.indexOf(Math.min(...servedByMonth)) : -1;
  const sc = at(b6, "service_continuity") as Rec | undefined;
  const cap = num(b6, "parameters", "max_unserved_share");
  const floor = at(b6, "power_floor") as Rec | undefined;
  const floorKw = num(floor, "floor_kw");
  // a stored flag, bare or as a tagged value
  const imposed = floor?.imposed === true || (floor?.imposed as Rec | undefined)?.value === true;
  const floorShort = num(floor, "shortfall_kw");
  const rules = [
    cap !== null ? `unserved energy of at most ${fmtShare(cap)} of demand` : null,
    floorKw !== null ? `a power floor of ${fmt(floorKw, 1)} kW${imposed ? "" : ", checked but not imposed"}` : null,
  ].filter((x): x is string => x !== null);
  const meets = cap !== null && unserved !== null ? unserved <= cap + 1e-12 && (!imposed || (floorShort ?? 0) <= 0) : null;
  const critical = at(b6, "critical") as Rec | undefined;
  const facilities = at(study.blocks.block3, "critical", "facilities");
  const mgpy = study.blocks.block6_mgpy as Rec | undefined;
  return {
    case_name: str(b4, "scenario"),
    capacity_summary: capacityText({
      pv: num(b6, "sizes", "pv_kwp"),
      battery: num(b6, "sizes", "battery_kwh_usable"),
      genset: num(b6, "sizes", "genset_kw"),
      wind: num(b6, "sizes", "wind_kw"),
      biomass: (num(b6, "sizes", "gasifier_kw") ?? 0) + (num(b6, "sizes", "biogas_kw") ?? 0),
      hydro: num(b6, "sizes", "hydro_kw"),
    }),
    // at the meters, network losses out; energy_kwh.served is the busbar's
    annual_served_kwh: atMeters !== null && unserved !== null ? grouped(atMeters * (1 - unserved)) : null,
    productive_kwh: grouped(productive),
    annual_productive_load_kwh: grouped(productive),
    served_share_pct: unserved !== null ? fmt(100 * (1 - unserved), 1) : null,
    week_label: dy !== null && load ? `the first week of year ${dy}` : null,
    hourly_supply_summary: weekParts.length ? `${list(weekParts)} of the energy supplied` : null,
    strongest_month_kwh: best >= 0 ? grouped(servedByMonth[best]) : null,
    strongest_month: best >= 0 ? MONTHS[best] : null,
    weakest_month_kwh: worst >= 0 ? grouped(servedByMonth[worst]) : null,
    weakest_month: worst >= 0 ? MONTHS[worst] : null,
    unserved_energy_kwh: n0(num(sc, "unserved_kwh")),
    unserved_energy_pct: ok(num(sc, "unserved_percent")) ? fmt(num(sc, "unserved_percent") as number, (num(sc, "unserved_percent") as number) < 1 ? 2 : 1) : null,
    service_rule_result: meets === null ? (rules.length ? "has not yet been checked against" : null) : meets ? "meets" : "does not meet",
    binding_service_rules: list(rules),
    critical_facility_count: Array.isArray(facilities) ? String(facilities.length) : null,
    critical_peak_kw: n1(num(critical, "critical_peak_kw")),
    critical_unserved_kwh: n0(num(critical, "priority", "critical_unserved_kwh")),
    // the second wording on Critical loads, only while the critical screen is off
    critical_off: criticalOf(study.blocks.block6, study.blocks.block6_preview) ? null : "",
    ...stepValues(at(mgpy, "sizes_by_step")),
  };
}

// ---------------------------------------------------------------- Business model

const ARRANGEMENTS: Record<string, string> = {
  public: "public ownership",
  community: "community ownership",
  private_local: "a local private operator",
  private_portfolio: "a private operator with a portfolio of sites",
};
const arrangement = (model: string | null) => (model ? (ARRANGEMENTS[model] ?? model.replace(/_/g, " ")) : null);
const col = (a: Annual | null, k: string): number[] => ((a?.[k] ?? []) as unknown[]).map((x) => (ok(x) ? x : 0));
const money = (v: number) => `USD ${fmtGrouped(Math.abs(v))}`;

/** Business model's figures; the cash, payments and finance rows read block 9's yearly table,
 * once the page's request for it has landed. */
export function businessValues(study: Study, bundle: string, annual: Annual | null): Values {
  const b9 = study.blocks.block9 as Rec | undefined;
  const aff = study.blocks.affordability as Rec | undefined;
  const d = study.blocks.block3 as Rec | undefined;
  const v: Values = {
    case_name: bundle || null,
    selected_arrangement: arrangement(str(b9, "offer", "operating_model")),
    arrangement_count: Array.isArray(at(b9, "operating_models")) ? String((at(b9, "operating_models") as unknown[]).length) : null,
    tariff_usd: usd(num(d, "offer", "tariff_usd_per_kwh")),
    discounted_balance_usd: n0(num(b9, "metrics", "headline", "npv_lens_usd")),
  };
  // the tariff where price and uptake meet, only where they do (not the least-subsidy fallback)
  if (str(aff, "status") === "fixed_point") {
    v.cost_covering_tariff_usd = usd(num(aff, "fixed_point", "tariff_usd_kwh"));
    v.cost_covering_share = share(num(aff, "fixed_point", "connection_share_p50"));
  }
  v.offer_share = share(num(aff, "at_offer", "connection_share_p50"));
  // the cheapest package that closes the gap; the gap left after it is Not held
  const rows = ((at(b9, "subsidies", "rows") ?? []) as Rec[]).filter((r) => r.reaches !== false);
  const cheapest = [...rows].sort((a, b) => Number(a.public_cost_pv_usd ?? 0) - Number(b.public_cost_pv_usd ?? 0))[0];
  if (cheapest) {
    const names = ((cheapest.instruments ?? []) as unknown[]).map((x) => String(x).replace(/_/g, " "));
    const per = num(cheapest, "per_connection_usd");
    v.support_package_summary = list(names) ? `${list(names)}${per !== null ? `, ${money(per)} per connection` : ""}` : null;
  }
  v.residual_gap_usd = null;
  // the tested input that moves the capital gap most
  const tornado = ((at(b9, "tornado") ?? []) as Rec[]).filter((r) => ok(r.capital_gap_high_usd) && ok(r.capital_gap_low_usd));
  const swing = (r: Rec) => Math.abs((r.capital_gap_high_usd as number) - (r.capital_gap_low_usd as number));
  const top = [...tornado].sort((a, b) => swing(b) - swing(a))[0];
  if (top) {
    v.largest_sensitivity = `${deskLabel(String(top.parameter)).toLowerCase()} (tested over ${fieldWords(String(top.range ?? ""))})`;
    v.gap_swing_usd = grouped(swing(top));
    v.connection_basis = num(b9, "gap", "connections_year5") !== null ? "connection in year 5" : null;
  }
  // finance: the debt and the equity at the build, the loan's terms and its cover
  const fs = at(b9, "toggles", "finance_structure") as Rec | undefined;
  const debt = num(fs, "debt_usd") ?? (annual ? col(annual, "debt_draw_usd")[0] ?? null : null);
  const equity = annual ? -(col(annual, "equity_usd")[0] ?? 0) : null;
  if (debt !== null) v.debt_usd = grouped(debt);
  if (equity !== null && annual) v.equity_usd = grouped(equity);
  if (debt !== null) {
    const rate = num(b9, "cost_of_capital", "components", "cost_of_debt_real") ?? num(fs, "debt_rate_nominal");
    const tenor = num(fs, "tenor_years");
    const currency = str(b9, "toggles", "debt_currency", "used");
    v.debt_terms_summary =
      debt > 0
        ? [rate !== null ? `a real interest rate of ${fmtShare(rate)}` : null, tenor !== null ? `over ${tenor} years` : null, `in ${currency ? currency.replace(/_/g, " ") : "hard currency"}`]
            .filter(Boolean)
            .join(" ")
        : "no loan, so no interest or repayments";
  }
  const dscrMin = num(b9, "metrics", "headline", "dscr_min");
  if (dscrMin !== null) {
    const target = num(fs, "dscr_target");
    const breaches = at(b9, "metrics", "headline", "covenant_breach_years");
    const n = Array.isArray(breaches) ? breaches.length : 0;
    v.repayment_check_summary = `a lowest debt-service cover of ${fmt(dscrMin, 2)}${target !== null ? ` against ${minimumCoverWords(target)}` : ""}, ${n ? `with ${n} ${n === 1 ? "year" : "years"} short` : "with no year short"}`;
  }
  // the cash chart and who pays and receives, from the yearly table
  if (annual) {
    const years = col(annual, "year");
    const project = col(annual, "project_real_usd");
    if (annualTotal(annual, "project_real_usd") !== null) {
      let run = 0;
      let low = Number.POSITIVE_INFINITY;
      let lowYear = 0;
      project.forEach((x, i) => {
        run += x;
        if (run < low) [low, lowYear] = [run, years[i]];
      });
      v.cash_horizon_years = String(years[years.length - 1]);
      v.cash_low_usd = (low < 0 ? "-" : "") + fmtGrouped(Math.abs(low));
      v.cash_low_year = String(lowYear);
    }
    const total = (k: string) => annualTotal(annual, k);
    const bills = total("sales_real_usd");
    const support = total("public_support_real_usd");
    const grants = total("grants_real_usd");
    const publicMoney = support === null || grants === null ? null : support + grants;
    const lenders = total("debt_service_real_usd");
    const owners = annualTotal(annual, "equity_real_usd", true);
    v.payer_summary = bills === null || publicMoney === null ? null : `customers pay ${money(bills)} in bills${publicMoney > 0 ? ` and public money adds ${money(publicMoney)}` : ""}`;
    v.recipient_summary = lenders === null || owners === null ? null : `${lenders > 0 ? `lenders receive ${money(lenders)}, ` : ""}${owners >= 0 ? `the owners receive ${money(owners)} after debt and tax` : `the owners put in a further ${money(Math.abs(owners))} after the build`}`;
  }
  return v;
}
