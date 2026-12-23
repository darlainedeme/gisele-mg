// The Portfolio page's words for a comparison: a run's name in the pickers, a cell, the difference,
// and the rows one lens shows. Kept apart from the page so the tests read them without the API.

import { fmt, fmtShare } from "./components/Num";
import { lookup } from "./lexicon";
import type { CompareRow, RunSummary } from "./types";

export const LENSES = ["planner", "investor"] as const;
export type Lens = (typeof LENSES)[number];

export function runLabel(r: RunSummary): string {
  const when = r.created_at ? r.created_at.slice(0, 16).replace("T", " ") : "";
  // an internal run says its kind, when the switch lists it
  const kind = r.kind && r.kind !== "study" ? ` · ${r.kind}` : "";
  return `${r.name ?? r.site_id}${r.iso3 ? `, ${r.iso3}` : ""}${kind} · ${when} · ${r.run_id.slice(-6)}`;
}

export function cell(v: unknown, unit: string): string {
  if (v === null || v === undefined) return "–";
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (typeof v === "number") return unit === "share" ? fmtShare(v) : fmt(v);
  if (typeof v === "string") return v;
  return JSON.stringify(v);
}

export function diffText(r: CompareRow): string {
  if (r.diff === null) return r.a === r.b ? "same" : "–";
  if (r.diff === 0) return "same";
  const d = r.unit === "share" ? `${r.diff > 0 ? "+" : ""}${fmt(r.diff * 100, 1)} pts` : `${r.diff > 0 ? "+" : ""}${fmt(r.diff)}`;
  return r.rel === null ? d : `${d} (${r.rel > 0 ? "+" : ""}${fmt(r.rel * 100, 0)}%)`;
}

/** The rows for one lens: the rows every lens shares, and this lens's own. */
export function rowsFor(rows: CompareRow[], lens: Lens): CompareRow[] {
  return rows.filter((r) => r.lens === null || r.lens === lens);
}

/** The flags a run raised by their reader names: "Already electrified, grid
 * location uncertain", never the flags' keys. */
export function flagList(keys: string[]): string {
  if (!keys.length) return "none";
  return keys
    .map((k, i) => {
      const name = lookup(k)?.reader || k.replaceAll("_", " ");
      return i === 0 ? name : name.charAt(0).toLowerCase() + name.slice(1);
    })
    .join(", ");
}
