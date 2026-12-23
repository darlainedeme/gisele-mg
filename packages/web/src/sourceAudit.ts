// The audit of every value the tool shows as Default. 272
// keys are model choices, design settings no source can confirm: their hover says "Model choice:"
// with the note. A key for `all` holds in every study, a `MOZ` key only in a Mozambique study. Any
// other key, and any key in another country's study, keeps today's behaviour until it is audited.
// Their rows say so, with the source, and the value is the one the tool holds; the register's tag
// stays D until the register itself carries the source. On the ratings, five demand and network
// keys became model choices; AMDA's three regional benchmarks (use per user and connections per
// site), ABB's two motor-start multiples and Uganda's 40 m service drop were cited as proxies; and
// three network voltages as ARENE's and EDM's rules for Mozambique, each figure read at its page
// first. The same day 11 resource and grid keys moved from not yet sourced to model choices: inputs
// whose default 0 means none entered, first guesses the run's own figures replace, and the model's
// own rules, none a figure an outside source holds; and 12 resource keys were cited as proxies,
// each figure read at its locator by a second reader first.

import raw from "./content/sourceAudit.csv?raw";
import { parseCsv } from "./lexiconParse";

export type Audit = "unsourced" | "model_choice" | "sourced" | "proxy";

export interface AuditRow {
  page: string;
  key: string;
  country: string;
  // unverified, mismatch, "unverified (runtime setting)", model_choice, sourced or proxy
  audit: string;
  source: string;
}

export function parseAudit(text: string): AuditRow[] {
  const [head, ...rows] = parseCsv(text);
  const at = (name: string) => head.indexOf(name);
  return rows
    .filter((r) => r.length >= 4)
    .map((r) => ({ page: r[at("page")], key: r[at("key")], country: r[at("country")], audit: r[at("audit")], source: r[at("source")] ?? "" }));
}

export const SOURCE_AUDIT: AuditRow[] = parseAudit(raw);
const BY_KEY = new Map<string, AuditRow[]>();
for (const r of SOURCE_AUDIT) BY_KEY.set(r.key, [...(BY_KEY.get(r.key) ?? []), r]);

/** A key's row for a study of this country: its own country's first, else the one for all. */
function rowOf(key: string, iso3: string | null | undefined): AuditRow | null {
  const rows = BY_KEY.get(key) ?? [];
  return rows.find((r) => r.country === iso3) ?? rows.find((r) => r.country === "all") ?? null;
}

/** What the audit says of a key in a study of this country, or null where it says nothing (an
 * unaudited key, or a Mozambique-only key in another country's study). */
export function auditOf(key: string, iso3: string | null | undefined): Audit | null {
  const r = rowOf(key, iso3);
  if (!r) return null;
  if (r.audit === "model_choice" || r.audit === "sourced" || r.audit === "proxy") return r.audit;
  return "unsourced";
}

/** A sourced or proxy key's source, as the Source column shows it, and the chip's hover. */
export function auditSource(key: string, iso3: string | null | undefined): { column: string; hover: string } | null {
  const r = rowOf(key, iso3);
  if (!r?.source || (r.audit !== "sourced" && r.audit !== "proxy")) return null;
  // the column names the source short, to its first comma, bracket or semicolon, so a narrow
  // column stays readable; the hover gives it in full
  const short = r.source.split(/,| \(|;/)[0].trim();
  return r.audit === "sourced"
    ? { column: short, hover: `Sourced, from Mozambique: ${r.source}.` }
    : { column: `${short} (proxy)`, hover: `Proxy: the value as ${r.source} states it, a source from outside Mozambique.` };
}

/** A model choice's hover: the note, as the tool's reasoning. */
export function modelChoiceText(note: string | null | undefined): string {
  return note ? `Model choice: ${note}` : "Model choice: a design setting, not a fact a source can confirm.";
}


export interface RowEvidence {
  key: string;
  source_status?: string | null;
  reference?: { label?: string | null; url?: string | null } | null;
  source_evidence?: { name?: string | null; year?: number | null; url?: string | null } | null;
}

const STATUS: Record<string, Audit> = {
  "not yet sourced": "unsourced",
  "model choice": "model_choice",
  sourced: "sourced",
  proxy: "proxy",
};

export function rowAudit(row: RowEvidence, iso3: string | null | undefined): Audit | null {
  const s = row.source_status;
  if (typeof s === "string" && s in STATUS) return STATUS[s];
  return auditOf(row.key, iso3);
}

export function rowSource(
  row: RowEvidence,
  iso3: string | null | undefined,
  name: (s: string) => string = (s) => s,
): { column: string; hover: string; url: string | null } | null {
  const s = row.source_status;
  if (typeof s !== "string" || !(s in STATUS)) {
    const old = auditSource(row.key, iso3);
    return old ? { ...old, url: null } : null;
  }
  if (s !== "sourced" && s !== "proxy") return null;
  const raw = row.source_evidence?.name ?? row.reference?.label;
  if (!raw) return null;
  // a dataset's code never reaches a reader: its reader name where the lexicon has one
  const full = name(raw);
  const short = full.split(/,| \(|;/)[0].trim();
  const url = row.reference?.url ?? row.source_evidence?.url ?? null;
  return s === "sourced"
    ? { column: short, hover: `Sourced: ${full}.`, url }
    : { column: `${short} (proxy)`, hover: `Proxy: the value as ${full} states it, a source from outside the study's country.`, url };
}
