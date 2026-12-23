// - Checks: each motor's location, where its business was recorded, and why one was left out of
//   the design, where block 7 recorded a reason (`GET /api/runs/{id}/network/motors?lens=`);
// - LV or MV: every option the network search evaluated and whether it passed, and the route of
//   one it passed, drawn on request (`GET /api/runs/{id}/network/alternatives?lens=&option=`).
// Nothing is computed here but grouping the options for the reader. The reads are in
// networkFieldsRead.ts, so the words here load without the API.

import type { FC } from "../types";
import type { MotorLine } from "./networkChecks";

export interface MotorRow {
  motor_id: string | null;
  type_id: string | null;
  status: string | null;
  motor_kw: number | null;
  building_id: string | null;
  connection_id: string | null;
  location: [number, number] | null;
  exclusion_reason: string | null;
  exclusion_source: string | null;
}

export interface MotorsAnswer {
  lens: string;
  status: string | null;
  rows: MotorRow[];
  individual_locations: "withheld" | "where recorded" | string;
}

export interface RouteOption {
  id: string;
  kind: "lv_only" | "mv_lv" | string;
  feeders?: number;
  system?: string;
  transformers_asked?: number;
  passes_p50?: boolean | null;
  passes_p90?: boolean | null;
  passes_evaluation?: boolean | null;
}

export interface AlternativesAnswer {
  lens: string;
  options: RouteOption[];
}

/** Why a motor was left out of the design, in the route's words, where block 7 recorded one. */
export function exclusionWords(row: MotorRow | undefined): string | null {
  const why = row?.exclusion_reason?.trim();
  return why ? `Left out of the design: ${why.replace(/_/g, " ")}` : null;
}

/** The motor lines with each one's recorded reason in place of the general advice; the route
 * keeps block 7's order, so a line and its row share a position. */
export function withReasons(lines: MotorLine[], answer: MotorsAnswer | null): MotorLine[] {
  if (!answer || answer.rows.length !== lines.length) return lines;
  return lines.map((m, i) => {
    const why = m.verdict === "Not checked" ? exclusionWords(answer.rows[i]) : null;
    return why ? { ...m, fix: why } : m;
  });
}

export type MotorKind = "fine" | "flagged" | "unchecked";

/** A motor's check as the map colours it: passes or fixed, flagged with no fix, or not checked. */
export const motorKind = (m: MotorLine): MotorKind => (m.verdict === "Not checked" ? "unchecked" : m.bad ? "flagged" : "fine");

/** The motors as map points where their businesses were recorded, each with its check; none
 * where the route withholds locations (the release view) or records none. */
export function motorPoints(answer: MotorsAnswer | null, lines: MotorLine[]): FC | null {
  if (!answer || answer.rows.length !== lines.length) return null;
  const features: GeoJSON.Feature[] = [];
  answer.rows.forEach((r, i) => {
    if (!r.location) return;
    const m = lines[i];
    features.push({
      type: "Feature",
      properties: { what: m.what, verdict: m.verdict, fix: m.fix, kind: motorKind(m) },
      geometry: { type: "Point", coordinates: r.location },
    });
  });
  return features.length ? ({ type: "FeatureCollection", features } as FC) : null;
}

/** What the map says of the motors, under the checks. */
export function motorMapWords(answer: MotorsAnswer | null, drawn: number): string {
  if (answer?.individual_locations === "withheld") return "Motor locations are withheld in this view, so the map colours feeder voltage results only.";
  if (drawn > 0) return `The map marks ${drawn === 1 ? "the motor" : `the ${drawn} motors`} where ${drawn === 1 ? "its business was" : "their businesses were"} recorded; point at one for its check.`;
  return "Motor locations are not recorded with these checks, so the map colours feeder voltage results only.";
}

const SYSTEM: Record<string, string> = { three_phase: "three-phase", single_phase: "single-phase", swer: "single-wire earth return" };

/** An option's result: an LV option at the central and the future load, an MV option by the
 * search's evaluation. */
export function optionResult(o: RouteOption): string {
  if (o.kind === "lv_only") {
    if (o.passes_p90 === true) return "passes at the central and the future load";
    if (o.passes_p50 === true) return "passes at the central load only";
    if (o.passes_p50 === false) return "does not pass";
    return "not evaluated";
  }
  return o.passes_evaluation === true ? "passes" : o.passes_evaluation === false ? "does not pass" : "not evaluated";
}

/** Whether the run stores a route for the option: one that passed. */
export const hasRoute = (o: RouteOption): boolean =>
  o.kind === "lv_only" ? o.passes_p90 === true || o.passes_p50 === true : o.passes_evaluation === true;

/** An option in words. */
export function optionName(o: RouteOption): string {
  if (o.kind === "lv_only") return `Low voltage only, ${o.feeders} feeder${o.feeders === 1 ? "" : "s"}`;
  const system = SYSTEM[o.system ?? ""] ?? (o.system ?? "").replace(/_/g, " ");
  return `Medium and low voltage${system ? `, ${system}` : ""}, ${o.transformers_asked} transformer${o.transformers_asked === 1 ? "" : "s"} asked`;
}

export interface OptionGroup {
  label: string;
  result: string;
  ids: string[];
}

/** The evaluated options in a few rows: neighbouring options of one kind (and one system) with
 * the same result together ("Low voltage only, 1 to 4 feeders: does not pass"). */
export function optionGroups(answer: AlternativesAnswer | null): OptionGroup[] {
  if (!answer?.options.length) return [];
  const groups: { kind: string; system: string; result: string; ns: number[]; ids: string[] }[] = [];
  for (const o of answer.options) {
    const n = o.kind === "lv_only" ? o.feeders : o.transformers_asked;
    if (typeof n !== "number") continue;
    const result = optionResult(o);
    const last = groups.at(-1);
    if (last && last.kind === o.kind && last.system === (o.system ?? "") && last.result === result && last.ns.at(-1) === n - 1) {
      last.ns.push(n);
      last.ids.push(o.id);
    } else groups.push({ kind: o.kind, system: o.system ?? "", result, ns: [n], ids: [o.id] });
  }
  return groups.map((g) => {
    const lo = g.ns[0];
    const hi = g.ns[g.ns.length - 1];
    const span = lo === hi ? `${lo}` : `${lo} to ${hi}`;
    const plural = lo !== hi || lo !== 1;
    const system = SYSTEM[g.system] ?? g.system.replace(/_/g, " ");
    const label =
      g.kind === "lv_only"
        ? `Low voltage only, ${span} feeder${plural ? "s" : ""}`
        : `Medium and low voltage${system ? `, ${system}` : ""}, ${span} transformer${plural ? "s" : ""} asked`;
    return { label, result: g.result, ids: g.ids };
  });
}

const KIND_WORDS = (kind: string, system: string): string => {
  if (kind === "lv_only") return "Low voltage only";
  const sys = SYSTEM[system] ?? system.replace(/_/g, " ");
  return `Medium and low voltage${sys ? `, ${sys},` : ""}`;
};

/** The evaluated options in one sentence a kind, the passing results first: "Low voltage only
 * passes at the central and the future load with 5 feeders, and does not pass with 1 to 4 or
 * 6 to 8." */
export function optionsSentence(answer: AlternativesAnswer | null): string | null {
  const groups = optionGroups(answer);
  if (!groups.length || !answer) return null;
  // each group's kind and span, from its first and last option
  const byId = new Map(answer.options.map((o) => [o.id, o]));
  const kinds: { key: string; words: string; unit: string; results: Map<string, string[]> }[] = [];
  for (const g of groups) {
    const first = byId.get(g.ids[0])!;
    const last = byId.get(g.ids[g.ids.length - 1])!;
    const n = (o: RouteOption) => (o.kind === "lv_only" ? o.feeders : o.transformers_asked);
    const span = n(first) === n(last) ? `${n(first)}` : `${n(first)} to ${n(last)}`;
    const key = `${first.kind}|${first.system ?? ""}`;
    let k = kinds.find((x) => x.key === key);
    if (!k) {
      k = { key, words: KIND_WORDS(first.kind, first.system ?? ""), unit: first.kind === "lv_only" ? "feeders" : "transformers asked", results: new Map() };
      kinds.push(k);
    }
    k.results.set(g.result, [...(k.results.get(g.result) ?? []), span]);
  }
  const rank = (r: string) => (r.startsWith("passes") ? 0 : r === "does not pass" ? 1 : 2);
  const sentences = kinds.map((k) => {
    const parts = [...k.results.entries()].sort((a, b) => rank(a[0]) - rank(b[0]));
    const said = parts.map(([result, spans], i) => {
      const unit = i === 0 || (spans.length === 1 && spans[0] === "1") ? ` ${spans.length === 1 && spans[0] === "1" ? k.unit.replace(/^feeders/, "feeder").replace(/^transformers/, "transformer") : k.unit}` : "";
      return `${result} with ${spans.join(" or ")}${unit}`;
    });
    return `${k.words} ${said.join(", and ")}.`;
  });
  const total = answer.options.length;
  return `The network search evaluated ${total} option${total === 1 ? "" : "s"}. ${sentences.join(" ")}`;
}

/** Where the picked option's route stands, beside the picker. */
export function routeWords(option: string | null, route: FC | null | undefined): string | null {
  if (option === null) return null;
  if (route === undefined) return "reading its route…";
  return route === null ? "the run stores no route for this option" : "drawn dashed over the kept design";
}
