// Community, Homesteads: the census check (P4 keeps it on Community). It says which count it checks, the
// tool's own count of households from the site's buildings, and links to Baseline, where the customers
// demand runs on are counted. Each figure goes by the lexicon's name: Population grid (WorldPop),
// Households (estimated from buildings), People per household, and the ratio, Population grid over the
// tool's count.

import { fmt, fmtGrouped } from "../components/Num";
import { Callout } from "../components/ui";

/** Whether the twin's people and WorldPop's are far enough apart to say so. */
export const disagrees = (ratio: number | null): ratio is number => ratio !== null && (ratio < 0.6 || ratio > 1.6);

export function CensusCheck({
  worldpop,
  twinPeople,
  twinHouseholds,
  ratio,
  onBaseline,
}: {
  worldpop: number;
  twinPeople: number;
  twinHouseholds: number;
  ratio: number | null;
  onBaseline: () => void;
}) {
  if (!disagrees(ratio)) return null;
  return (
    <Callout>
      <span data-testid="census-check">
        <b>The two population counts disagree.</b> Population grid puts {fmtGrouped(worldpop)} people in the site,
        and the tool&apos;s own count from buildings {fmtGrouped(twinPeople)}: Households (estimated from buildings),{" "}
        {fmtGrouped(twinHouseholds)}, at the site&apos;s People per household (Study options&apos; Household size). Population grid
        over the tool&apos;s count is {fmt(ratio, 2)}. The context page says how each is made, and the field survey settles it.
        The customers demand runs on are counted on{" "}
        <button className="link" onClick={onBaseline}>
          Demand, Baseline
        </button>
        .
      </span>
    </Callout>
  );
}
