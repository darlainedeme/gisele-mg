// Where the demand page's wealth score comes from: the relative wealth index at each building's
// cell and its rank in the cell, read as the percentile among the country's rural people, or the
// rank within the site where no index reaches or the user chose it. Its own module so a test can
// render it without the map.

import type { DemandWealth } from "../types";

const p = (x: number) => x.toFixed(2);

export function WealthScoreNote({ wealth }: { wealth: DemandWealth | null | undefined }) {
  if (!wealth) return null;
  if (wealth.source !== "rwi") {
    return (
      <p className="note" data-testid="wealth-score">
        Wealth score: {wealth.rule}, which depends on the polygon drawn.
      </p>
    );
  }
  const r = wealth.rural_percentile ?? [];
  const fallback = wealth.fallback_buildings ?? 0;
  return (
    <p className="note" data-testid="wealth-score">
      Wealth score: the relative wealth index at each household&apos;s cell and its rank in the cell
      {wealth.homestead_buildings ? " (a homestead by its roofed area among the cell's homesteads)" : ""}, as the
      percentile among the country&apos;s rural people, so it never depends on the polygon.
      {r.length === 3 ? ` Here the households sit at ${p(r[0])}, ${p(r[1])} and ${p(r[2])} (P10, P50, P90); 0.50 is the rural median.` : ""}
      {fallback > 0 ? ` ${fallback} buildings with no index within two cells take their rank within the site.` : ""}
    </p>
  );
}
