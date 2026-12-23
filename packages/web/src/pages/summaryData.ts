import { headlineFigure, perConnection } from "../grant";
import { LENSES } from "../lens";
import type { Study } from "../study";
import type { FieldItem, Lens, RiskRow, Value } from "../types";
import { at, num, str, val, type Rec } from "./common";
import { sizesYear } from "./sizesYear";

/** A completed result from this run only, never an output retained during a rerun; on the lens
 * shown, or on either (Summary shows both side by side). */
export function summaryBlocks(study: Study, lens: Lens = study.lens) {
  const view = study.lensView(lens);
  const shown = lens === study.lens;
  const blocks = shown ? study.blocks : view.blocks;
  const blockRun = shown ? study.blockRun : view.blockRun ?? {};
  const current = (key: keyof Study["blocks"]) => blockRun[key] === study.runId ? blocks[key] : undefined;
  const affordable = current("affordability") ? view.unswapped.affordability : undefined;
  return {
    affordable,
    verdict: current("affordability"),
    business: current("block9"),
    supply: current("block6") ?? current("block6_preview"),
    // the year the sizes stand for reads the final sizing's steps on the same lens
    sized: { swapped: shown ? study.swapped : view.swapped, blocks },
  };
}

/** The lenses Summary shows side by side: both, or the one a run saved before both were in every
 * run holds. */
export function summaryLenses(study: Study): Lens[] {
  const held = LENSES.filter(l => study.lenses.includes(l));
  return held.length ? held : [study.lens];
}

/** Summary's four answers on one lens, each figure as the cards show it. */
export function lensAnswers(study: Study, lens: Lens) {
  const b = summaryBlocks(study, lens);
  const perConn = perConnection(at(b.affordable, "at_affordable"));
  return {
    lens,
    blocks: b,
    connections: finite(b.affordable, "at_affordable", "connections_year5"),
    tariff: finite(b.affordable, "at_affordable", "tariff_usd_kwh"),
    perConn,
    support: headlineFigure(perConn),
    costTariff: finite(b.business, "tariffs", "cost_reflective", "tariff_usd_kwh"),
    converged: at(b.business, "tariffs", "cost_reflective", "converged") !== false,
    // the tariff whose demand the saved design is sized for, held fixed in the cost-covering
    // figure: the offer on the quick sizing, the verdict's own tariff once the detailed sizing
    // lands (its re-cost stores it under the same key)
    designTariff: finite(b.business, "tariffs", "offered_usd_kwh"),
    sizes: summarySizing(b.supply),
    year: sizesYear(b.sized, b.supply),
    // the rate the lens discounts the mini-grid at: the planner's social rate, the investor's WACC
    rate: finite(b.business, "grid_comparison", "rates", "minigrid"),
    gridRate: finite(b.business, "grid_comparison", "rates", "grid"),
    status: str(b.verdict, "status"),
    meetingTariff: finite(b.verdict, "fixed_point", "tariff_usd_kwh"),
    neverMeets: str(b.verdict, "status") === "never_meet" || !!at(b.verdict, "least_subsidy") || !!at(b.verdict, "least_gap"),
  };
}
export type LensAnswers = ReturnType<typeof lensAnswers>;

/** A rate as a label says it: 0.06 is "6%", 0.12064 is "12.06%". */
export const ratePercent = (r: number) => `${Math.round(r * 10000) / 100}%`;

export function finite(o: unknown, ...path: (string | number)[]): number | null {
  const n = num(o, ...path);
  const v = val(o, ...path);
  return n !== null && Number.isFinite(n) && (!v || v.status === "computed") ? n : null;
}

/** Only assessed severity is ordered. A field referral is not a severity. */
export function topRisks(rows: RiskRow[]): RiskRow[] {
  const order = ["high", "medium", "low"];
  return rows.filter(r => order.includes(r.level))
    .sort((a, b) => order.indexOf(a.level) - order.indexOf(b.level)).slice(0, 3);
}

/** Keep the field plan's rank, without recalculating its scores or ranking other metrics. */
export function sensitivityDrivers(items: FieldItem[]): string[] {
  const ranked = items.filter(i => i.parameter && !i.prerequisite && !i.dropped
    && i.score !== null && Number.isFinite(i.score) && Number.isFinite(i.rank))
    .sort((a, b) => a.rank - b.rank);
  return [...new Set(ranked.map(i => i.parameter!))].slice(0, 3);
}


/** What the alternatives card's figures are: the whole cost of building and running each option
 * over the project, in present value at the stored rates (block 9's `grid_comparison.rates`),
 * before anything customers pay, so never the support figure above. The solar home system is
 * discounted at the mini-grid's rate, as block 9 does. */
export function comparisonBasis(business: unknown, lens: string): { text: string; hover: string } {
  const mg = finite(business, "grid_comparison", "rates", "minigrid");
  const grid = finite(business, "grid_comparison", "rates", "grid");
  const view = lens === "planner" ? "planner" : "investor";
  const same = grid === null || grid === mg;
  // the line Summary shows fits its one screen at 1440 (no-scroll.spec); the hover says it all
  const short = mg === null ? "" : same ? ` at ${ratePercent(mg)} a year` : ` at ${ratePercent(mg)} a year, the grid at the utility's ${ratePercent(grid!)}`;
  const long = mg === null ? "" : same
    ? `, discounted at ${ratePercent(mg)} a year in real terms`
    : `, discounted at ${ratePercent(mg)} a year in real terms for the mini-grid and the solar home system, and at the utility's ${ratePercent(grid!)} for the grid`;
  return {
    text: `Whole cost to build and run each option per connection in year 5, in present value${short} (${view} view), before what customers pay: not the support figure above.`,
    hover: `On the ${view} view, each figure is the whole cost of building and running that option over the project, in present value${long}, before anything customers pay. It is not the support figure above, which is what is left to cover after what households pay. The solar home system is per household, not per connection.`,
  };
}

/** What the alternatives card's figures are when it shows both views side by side: the
 * rate each view discounts at heads its column, and the hover says each in full. */
export function comparisonBasisBoth(answers: LensAnswers[]): { text: string; hover: string } {
  const said = answers.flatMap(a => {
    if (a.rate === null) return [];
    const grid = a.gridRate === null || a.gridRate === a.rate ? "" : `, and the grid at the utility's ${ratePercent(a.gridRate)}`;
    return [`on the ${a.lens} view at ${ratePercent(a.rate)} a year in real terms${grid}`];
  });
  return {
    text: "Whole cost to build and run each option per connection in year 5, in present value at each view's rate, before what customers pay: not the support figure above.",
    hover: `Each figure is the whole cost of building and running that option over the project, in present value${said.length ? `, discounted ${said.join("; ")}` : ""}, before anything customers pay. It is not the support figure above, which is what is left to cover after what households pay. The solar home system is per household, not per connection.`,
  };
}

export function summaryGrid(business: unknown): Rec | null {
  const gc = (business as Rec | undefined)?.grid_comparison as Rec | undefined;
  const rows = gc?.distances as Rec[] | undefined;
  // The headline need not be the first distance row. Never substitute another layer.
  return rows?.find(r => r.key === gc?.headline_distance) ?? null;
}

/** The stored sizes, solar first, then the battery and the generator, then any wind, biomass or
 * hydro; each says how a sentence takes it: "a 209 kWh battery" (its usable energy, as the unit's
 * hover says), "10 kW of wind". */
export function summarySizing(supply: unknown): { label: string; unit: string; value: number; article: "a" | "of"; source?: Value<unknown> }[] {
  if (str(supply, "status") !== "computed") return [];
  const parts: [string, string, string, "a" | "of"][] = [
    ["pv_kwp", "solar", "kWp", "of"], ["battery_kwh_usable", "battery", "kWh", "a"],
    ["genset_kw", "generator", "kW", "a"], ["wind_kw", "wind", "kW", "of"],
    ["gasifier_kw", "biomass", "kW", "of"], ["hydro_kw", "hydro", "kW", "of"],
  ];
  return parts.flatMap(([key, label, unit, article]) => {
    const value = finite(supply, "sizes", key);
    return value !== null && value > 0 ? [{ label, unit, value, article, source: val(supply, "sizes", key) }] : [];
  });
}
