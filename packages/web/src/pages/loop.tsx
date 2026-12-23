// The affordability loop's outcome on page 10. The loop always ends in one of three outcomes: price
// and uptake meet (a fixed point), they never meet (with the tariff at which the gap is least and
// why), or the run is infeasible (the step that could not compute and why). Fixed-offer mode runs
// no loop. Nothing here throws: an output this page does not know still renders as its status and
// message.
//
// The words are composed here from fields: the loop's own facts, and the cost figures of the
// verdict's point on the sizing the page shows, the preview's or, once it is done, MicroGridsPy's.
// No figure is copied into the loop's stored words, so the sentence re-renders with the swap like
// the tiles. A run saved before that keeps its stored sentence.

import type { ReactNode } from "react";
import { tariffWords } from "../tariffNames";
import { fmt } from "../components/Num";
import { SHORTFALL_LABEL, headlineFigure, perConnection } from "../grant";
import { verdictPoint } from "../sizing";
import { at, num, str, usd, type Rec } from "./common";

// `no_network`: block 7 found no design, so the loop computed no grant, shortfall or tariff
//               (affordability/25)
export type OutcomeKind = "fixed_point" | "never_meet" | "infeasible" | "no_network" | "fixed_offer" | "none";

export interface Outcome {
  kind: OutcomeKind;
  headline: string;
  detail: string;
  // the step that could not compute, for the infeasible outcome
  step: string | null;
}

const REASONS: Record<string, string> = {
  above_ceiling: "the ceiling binds: the gap still narrows where block 3's curve stops",
  households_priced_out: "households are priced out before the tariff covers the cost",
  no_tariff: "no tariff recovers the cost at the demand found",
  below_floor: "the cost is under the lowest tariff the loop runs, so every tariff covers it",
  not_converged: "the loop did not settle and the gap never changed sign",
};

const NO_TARIFF_COVERS = "No tariff covers cost: use falls faster than tariff rises.";

function sentence(s: string): string {
  if (!s) return "";
  const t = `${s.charAt(0).toUpperCase()}${s.slice(1)}`;
  return /[.!?]$/.test(t) ? t : `${t}.`;
}

// a tariff with three decimals, as the Python composer writes it (f"{x:.3f}")
const f3 = (v: number): string => v.toFixed(3);

/** The never-meet sentence with the least gap: the same words as the Python composer
 * (`gisele.api.affordability.least_gap_verdict`), its figures from the point. */
function leastGapText(t: number, cr: number | null, where: string): string {
  const there =
    cr !== null
      ? `the system needs USD ${f3(cr)}/kWh, USD ${f3(cr - t)}/kWh above the tariff`
      : "no tariff recovers the cost of the demand it finds";
  if (where === "offer") return `${NO_TARIFF_COVERS} The gap is least at the offer tariff, USD ${f3(t)}/kWh, where ${there}, and it widens above it.`;
  if (where === "interior") return `${NO_TARIFF_COVERS} The gap is least at USD ${f3(t)}/kWh, where ${there}.`;
  if (where === "priced_out")
    return `No tariff covers cost before households are priced out at USD ${f3(t)}/kWh: the gap narrows all the way up to it, and there ${there}.`;
  return `No tariff up to USD ${f3(t)}/kWh, the top of block 3's curve, covers cost: the gap still narrows there, where ${there}.`;
}

/** Where the subsidy is smallest, the never-meet sentence: the same words as the Python composer
 * (`gisele.api.affordability.least_subsidy_verdict`), the figure per connection and the gap per
 * kWh from the point, and whether one tariff stands out. */
function needThere(point: Rec | null | undefined, t: number): [string, string, string, string] {
  const pc = perConnection(point);
  const cr = num(point, "cost_reflective_usd_kwh");
  const there = cr !== null ? `the system needs USD ${f3(cr)}/kWh, USD ${f3(cr - t)}/kWh above the tariff` : "no tariff recovers the cost of the demand it finds";
  if (pc.beforeGrant)
    return [
      SHORTFALL_LABEL.replace(/^the /, ""),
      pc.shortfall !== null ? `USD ${fmt(pc.shortfall, 0)} per connection over the project's life` : "a figure the loop could not size",
      there,
      "comes within",
    ];
  let need = pc.grant !== null ? `USD ${fmt(pc.grant, 0)} per connection in present value over the project's life` : "a grant the loop could not size";
  if (pc.shortfall !== null) need += ` (${SHORTFALL_LABEL}: USD ${fmt(pc.shortfall, 0)} per connection)`;
  return ["grant", need, there, "needs a grant within"];
}

/** ", with 45.6% of households connecting": the share at the headline's tariff, from the
 * statement (the loop's P50 take-up there), else the point. */
function shareWords(statement: Rec, point: Rec | null | undefined): string {
  const share = num(statement, "connection_share_p50") ?? num(point, "connection_share_p50");
  return share !== null ? `, with ${(100 * share).toFixed(1)}% of households connecting` : "";
}

/** The never-meet sentence with the affordable tariff as the headline's bound, the twin of
 * `gisele.api.affordability._bounded_verdict`. The first sentence is the headline's alone: the
 * tariff, the subsidy per connection from the point and the share connecting there. The whole
 * range's smallest, from its own step after the verdict, is only the last sentence, its subsidy
 * only from `unbounded`, given on the sizing it was read on (the preview's). */
function boundedText(statement: Rec, point: Rec | null | undefined, unbounded: Rec | null | undefined): string {
  const t = num(statement, "tariff_usd_kwh") ?? 0;
  const b = num(statement, "bound_usd_kwh") ?? 0;
  const where = str(statement, "where") ?? "interior";
  const ub = (at(statement, "unbounded") ?? null) as Rec | null;
  const [noun, need, , near] = needThere(point, t);
  const share = shareWords(statement, point);
  const head =
    where === "affordable"
      ? `At or below the affordable tariff, the ${noun} is smallest at the affordable tariff itself, USD ${f3(t)}/kWh, and still falls there: ${need}${share}.`
      : where === "offer"
        ? `At or below the affordable tariff, USD ${f3(b)}/kWh, the ${noun} is smallest at the offer tariff, USD ${f3(t)}/kWh: ${need}${share}.`
        : where === "floor"
          ? `At or below the affordable tariff, USD ${f3(b)}/kWh, the ${noun} is smallest at USD ${f3(t)}/kWh, the lowest tariff the loop runs, and still falls there: ${need}${share}.`
          : `At or below the affordable tariff, USD ${f3(b)}/kWh, the ${noun} is smallest at USD ${f3(t)}/kWh: ${need}${share}.`;
  const cr = num(point, "cost_reflective_usd_kwh");
  let body =
    cr !== null
      ? ` No tariff covers cost: there the system needs USD ${f3(cr)}/kWh, USD ${f3(cr - t)}/kWh above the tariff.`
      : " No tariff recovers the cost of the demand it finds.";
  const tie = num(statement, "tie_share") ?? 0.1;
  const second = num(statement, "second_usd_kwh");
  if (statement.flat === true)
    body += ` It is within ${fmt(tie * 100, 0)}% of that at every tariff up to the bound, so no single tariff stands out: read the curve.`;
  else if (second !== null)
    body += ` A second tariff, USD ${f3(second)}/kWh, ${near} ${fmt(tie * 100, 0)}% of it, so no single tariff stands out: read the curve.`;
  if (ub) {
    const uw = str(ub, "where") ?? "";
    const tu = num(ub, "tariff_usd_kwh") ?? 0;
    // the whole range's smallest on the same figure as the headline's
    const pu = perConnection(unbounded);
    const su = noun === "grant" ? pu.grant : pu.shortfall;
    const fig = su !== null ? `: USD ${fmt(su, 0)} per connection` : "";
    const whereU =
      ({
        ceiling: ", the top of block 3's curve, and still falls there",
        priced_out: ", where households are priced out, and still falls there",
        floor: ", the lowest tariff the loop runs, and still falls there",
      } as Record<string, string>)[uw] ?? "";
    body += ` Without that bound it is smallest at USD ${f3(tu)}/kWh${whereU}${fig}.`;
  }
  return `${head}${body}`;
}

function leastSubsidyText(statement: Rec, point: Rec | null | undefined, unbounded?: Rec | null): string {
  if (num(statement, "bound_usd_kwh") !== null) return boundedText(statement, point, unbounded);
  const t = num(statement, "tariff_usd_kwh") ?? 0;
  const where = str(statement, "where") ?? "interior";
  const [noun, need, there, near] = needThere(point, t);
  let head = NO_TARIFF_COVERS;
  let body = `The ${noun} is smallest at USD ${f3(t)}/kWh: ${need}, where ${there}.`;
  if (where === "offer") body = `The ${noun} is smallest at the offer tariff, USD ${f3(t)}/kWh: ${need}, where ${there}.`;
  else if (where === "floor")
    body = `The ${noun} is smallest at USD ${f3(t)}/kWh, the lowest tariff the loop runs, and still falls there: ${need}, where ${there}.`;
  else if (where === "priced_out") {
    head = `No tariff covers cost before households are priced out at USD ${f3(t)}/kWh.`;
    body = `The ${noun} is smallest there and still falls: ${need}, where ${there}.`;
  } else if (where === "ceiling") {
    head = `No tariff up to USD ${f3(t)}/kWh, the top of block 3's curve, covers cost.`;
    body = `The ${noun} is smallest there and still falls: ${need}, where ${there}.`;
  }
  const tie = num(statement, "tie_share") ?? 0.1;
  const second = num(statement, "second_usd_kwh");
  if (statement.flat === true)
    body += ` It is within ${fmt(tie * 100, 0)}% of that at every tariff searched, so no single tariff stands out: read the curve.`;
  else if (second !== null)
    body += ` A second tariff, USD ${f3(second)}/kWh, ${near} ${fmt(tie * 100, 0)}% of it, so no single tariff stands out: read the curve.`;
  return `${head} ${body}`;
}

/** Whether one tariff stands out on the subsidy curve: a flat curve, a second valley within the tie
 * share, the smallest at an end of the range, or one valley with the tariffs near it. `facts` is
 * the search's (`least_subsidy`) or the loop's statement, which keeps them once MicroGridsPy's
 * sizing is swapped in; with neither, nothing. `long` is the curve's note, otherwise the tile's
 * line. */
export function leastSubsidyFlag(facts: Rec, long = false): string {
  const near = (at(facts, "near_usd_kwh") ?? []) as number[];
  if (!("flat" in facts) && !("end" in facts) && near.length !== 2) return "";
  const tie = `${fmt((num(facts, "tie_share") ?? 0.1) * 100, 0)}%`;
  const t2 = num(facts, "second_usd_kwh") ?? num(facts, "second", "tariff_usd_kwh");
  // the second valley's figure: its grant, or before the grant its shortfall
  const s2 = headlineFigure(perConnection(at(facts, "second")));
  const span = near.length === 2 ? `from USD ${f3(near[0])} to ${f3(near[1])}/kWh` : null;
  const end = str(facts, "end");
  if (facts.flat === true)
    return long
      ? `The curve is flat: every tariff searched comes within ${tie} of the smallest, so no single tariff stands out.`
      : `flat, every tariff within ${tie} of it`;
  if (t2 !== null) {
    return long
      ? `Two valleys: USD ${f3(t2)}/kWh needs ${s2 !== null ? `USD ${fmt(s2, 0)} per connection` : "a figure the loop could not size"}, within ${tie} of the smallest, so no single tariff stands out.`
      : `a second valley within ${tie} at USD ${f3(t2)}/kWh`;
  }
  // the top of a range bounded by the affordable tariff is that tariff
  const bounded = num(facts, "bound_usd_kwh") !== null;
  if (end === "ceiling" || end === "floor") {
    const which =
      end === "floor"
        ? "the lowest tariff the loop runs"
        : bounded
          ? "the affordable tariff, the top of its range"
          : "the top of the range, where block 3's curve ends";
    return long
      ? `The smallest sits at ${which}, and it still falls there.${span ? ` Tariffs ${span} come within ${tie} of it.` : ""}`
      : end === "floor"
        ? "at the bottom of the range and still falling"
        : bounded
          ? "at the affordable tariff and still falling"
          : "at the top of the range and still falling";
  }
  return long
    ? `One valley${span ? `: tariffs ${span} come within ${tie} of the smallest` : ""}.`
    : span
      ? `within ${tie} ${span}`
      : "one valley";
}

/** The whole range's smallest subsidy, the headline's second line: where it sits, with the ceiling
 * flag and the share of households that still connect there. */
export function unboundedLine(ub: Rec): string {
  const t = num(ub, "tariff_usd_kwh");
  const where = str(ub, "where");
  const share = num(ub, "connection_share_p50");
  const at_ =
    where === "ceiling"
      ? ", the top of block 3's curve, still falling"
      : where === "priced_out"
        ? ", where households are priced out, still falling"
        : where === "floor"
          ? ", the lowest tariff the loop runs, still falling"
          : "";
  return [
    t !== null ? `at USD ${f3(t)}/kWh${at_}` : "",
    share !== null ? `${fmt(share * 100, 0)}% of households connect there` : "",
  ]
    .filter(Boolean)
    .join("; ");
}

/** The smallest subsidy's tile line: its tariff with the gap per kWh beside it, the offer's figure
 * to compare (as the tile's), and whether one tariff stands out. */
export function leastSubsidySub(ls: Rec, t: number, offerSubsidy: number | null, facts: Rec): string {
  const gap = num(ls, "gap_usd_kwh");
  return [
    `at USD ${f3(t)}/kWh${gap !== null ? `, a gap of USD ${f3(gap)}/kWh` : ""}`,
    ...(offerSubsidy !== null ? [`USD ${fmt(offerSubsidy, 0)} at the offer`] : []),
    leastSubsidyFlag(facts),
  ]
    .filter(Boolean)
    .join("; ");
}

/** The loop's result in a sentence from its `statement` and the point's figures (the
 * TypeScript twin of `gisele.api.affordability.statement_text`). */
export function statementText(
  statement: Rec | null | undefined,
  point: Rec | null | undefined,
  unbounded?: Rec | null,
): string | null {
  if (!statement) return null;
  const cr = num(point, "cost_reflective_usd_kwh");
  const id = str(statement, "id");
  if (id === "below_floor") {
    const floor = num(statement, "min_tariff_usd_kwh") ?? 0;
    const needs = cr !== null ? `the system needs USD ${f3(cr)}/kWh, ` : "";
    return `Every tariff covers cost: at the business model's tariff ${needs}at or under USD ${f3(floor)}/kWh, the lowest tariff the loop runs a pass at.`;
  }
  if (id === "no_tariff") return `No tariff covers cost: ${str(statement, "why") ?? "no tariff recovers the cost"}.`;
  if (id === "least_subsidy") {
    const text = leastSubsidyText(statement, point, unbounded);
    const passes = num(statement, "passes");
    return passes
      ? `The loop did not settle in ${fmt(passes)} passes and the gap never changed sign, so no price in its range covers the cost. ${text}`
      : text;
  }
  if (id === "least_gap") {
    const t = num(statement, "tariff_usd_kwh") ?? 0;
    const text = leastGapText(t, cr, str(statement, "where") ?? "ceiling");
    const passes = num(statement, "passes");
    return passes
      ? `The loop did not settle in ${fmt(passes)} passes and the gap never changed sign, so no price in its range covers the cost. ${text}`
      : text;
  }
  return null;
}

/** The first sentence of a text, and the rest. */
function split(text: string): [string, string] {
  const cut = text.indexOf(". ");
  return cut > 0 ? [text.slice(0, cut + 1), text.slice(cut + 2)] : [text, ""];
}

/** MicroGridsPy's pass (mgpy/33): where its figure at the loop's point lay outside the
 * loop's tolerance, it ran once more at the tariff its gap gives and stopped there; the
 * sentence names the pass's tariff, MicroGridsPy's own need there and whether it lands
 * inside. */
export function mgpyPassLine(pass: Rec | null | undefined): string {
  if (!pass) return "";
  // fixed digits, so a figure against a tolerance reads to its last digit
  const usdx = (v: number | null, d: number): string => (v === null ? "–" : `USD ${v.toFixed(d)}`);
  const t2 = num(pass, "tariff_usd_kwh");
  // MicroGridsPy's own need at the pass, as the headline quotes its own need at the point;
  // the gap against the tolerance is on the loop's basis, the figure the test reads
  const need = num(pass, "need_usd_kwh") ?? num(pass, "compared_usd_kwh");
  if (t2 === null) return "";
  if (need === null) return `One more MicroGridsPy pass at ${usdx(t2, 3)} per kWh gave no cost-covering tariff.`;
  if (pass.within_tolerance === true) {
    return `MicroGridsPy ran once more at ${usdx(t2, 3)} per kWh, the tariff its gap gives, and needs ${usdx(need, 3)} there, within the loop's tolerance: on its sizing the cost-covering tariff is ${usdx(t2, 3)} per kWh.`;
  }
  const gap = num(pass, "gap_usd_kwh");
  const tol = num(pass, "tolerance_usd_kwh");
  const signed = gap === null ? "–" : `USD ${gap > 0 ? "+" : ""}${gap.toFixed(4)}`;
  return `One more MicroGridsPy pass at ${usdx(t2, 3)} per kWh needs ${usdx(need, 3)}, a gap of ${signed} on the loop's basis against a tolerance of ${usdx(tol, 4)}: it is not iterated further.`;
}

/** The loop's output in one of the three outcomes, as words. */
export function loopOutcome(aff: Rec | null | undefined): Outcome {
  if (!aff) return { kind: "none", headline: "", detail: "", step: null };
  const status = str(aff, "status") ?? "";
  // the loop's own message, in the tariff names every page uses
  const message = tariffWords(str(aff, "message") ?? "");
  const reason = str(aff, "reason") ?? "";
  const point = verdictPoint(aff);
  // once MicroGridsPy is done: its outcome at the verdict's tariff (the swapped view)
  const mgOutcome = (at(aff, "mgpy_outcome") ?? null) as Rec | null;
  const turned = mgOutcome?.flips === true;
  const passLine = mgpyPassLine((at(mgOutcome, "pass") ?? null) as Rec | null);
  const cr = num(point, "cost_reflective_usd_kwh");
  if (status === "fixed_point") {
    const t = num(aff, "fixed_point", "tariff_usd_kwh") ?? num(aff, "verdict_supply", "tariff_usd_kwh");
    if (turned) {
      return {
        kind: "fixed_point",
        headline: `At ${usd(t, 3)} per kWh, where the loop met on the preview's sizing, MicroGridsPy's system needs ${usd(cr, 3)} per kWh: that price does not cover the cost there.`,
        detail: passLine,
        step: null,
      };
    }
    const passes = num(aff, "pass_count") ?? ((at(aff, "passes") ?? []) as Rec[]).length;
    const hh = at(aff, "fixed_point", "households") as Rec | undefined;
    // where the full year lay outside the loop's tolerance of the search's point, the point
    // is the detailed pass on the full year, the search's point beside it (affordability/22)
    const searched = num(aff, "fixed_point", "search_point", "tariff_usd_kwh");
    const after =
      searched === null
        ? `After ${fmt(Math.max(passes - 1, 0))} passes`
        : `After ${fmt(Math.max(passes - 1, 0))} passes and one more on the full year, the detailed pass`;
    const connect =
      hh && typeof hh.p50 === "number"
        ? `${after}; ${fmt(Number(hh.p50))} households connect there (P10 to P90 ${fmt(Number(hh.p10))} to ${fmt(Number(hh.p90))}).`
        : searched === null
          ? ""
          : `${after}.`;
    const beside = searched === null ? "" : ` The search on representative days met at ${usd(searched, 3)} per kWh.`;
    // MicroGridsPy's pass where its figure lay outside the tolerance on the other side
    const detail = [`${connect}${beside}`.trim(), passLine].filter(Boolean).join(" ");
    return { kind: "fixed_point", headline: `The cost-covering tariff is ${usd(t, 3)} per kWh.`, detail, step: null };
  }
  if (status === "never_meet") {
    const statement = (at(aff, "statement") ?? null) as Rec | null;
    // the whole range's smallest subsidy only on the sizing it was read on: after the
    // swap, the loop's facts carry its tariff and none of its figures
    const composed = statementText(statement, point, (at(aff, "least_subsidy", "unbounded") ?? null) as Rec | null);
    if (turned) {
      const t = num(aff, "verdict_supply", "tariff_usd_kwh");
      return {
        kind: "never_meet",
        headline: `At ${usd(t, 3)} per kWh, where the ${at(aff, "least_subsidy") ? (perConnection(at(aff, "least_subsidy")).beforeGrant ? "search's figure was smallest" : "grant was smallest") : "gap was least"} on the preview's sizing, MicroGridsPy's system needs ${usd(cr, 3)} per kWh, at or under the tariff: price and uptake meet there.`,
        detail: "",
        step: null,
      };
    }
    // a run saved before the loop's words carried no figure keeps its stored sentence
    const verdict = composed ?? str(aff, "verdict");
    const [headline, rest] = verdict ? split(verdict) : ["No price covers the cost.", ""];
    const why = REASONS[reason];
    const detail = [rest, why && !rest.toLowerCase().includes(why.slice(0, 20)) ? sentence(`Why: ${why}`) : "", sentence(message)]
      .filter(Boolean)
      .join(" ");
    return { kind: "never_meet", headline, detail, step: null };
  }
  if (status === "infeasible") {
    const inf = (at(aff, "infeasible") ?? {}) as Rec;
    if (typeof inf.label === "string") {
      // no network to cost: the label, never a figure that leaves the network out
      const why = typeof inf.reason === "string" ? inf.reason : "";
      return {
        kind: "no_network",
        headline: sentence(inf.label),
        detail: why ? sentence(`Block 7 found no design: ${why}`) : "",
        step: typeof inf.step === "string" ? inf.step : "block7",
      };
    }
    const step = typeof inf.step === "string" ? inf.step : reason || null;
    const title = typeof inf.title === "string" ? inf.title : step ?? "a step";
    const why = typeof inf.reason === "string" ? inf.reason : message;
    const t = typeof inf.tariff_usd_kwh === "number" ? ` at ${usd(inf.tariff_usd_kwh, 3)} per kWh` : "";
    return {
      kind: "infeasible",
      headline: `Infeasible: ${title.toLowerCase()} could not compute${t}, so there is no verdict.`,
      detail: sentence(why),
      step,
    };
  }
  if (status === "fixed_offer") {
    return {
      kind: "fixed_offer",
      headline: "Fixed-offer mode: the offer tariff is the price.",
      detail: "The gap above is the gap at it; the loop does not run.",
      step: null,
    };
  }
  // a run saved before the three outcomes: its words
  return { kind: "none", headline: sentence(status.replace(/_/g, " ")), detail: sentence(message), step: null };
}

export function LoopVerdict({ aff, onRerun }: { aff: Rec | null | undefined; onRerun?: () => void }): ReactNode {
  const o = loopOutcome(aff);
  if (o.kind === "none" && !o.headline) return null;
  const cls = o.kind === "fixed_point" && at(aff, "mgpy_outcome", "flips") !== true ? "callout info" : "callout";
  return (
    <div className={cls} data-testid="loop-outcome" data-outcome={o.kind}>
      <b>{o.headline}</b> {o.detail}{" "}
      {/* where the second line goes while its step computes, or if it failed: the verdict above is
         finished either way */}
      {o.kind === "never_meet" && at(aff, "least_subsidy", "range") === "pending" && (
        <span className="waiting" data-testid="second-line">
          Computing the unbounded comparison.{" "}
        </span>
      )}
      {o.kind === "never_meet" && at(aff, "least_subsidy", "range") === "failed" && (
        <span className="waiting" data-testid="second-line">
          The unbounded comparison could not compute.{" "}
        </span>
      )}
      {o.kind === "infeasible" && onRerun && (
        <button className="link" onClick={onRerun}>
          start the run again
        </button>
      )}
    </div>
  );
}
