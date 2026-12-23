// Bankability (docs/bankability-spec.md, sections A to H): the answer of `GET
// /api/runs/{id}/bankability`, read only on the run. Every figure, label and sentence is the
// route's own; this module only reads it, words its IRR as the route rules it, and turns its tables
// into CSV. Nothing is computed here.
//
// The default answer is read once per run (the server keeps the answer); D's what-if loan terms are
// asked only when a reader edits them.

import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { fmt } from "./components/Num";

export type Rec = Record<string, unknown>;
export type Column = "affordable" | "cost_covering";

/** The loan terms a reader may try (the route's bounds, `bankability.TERM_BOUNDS`). */
export interface Terms {
  dscr?: number;
  tenor_years?: number;
  rate_real?: number;
  currency?: "hard" | "local";
  gearing_cap?: number;
}

export const TERM_BOUNDS = {
  dscr: [1, 10],
  tenor_years: [1, 40],
  rate_real: [-0.5, 1],
  gearing_cap: [0, 1],
} as const;

/** The terms a request carries: only the ones set, as the reader typed them, so a default read
 * stays the kept one. The route judges the bounds (a 422 shows its own words); the inputs carry
 * them as hints. */
export function termsQuery(t: Terms): Record<string, string | number> {
  const q: Record<string, string | number> = {};
  for (const k of ["dscr", "tenor_years", "rate_real", "gearing_cap"] as const) {
    const v = t[k];
    if (typeof v === "number" && Number.isFinite(v)) q[k] = v;
  }
  if (t.currency === "hard" || t.currency === "local") q.currency = t.currency;
  return q;
}

/** A refusal in the route's own words: its detail as it gave it, a message or each rule's. */
export function routeWords(e: unknown): string {
  if (e instanceof ApiError) {
    const d = e.detail as unknown;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((x) => (x && typeof x === "object" && "msg" in x ? String((x as { msg: unknown }).msg) : String(x))).join("; ");
    if (d && typeof d === "object" && "detail" in d) return routeWords(Object.assign(new ApiError(e.status, (d as { detail: unknown }).detail)));
  }
  return e instanceof Error ? e.message : String(e);
}

/** The answer for a run and its terms: null while it is read, with why when it failed. */
export function useBankability(runId: string | null, terms: Terms): { data: Rec | null; error: string | null; key: string } {
  const q = termsQuery(terms);
  const key = `${runId ?? ""}?${new URLSearchParams(Object.entries(q).map(([k, v]) => [k, String(v)])).toString()}`;
  const [got, setGot] = useState<{ key: string; data: Rec | null; error: string | null } | null>(null);
  useEffect(() => {
    if (!runId) return;
    let live = true;
    api
      .bankability(runId, q)
      .then((d) => live && setGot({ key, data: d, error: null }))
      .catch((e: unknown) => live && setGot({ key, data: null, error: routeWords(e) }));
    return () => {
      live = false;
    };
    // the key carries the run and the terms
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return got && got.key === key ? { data: got.data, error: got.error, key } : { data: null, error: null, key };
}

export const rec = (x: unknown): Rec => (x && typeof x === "object" && !Array.isArray(x) ? (x as Rec) : {});
export const list = (x: unknown): Rec[] => (Array.isArray(x) ? (x.filter((r) => r && typeof r === "object") as Rec[]) : []);
export const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
export const str = (x: unknown): string | null => (typeof x === "string" && x.trim() ? x : null);

/** A rate as a percentage: 0.1206 reads "12.1%". */
export function pct(x: unknown, digits = 1): string {
  const v = num(x);
  return v === null ? "–" : `${fmt(v * 100, digits)}%`;
}

export function usd(x: unknown, digits = 0): string {
  const v = num(x);
  return v === null ? "–" : `USD ${fmt(v, digits)}`;
}

/** An IRR in the route's words: a single rate where there is one; where the flows change sign more
 * than once, the warning and every rate found, never one chosen; and "no IRR" where none brings
 * the value to zero. */
export function irrWords(irr: unknown): { figure: string; note: string | null; status: string } {
  const r = rec(irr);
  const status = str(r.status) ?? "none";
  const label = str(r.label);
  const both = (real: unknown, nominal: unknown) => `${pct(real)} real, ${pct(nominal)} nominal in USD`;
  if (status === "unique") return { figure: both(r.real, r.nominal_usd), note: null, status };
  if (status === "one_found") return { figure: both(r.real, r.nominal_usd), note: label, status };
  if (status === "not_unique") {
    const roots = (Array.isArray(r.roots_real) ? r.roots_real : []).map((x) => pct(x)).join(" and ");
    return { figure: label ?? "IRR not unique", note: roots ? `rates found: ${roots} real` : null, status };
  }
  return { figure: label ?? "no IRR", note: null, status };
}

/** A benchmark's figure and its unit apart, so a table can hold the figure on its line and put a
 * long unit under it: "433" over "USD per connection"; a share or a ratio has no unit. */
export function benchmarkParts(b: Rec): { fig: string; unit: string } {
  const whole = benchmarkValue(b);
  const unit = str(b.unit) ?? "";
  return unit && whole.endsWith(` ${unit}`) ? { fig: whole.slice(0, -unit.length - 1), unit } : { fig: whole, unit: "" };
}

/** A benchmark's figure in words: a value, or a range low to high, with its unit. */
export function benchmarkValue(b: Rec): string {
  const unit = str(b.unit) ?? "";
  // a ratio as a multiple: a DSCR of 2 reads "2x"
  const ratio = unit === "ratio";
  const share = /per year|share|rate|margin|ratio of|of capex/i.test(unit) && !/USD/i.test(unit);
  const one = (x: unknown) => {
    const v = num(x);
    if (v === null) return null;
    if (ratio) return `${fmt(v, 2)}x`;
    return share && Math.abs(v) <= 3 ? pct(v) : fmt(v, v < 10 ? 2 : 0);
  };
  const lo = one(b.low);
  const hi = one(b.high);
  const v = one(b.value);
  const fig = lo !== null && hi !== null ? `${lo} to ${hi}` : v ?? lo ?? hi ?? "–";
  return share || ratio ? fig : `${fig} ${unit}`.trim();
}

// ---- tables as CSV (every table on the page carries one)

const cell = (x: unknown): string => {
  const s = x === null || x === undefined ? "" : String(x);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

export function csv(header: string[], rows: unknown[][]): string {
  return [header, ...rows].map((r) => r.map(cell).join(",")).join("\n");
}

export function csvHref(text: string): string {
  return `data:text/csv;charset=utf-8,${encodeURIComponent(text)}`;
}
