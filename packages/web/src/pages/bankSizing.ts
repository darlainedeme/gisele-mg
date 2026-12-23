// Which sizing each Bankability column's plant and cost come from (
// reading of the route). Both columns are read on the investor's view from the affordability step's
// own stored points: the affordable tariff's at `at_affordable`, the cost-covering tariff's at
// `fixed_point`. Each point names the engine that sized its plant (`supply.engine`); the line says
// so in the lexicon's words, never written by hand, and is left out where the run stores no engine.

import { at, num, str } from "./common";

export type BankColumn = "affordable" | "cost_covering";

// the lexicon's reader names for the two engines (content/lexicon.csv: Quick sizing, Detailed sizing)
const ENGINE_WORDS: Record<string, string> = {
  preview: "the quick sizing",
  mgpy: "the detailed sizing",
  MicroGridsPy: "the detailed sizing",
};

const POINT: Record<BankColumn, string> = { affordable: "at_affordable", cost_covering: "fixed_point" };

/** The engine that sized a column's plant, in the reader's words, or null where the run has none. */
export function columnSizing(aff: unknown, which: BankColumn): string | null {
  const engine = str(aff, POINT[which], "supply", "engine");
  return engine ? (ENGINE_WORDS[engine] ?? null) : null;
}

/** How far the detailed sizing's net present cost is from the quick sizing's at the same point, as
 * the run's own agreement row stores it (a share, its sign dropped), or null where it has none. */
export function npcAgreement(mgpy: unknown): number | null {
  const rows = (at(mgpy, "agreement", "rows") ?? []) as unknown[];
  const row = rows.find((r) => str(r, "quantity") === "Net present cost, USD");
  const d = row ? num(row, "difference") : null;
  return d === null ? null : Math.abs(d);
}

const pct = (share: number) => `${(Math.round(share * 1000) / 10).toFixed(1).replace(/\.0$/, "")}%`;

/** The line under the column switch for the column shown, or null where the run names no engine. */
export function columnSizingLine(which: BankColumn, aff: unknown, mgpy: unknown): string | null {
  const sizing = columnSizing(aff, which);
  if (!sizing) return null;
  if (which === "affordable") {
    return `The plant and its cost in this column are ${sizing}'s at the affordable tariff, the plant the grant is costed on.`;
  }
  const lead = `The plant and its cost in this column are ${sizing}'s where price and uptake meet.`;
  // Supply shows the detailed sizing's plant; where this column's is the quick sizing's, say how
  // close the two are, from the run's own agreement row
  const gap = sizing === ENGINE_WORDS.preview ? npcAgreement(mgpy) : null;
  return gap === null ? lead : `${lead} Supply shows the detailed sizing's plant at the same tariff, within ${pct(gap)} of it in net present cost.`;
}
