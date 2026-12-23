// Read the stored curves without a programme allocation.
import { fmt, fmtCount } from "./components/Num";
import type { AcrossCountry, AcrossLens, AcrossLensFigures, AcrossStep, AcrossView } from "./types";

export const PIPELINE_CHECK = "19-site samples per country on partial inputs: see each coverage line; not national estimates or a ranking.";
export const PIPELINE_CHECK_WHY =
  "The countries are comparable as samples: each is 19 sites on country-neutral defaults, a pipeline sample, not a national estimate, and each is read against its own threshold. The pooled curve stays labelled pooled, with any repeat a scenario observation, and nothing here is a programme's ranking across countries.";
export const POOLED = "pooled";
export const POOLED_NAME = "Pooled, pipeline samples";

// condition 4: a site whose affordable tariff is the take-up rule's, drawn with a dashed outline
export const TAKE_UP = "take_up";
export const TAKE_UP_BAR = "take-up basis: no wealth index cell within reach, so its affordable tariff is the 90% take-up rule's";
export const TAKE_UP_KEY =
  "A dashed outline marks a site on the take-up basis: its households had no consumption read (no wealth index cell within reach), so its affordable tariff is the 90% take-up rule's, not the 5% consumption rule's. It stays in the figures as computed.";

// What a coverage line reads
export const COVERAGE_READS =
  "Coverage reads today's catalogue, not the inputs an older stored batch used. A household size counted as on record can be the country table's default (D), not a measured size.";

/** The batches the page shows, in its order: the schedule's download names them, so a newer batch
 * landing after the page loaded never changes the file. */
export function batchesOf(view: AcrossView): string[] {
  return view.countries.map((c) => c.batch_id).filter((b): b is string => !!b);
}

/** What a curve's totals count (across.py's `observed`): each site once by its area's identity,
 * or its observations, with the repeats of an area already on the curve and the sites without
 * an id. Null for an answer that predates the count. */
export function observedText(t: { observations?: number; repeats?: number; unidentified?: number }): string | null {
  const { observations: n, repeats: rep = 0, unidentified: unk = 0 } = t;
  if (n === undefined) return null;
  if (!n) return "No sites on this curve.";
  if (!rep && !unk) return `${fmtCount(n)} ${n === 1 ? "site" : "sites"}, each once by its area's identity.`;
  const tail = [
    ...(rep ? [`${fmtCount(rep)} ${rep === 1 ? "repeats" : "repeat"} a site already on the curve (the same area read again, a paler bar)`] : []),
    ...(unk ? [`${fmtCount(unk)} ${unk === 1 ? "carries" : "carry"} no site identity, so a repeat among them can't be ruled out`] : []),
  ];
  return `${fmtCount(n)} site ${n === 1 ? "observation" : "observations"}: ${tail.join(", and ")}. The totals count scenario observations, not unique settlements or customers.`;
}

/** A country's household-size basis in words, its tag shown beside it and the country table's note
 * in its title. Null for an answer that predates it. */
export function sizeBasisText(country: AcrossCountry): string | null {
  const b = country.size_basis;
  if (!b) return null;
  const who = `${country.name ?? country.iso3 ?? "This country"}'s household size`;
  if (b.basis === "census") return `${who}: the census households of each site's district.`;
  if (b.value === null) return `${who}: none on record in the country table.`;
  const tail = b.secondary ? ", from a secondary source until the census tables replace it" : "";
  return `${who}: ${b.value.toFixed(1)} persons, the country table's national default${tail}.`;
}

/** The sites of a country's curve on the take-up basis (condition 4), named, up to three, and
 * the sites whose basis the table does not record. Null where there are none to name. */
export function takeUpText(f: Pick<AcrossLensFigures, "take_up" | "take_up_sites" | "basis_unrecorded">): string | null {
  const parts: string[] = [];
  const n = f.take_up ?? 0;
  if (n) {
    const names = f.take_up_sites ?? [];
    const shown = names.length > 3 ? `${names.slice(0, 3).join(", ")} and ${fmtCount(names.length - 3)} more` : names.join(", ");
    parts.push(`${fmtCount(n)} ${n === 1 ? "site" : "sites"} on the take-up basis${shown ? ` (${shown})` : ""}, included in these figures`);
  }
  const unk = f.basis_unrecorded ?? 0;
  if (unk) parts.push(`the affordable basis is not on record for ${fmtCount(unk)} ${unk === 1 ? "site" : "sites"} (a table built before it)`);
  if (!parts.length) return null;
  const text = parts.join("; ");
  return text.charAt(0).toUpperCase() + text.slice(1) + ".";
}

export function curveOf(view: AcrossView, pick: string): AcrossStep[] {
  return pick === POOLED ? view.pooled.curve : view.countries.find((c) => c.batch_id === pick)?.curve ?? [];
}

/** The connections and what is paid at or below a height of the curve, as the across view's
 * at_level gives them: a site at a negative need is paid nothing and lowers no other site's cost.
 * A step from before the view's version 2 has no paid amount, so its need where positive stands
 * for it. */
export function levelOf(steps: AcrossStep[], level: number): { connections: number; paid: number } {
  return steps.reduce((a, s) => s.subsidy <= level
    ? { connections: a.connections + s.connections, paid: a.paid + (s.paid ?? Math.max(s.need, 0)) }
    : a, { connections: 0, paid: 0 });
}

export function usdSigned(v: number): string {
  return "USD " + Math.round(v).toLocaleString("en-GB");
}

export function clearingText(country: AcrossCountry, lens: AcrossLens): string {
  const f = country.lenses[lens];
  return f.clear === null || f.judged === null
    ? `not judged: ${country.threshold.label}`
    : `${f.clear} of ${f.judged} (${fmt((f.share ?? 0) * 100, 0)}%)`;
}

export function flipsText(country: AcrossCountry): string {
  const { lost, gained, pair } = country.flips;
  return lost === null || gained === null
    ? `not judged: ${country.threshold.label}`
    : `${lost} ${lost === 1 ? "clears" : "clear"} on ${pair[0]} only, ${gained} on ${pair[1]} only`;
}
