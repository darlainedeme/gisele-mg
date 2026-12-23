// Productive use v2's small text helpers, kept out of the page so they can be tested.

export type National = {
  n?: number;
  share_below?: number;
  band?: string;
  terciles?: number[];
  source?: string;
} | null | undefined;

// "strong: a stronger case than at 74% of the 2,498 settlements in the country where it applies
// (top 26%)", the position in plain words from the nearer end
export function nationalRank(nat: National): string | null {
  if (!nat || !nat.n || nat.share_below === undefined || !nat.band) return null;
  const pct = Math.min(99, Math.max(1, Math.round(nat.share_below * 100)));
  const n = nat.n.toLocaleString("en-GB");
  return pct >= 50
    ? `${nat.band}: a stronger case than at ${pct}% of the ${n} settlements in the country where it applies (top ${100 - pct}%)`
    : `${nat.band}: a weaker case than at ${100 - pct}% of the ${n} settlements in the country where it applies (bottom ${pct}%)`;
}

// the tie note beside a candidate the criteria can't tell apart from others
export function tieNote(tiedWith: string[] | undefined): string | null {
  if (!tiedWith || tiedWith.length === 0) return null;
  return `tied with ${tiedWith.length} other${tiedWith.length === 1 ? "" : "s"}: the criteria can't tell them apart here`;
}

// pins that are evidence about the site rather than activities
export const SITE_EVIDENCE_PINS: [string, string][] = [
  ["forest_licence", "Forest licence or concession (sawmill)"],
  ["mine_anchor", "Industrial mine (anchor)"],
];
