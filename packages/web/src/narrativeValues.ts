// The figures that fill the narrative block's "What this shows", read from the run as each page
// already reads them: the same paths as the page's tiles and its answer sentence. A figure the run
// does not hold is left out, and fill() drops its clause. Figures from a separate request (the risk
// register, the field plan, the assumptions, the data ledger, Home's studies) wait for that tab's
// own pass.

import { networkValues } from "./narrativeNetwork";
import { fmt, fmtCount, fmtGrouped, fmtShare } from "./components/Num";
import { gridDistanceValue } from "./gridDistances";
import { cardFlags } from "./flagCards";
import type { Values } from "./narrative";
import type { MainPage } from "./pagedefs";
import { lensRow } from "./pages/BusinessGrid";
import { businessValues, resourceValues, supplyValues, type Annual } from "./narrativeSystem";
import { growthVerb } from "./pages/demandGrowth";
import { COUNTRY } from "./pages/PortfolioBatch";
import { at, num, str, type Rec } from "./pages/common";
import { mapCounts } from "./pages/resultsMap";
import { stepLabel } from "./stepOutputs";
import type { Study } from "./study";
import type { Flag, History, YearRow } from "./types";
import { typesValues, type HouseholdTypes } from "./householdTypes";

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

const n0 = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? fmt(v, 0) : null);
const n1 = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? fmt(v, 1) : null);
const count = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? fmtCount(v) : null);
const grouped = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? fmtGrouped(v) : null);
const share = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? fmtShare(v) : null);
const usd = (v: number | null | undefined) => (typeof v === "number" && Number.isFinite(v) ? fmt(v, Math.abs(v) < 10 ? 3 : 0) : null);
const value = (o: unknown): number | null => {
  const v = (o as { value?: unknown } | null | undefined)?.value;
  return typeof v === "number" ? v : null;
};
const p50 = (o: unknown): number | null => {
  const v = (o as { p50?: unknown } | null | undefined)?.p50;
  return typeof v === "number" ? v : typeof o === "number" ? o : null;
};
/** The index of the largest (or smallest) number in a list. */
function argBest(xs: unknown, largest: boolean): number | null {
  if (!Array.isArray(xs) || !xs.length) return null;
  let best: number | null = null;
  xs.forEach((x, i) => {
    if (typeof x !== "number") return;
    if (best === null || (largest ? x > (xs[best] as number) : x < (xs[best] as number))) best = i;
  });
  return best;
}

/** Affordability: the passes the loop took to settle and the households that connect where price
 * and uptake meet, with the middle eight of ten draws, as the loop's own sentence counts them;
 * nothing where they do not meet. */
export function affordabilityValues(study: Study): Values {
  const aff = study.blocks.affordability as Rec | undefined;
  if (str(aff, "status") !== "fixed_point") return {};
  const passes = num(aff, "pass_count") ?? ((at(aff, "passes") ?? []) as unknown[]).length;
  const hh = at(aff, "fixed_point", "households") as Rec | undefined;
  const p = (k: string) => (typeof hh?.[k] === "number" ? fmtGrouped(hh[k] as number) : null);
  return { n_passes: passes ? fmt(Math.max(passes - 1, 0), 0) : null, households_p50: p("p50"), households_p10: p("p10"), households_p90: p("p90") };
}

/** The figures of one tab, by the sentence file's slots. */
export function narrativeValues(
  study: Study,
  page: MainPage,
  tab: string,
  bundle: string,
  history: History | null = null,
  annual: Annual | null = null,
  types: HouseholdTypes | null = null,
): Values {
  const card = study.site?.site;
  const twin = study.blocks.block2 as Rec | undefined;
  const s = (at(twin, "summary") ?? {}) as Rec;
  const v: Values = {
    site: card?.name ?? null,
    district: card?.district?.value ?? null,
    province: card?.province?.value ?? null,
    // the country by its name; a code with no name in the list stays out
    country: card?.country?.value ? (COUNTRY[card.country.value] ?? null) : null,
  };
  const set = (o: Values) => Object.assign(v, o);

  if (page === "site") {
    // the people: the twin's count, its households by the census's persons per household
    set({ area_km2: card?.area_km2?.value != null ? fmt(card.area_km2.value, 2) : null, n_buildings: grouped(value(at(s, "buildings"))), population: grouped(value(at(s, "persons"))) });
    // Site details: the settlement type the site card reads from the 2020 map, in words
    const kind = card?.settlement_class?.value;
    if (typeof kind === "string" && kind) set({ settlement_type: kind.replace(/_/g, " ") });
  }

  if (page === "context") {
    const sheet = study.blocks.block1 as Rec | undefined;
    // one card for the protected area, as Flags draws them
    const flags = cardFlags((at(sheet, "flags") ?? []) as Flag[]) as unknown as Rec[];
    if (tab === "flags" && flags.length) {
      set({
        n_flags: String(flags.length),
        flag_list: flags.map((f) => `${String(f.label).toLowerCase()} (${f.state === "not_yet_computed" ? "not yet" : String(f.state)})`).join(", "),
      });
    }
    // Served today: the share of buildings lit at night, as the ring draws it
    if (tab === "served-today") {
      const lit = ((at(sheet, "indicators") ?? []) as Rec[]).find((i) => i.key === "served.share_buildings");
      set({ share_lit: share(value(lit?.value)) });
    }
    // Country and region (the second sentence pass): the country's and its rural people's
    // access, a clause each, gone while the figure is not yet sourced
    if (tab === "country-and-region") {
      const ind = (key: string) => ((at(sheet, "indicators") ?? []) as Rec[]).find((i) => i.key === key);
      set({ access_share_country: share(value(ind("country.access_share")?.value)), access_share_rural: share(value(ind("country.access_share_rural")?.value)) });
    }
    // Land cover: the class that covers most of the site and its share, from WorldCover's rows
    if (tab === "land-cover") {
      const covers = ((at(sheet, "indicators") ?? []) as Rec[])
        .filter((i) => typeof i.key === "string" && i.key.startsWith("landcover."))
        .map((i) => ({ name: String(i.key).slice("landcover.".length).replace(/_/g, " "), share: value(i.value) }))
        .filter((c): c is { name: string; share: number } => typeof c.share === "number" && c.share > 0)
        .sort((a, b) => b.share - a.share);
      if (covers.length) set({ top_cover: covers[0].name, top_cover_share: share(covers[0].share) });
    }
    // Growth, Night lights and People read the history, once its request has landed
    if (history) set(historyValues(history, tab));
    if (tab === "the-grid") {
      const mapped = value(gridDistanceValue(sheet as never, "grid.mapped.edge_km"));
      const predicted = value(gridDistanceValue(sheet as never, "grid.mv_model.edge_km"));
      // measured from the site's edge, and it says so beside the chart's centre distance
      const nearest = [mapped !== null ? { km: mapped, from: "the mapped lines, measured from the site's edge" } : null, predicted !== null ? { km: predicted, from: "the predicted lines, measured from the site's edge" } : null]
        .filter((x): x is { km: number; from: string } => x !== null)
        .sort((a, b) => a.km - b.km)[0];
      if (nearest) set({ distance_km: n1(nearest.km), line_source: nearest.from });
    }
  }

  if (page === "community") {
    const by = (at(s, "by_class") ?? {}) as Record<string, number>;
    const sub = (at(s, "by_subtype") ?? {}) as Record<string, number>;
    const households = value(at(s, "households"));
    const persons = value(at(s, "persons"));
    // a kind of public building the twin has none of counts 0 once the twin lists its kinds
    const listed = Object.keys(sub).length > 0;
    const schools = sub["public/school"] ?? (listed ? 0 : undefined);
    const health = sub["public/health"] ?? (listed ? 0 : undefined);
    // and so does a class the twin has no building of, once it lists its classes; the counts are
    // grouped as people read them, "1,928 buildings"
    const classed = Object.keys(by).length > 0;
    const ofClass = (k: string) => by[k] ?? (classed ? 0 : undefined);
    set({
      n_buildings: grouped(value(at(s, "buildings"))),
      n_homes: grouped(ofClass("residential")),
      n_businesses: grouped(ofClass("commercial")),
      n_public: grouped(ofClass("public")),
      n_ancillary: grouped(ofClass("ancillary")),
      // the other buildings: the total less the three classes the sentence names, so the split adds
      // up
      n_other_buildings: (() => {
        const total = value(at(s, "buildings"));
        const named = [ofClass("residential"), ofClass("commercial"), ofClass("public")];
        return typeof total === "number" && named.every((v) => typeof v === "number") ? grouped(total - (named as number[]).reduce((a, b) => a + b, 0)) : null;
      })(),
      n_households: count(households),
      persons_per_household: households && persons ? fmt(persons / households, 1) : null,
      n_schools: count(schools),
      n_health: count(health),
      n_other_public: typeof by.public === "number" && typeof schools === "number" && typeof health === "number" ? count(by.public - schools - health) : null,
      n_sections: count(value(at(s, "sections"))),
    });
  }

  if (page === "demand") {
    const d = study.blocks.block3 as Rec | undefined;
    const r = (at(d, "bundles", bundle) ?? {}) as Rec;
    const years = (at(r, "by_year") ?? []) as Rec[];
    const b6 = (study.blocks.block6 ?? study.blocks.block6_preview) as Rec | undefined;
    const dy = num(b6, "design_year");
    const y = years.find((x) => x.year === dy);
    const profile = at(r, "daily_profile_kw", "year1_p50");
    const peakHour = argBest(profile, true);
    const y1 = p50(years[0]?.connected);
    const later = value(at(r, "connected_households"));
    set({
      kwh_year: y ? n0((p50(y.residential_kwh) ?? 0) + (p50(y.public_kwh) ?? 0)) : null,
      peak_kw: y ? n1(p50(y.peak_kw_with_margin_and_losses) ?? p50(y.peak_kw)) : null,
      peak_time: peakHour !== null && Array.isArray(profile) ? `${String(Math.round((peakHour * 24) / profile.length)).padStart(2, "0")}:00` : null,
      tariff_usd: usd(value(at(d, "offer", "tariff_usd_per_kwh"))),
      // Price: the offer's connection fee, or none, and its house wiring
      fee_text: (() => {
        const fee = value(at(d, "offer", "connection_fee_usd"));
        return fee === null ? null : fee > 0 ? `a connection fee of USD ${usd(fee)}` : "no connection fee";
      })(),
      wiring_usd: usd(value(at(d, "offer", "wiring_usd"))),
      uptake_share: share(value(at(r, "connection_share"))),
      // the second sentence pass
      kwh_per_connection_month: n1(value(at(r, "kwh_per_connection_month"))),
      offer_role: (() => {
        const mode = study.status?.run.params.mode;
        if (mode === "cost_reflective") return "a starting price, which the Business model page moves until what connected households pay covers the cost of serving them";
        if (mode === "fixed_offer") return "the price charged, and the Business model page reports the gap at it";
        return null;
      })(),
      ...householdRuleValues(twin),
      n_connect_y1: count(y1),
      // a count written with its thousands, as the figures beside it
      n_households: grouped(value(at(r, "households_residential"))),
      // Baseline's count leaves out households already served; it says so only when any are
      served_note: (() => {
        const served = value(at(d, "already_served"));
        return served === null ? null : served > 0 ? ", leaving out those already served" : "";
      })(),
      n_connect_later: y1 !== null && later !== null && later > y1 ? count(later - y1) : null,
      year: later !== null ? "3" : null,
      kwh_public: n0((value(at(r, "public_kwh_day")) ?? Number.NaN) * 365),
      critical_kwh: n0((value(at(d, "critical", "kwh_day")) ?? Number.NaN) * 365),
      // Electric cooking: the participants' share of the connected households and what cooking adds
      // to the year, from the run's cooking record, only while it is on
      ...(() => {
        const ck = at(r, "ecooking") as Rec | undefined;
        const parts = value(at(ck, "participants"));
        const conn = value(at(r, "connected_households"));
        const kday = value(at(ck, "kwh_day"));
        return {
          cooking_share: parts !== null && conn ? share(parts / conn) : null,
          kwh_cooking: kday !== null ? n0(kday * 365) : null,
          // the second wording, only where the run holds no cooking record: cooking is off
          cooking_off: Object.keys(r).length > 0 && !ck ? "" : null,
        };
      })(),
      // Growth over the years: the first year's use and the last's, all classes
      ...(() => {
        const use = (x: Rec | undefined) => (x ? (p50(x.residential_kwh) ?? 0) + (p50(x.public_kwh) ?? 0) : null);
        const last = years[years.length - 1];
        const mwh = (x: Rec | undefined) => n1((use(x) ?? Number.NaN) / 1000);
        // in MWh, as the chart, and which way it goes
        const verb = years.length > 1 ? growthVerb(years as unknown as YearRow[]) : null;
        return { mwh_year1: mwh(years[0]), mwh_last: mwh(last), last_year: last ? String(last.year) : null, growth_verb: verb };
      })(),
    });
  }

  // Households by group: how many groups, and the lowest and highest use a month
  if (page === "demand" && tab === "households-by-group") set(typesValues(types));

  if (page === "productive") {
    const b4 = study.blocks.block4 as Rec | undefined;
    const years = (at(b4, "by_year") ?? []) as Rec[];
    const y5 = years[Math.min(4, years.length - 1)];
    set({ n_adopting: count(p50(at(y5, "users"))), kwh_year: n0(num(b4, "kwh_year")) });
  }

  // Resources and site, Supply and Business model: the second sentence pass, in narrativeSystem.ts
  if (page === "resource") {
    const res = at(study.blocks.block5, "resource");
    const monthly = at(res, "monthly_kwh_per_kwp");
    const low = argBest(monthly, false);
    const cands = (at(study.blocks.block5, "candidates") ?? []) as Rec[];
    set({
      kwh_per_kw: n0(num(res, "annual_kwh_per_kwp")),
      low_month: low !== null && Array.isArray(monthly) && monthly.length === 12 ? MONTHS[low] : null,
      n_plots: cands.length ? String(cands.length) : null,
      ...resourceValues(study, tab),
    });
  }

  if (page === "supply") {
    const b6 = (study.blocks.block6 ?? study.blocks.block6_preview) as Rec | undefined;
    set({ hours_year: n0(num(b6, "service_continuity", "hours_with_unserved_load")), ...supplyValues(study) });
  }

  if (page === "network") set(networkValues(study));

  if (page === "costs") {
    const b8 = study.blocks.block8 as Rec | undefined;
    const opex = (at(b8, "opex_by_year") ?? []) as number[];
    const replacements = at(b8, "replacements");
    set({
      capex_usd: n0(num(b8, "headlines", "capex_total")),
      usd_per_connection: n0(num(b8, "headlines", "cost_per_connection")),
      share_generation: share(num(b8, "shares", "generation_storage")),
      share_network: share(num(b8, "shares", "network")),
      opex_usd_year: n0(opex[5]),
      share_fuel: share(num(b8, "opex_split", "year5_shares", "fuel")),
      replacement_count: Array.isArray(replacements) ? String(replacements.length) : null,
      tax_usd: n0(num(b8, "capex", "by_group", "taxes")),
    });
  }

  if (page === "business") {
    const row = lensRow(study, study.lens);
    set({
      verdict: row.point.kind === "fixed_point" ? "A price covers the cost" : row.point.kind === "none" ? null : "No price covers the cost",
      // the grant per connection; none on a study computed before it, whose figure is the tariff
      // shortfall, never called a grant
      subsidy_afford_usd: row.affordable.beforeGrant ? null : n0(row.affordable.subsidy),
      tariff_cost_usd: usd(row.point.tariff),
      ...businessValues(study, bundle, annual),
      ...affordabilityValues(study),
    });
  }

  if (page === "model3d") set({ n_buildings: grouped(value(at(s, "buildings"))) });
  // the Results map's Map: the layers this run holds, their themes, and how many are shown now
  if (page === "model3d" && tab === "map") {
    const c = mapCounts(study);
    if (c.layers > 0) set({ n_layers: String(c.layers), n_themes: String(c.themes), n_shown: String(c.shown) });
  }

  if (page === "runmap") {
    const blocks = study.statusAll?.blocks ?? [];
    const steps = new Set(blocks.map((b) => b.block.split("@")[0]));
    const slowest = blocks.filter((b) => typeof b.duration_ms === "number").sort((a, b) => (b.duration_ms ?? 0) - (a.duration_ms ?? 0))[0];
    set({
      n_steps: steps.size ? String(steps.size) : null,
      slowest_step: slowest ? stepLabel(slowest.block.split("@")[0]).toLowerCase() : null,
      slowest_minutes: slowest ? fmt((slowest.duration_ms ?? 0) / 60000, 1) : null,
    });
  }

  return v;
}

/** Context's Growth, Night lights and People: their slots from the run's history. People's
 * population is WorldPop's for 2025, the count the tab's chart and pyramid read. The night lights'
 * trend reads the joined series' mean DN in its last year against the first lit year: up by more
 * than the history's `ntl_trend_band` "grown", down by more than it "dimmed", else "held about
 * steady". The band is a parameter with its tag and basis, in the register as
 * `history.ntl_trend_band`, never a constant here; where the history doesn't carry it, there is no
 * trend word. */
export function historyValues(h: History, tab: string): Values {
  const pop = h.population;
  if (tab === "growth") {
    // the second sentence pass: the buildings seen from space and the built-up area, each at its
    // first and last year; a projected epoch is not a year seen
    const seen = (h.growth?.open_buildings ?? []).filter((r) => typeof r.buildings === "number");
    const built = (h.growth?.ghsl ?? []).filter((r) => !r.projected);
    const [s0, s1] = [seen[0], seen[seen.length - 1]];
    const [b0, b1] = [built[0], built[built.length - 1]];
    const two = seen.length > 1;
    const twoB = built.length > 1;
    return {
      growth_rate: pop.growth_rate === null ? null : `${fmt(pop.growth_rate * 100, 1)}%`,
      start_year: pop.growth_period?.[0] != null ? String(pop.growth_period[0]) : null,
      buildings_seen_first: two ? grouped(s0.buildings) : null,
      first_seen_year: two ? String(s0.year) : null,
      buildings_seen_last: two ? grouped(s1.buildings) : null,
      last_seen_year: two ? String(s1.year) : null,
      built_ha_first: twoB ? n1(b0.built_ha) : null,
      built_first_year: twoB ? String(b0.year) : null,
      built_ha_last: twoB ? n1(b1.built_ha) : null,
      built_last_year: twoB ? String(b1.year) : null,
    };
  }
  if (tab === "night-lights") {
    const ntl = h.night_lights;
    // the last year with a share of buildings lit, as the second chart's title reads it
    const last = [...(h.buildings_lit?.series ?? [])].reverse().find((r) => typeof r.lit_share === "number");
    return {
      first_lit_year: ntl.first_lit_year ? String(ntl.first_lit_year) : null,
      trend_text: lightTrend(h),
      last_lit_year: last ? String(last.year) : null,
      last_lit_share: last ? share(last.lit_share) : null,
    };
  }
  if (tab === "people") {
    return {
      population: grouped(pop.worldpop.find((r) => r.year === 2025)?.people ?? null),
      growth_rate: pop.growth_rate === null ? null : `${fmt(pop.growth_rate * 100, 1)}%`,
      start_year: pop.growth_period?.[0] != null ? String(pop.growth_period[0]) : null,
      people_tool: grouped(pop.buildings_estimate),
      people_2035: grouped(pop.projection?.central?.[pop.projection.central.length - 1]?.people ?? null),
    };
  }
  if (tab === "age-and-sex") {
    return {
      share_under_15: underFifteen(h),
      sex_ratio: pop.pyramid ? n0(pop.pyramid.sex_ratio) : null,
      dependants: pop.pyramid ? n0(pop.pyramid.dependency_ratio) : null,
    };
  }
  return {};
}

/** The history's parameter for the trend word's band (`history.ntl_trend_band`). */
export const TREND_BAND = "ntl_trend_band";

/** The night lights since the first lit year, in words (the rule above). */
export function lightTrend(h: History): string | null {
  const ntl = h.night_lights;
  const band = h.parameters?.[TREND_BAND]?.value;
  if (!ntl.first_lit_year || typeof band !== "number") return null;
  const dn = (r: { mean_dn: number | null } | undefined) => (typeof r?.mean_dn === "number" ? r.mean_dn : null);
  const from = dn(ntl.joined.find((r) => r.year === ntl.first_lit_year));
  const to = dn(ntl.joined.filter((r) => typeof r.mean_dn === "number").at(-1));
  if (from === null || to === null || from <= 0) return null;
  const ratio = to / from;
  return ratio > 1 + band ? "grown" : ratio < 1 - band ? "dimmed" : "held about steady";
}

/** The share of the pyramid's people under 15. */
export function underFifteen(h: History): string | null {
  const groups = h.population.pyramid?.groups ?? [];
  const all = groups.reduce((s, g) => s + g.female + g.male, 0);
  if (!all) return null;
  const young = groups.filter((g) => g.from < 15).reduce((s, g) => s + g.female + g.male, 0);
  return fmtShare(young / all);
}

/** Baseline's clause on how the households were counted, and, for the default rule only, how
 * many times the census's households the rule gives across the country (the second sentence
 * pass; the counting method itself is on Community's Homesteads). */
export function householdRuleValues(twin: Rec | undefined): Values {
  const rule = at(twin, "household_rule") as { chosen?: string; national?: { ratio?: number | null } | null } | undefined;
  const text: Record<string, string> = {
    homesteads: "each household is a homestead, the buildings a family shares, metered once",
    buildings: "each building is counted as a household",
    buildings_min_area: "each building is counted as a household, leaving out small buildings",
  };
  const chosen = rule?.chosen ?? null;
  const ratio = rule?.national?.ratio;
  return {
    household_rule_text: chosen ? (text[chosen] ?? null) : null,
    census_ratio: chosen === "homesteads" && typeof ratio === "number" ? fmt(ratio, 2) : null,
  };
}
