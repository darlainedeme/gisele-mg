// The context page's people and wealth panels: the population as a number and a range with the
// gridded counts beside it, and the site's relative wealth index with the households' consumption.
// Their own module so a test can render them without the map.

import { Num, TagChip, fmt } from "../components/Num";
import { PriceDate } from "../components/PriceDate";
import { Block } from "../components/ui";
import type { ContextSheet, Indicator, WealthPanel } from "../types";
import { useContext } from "react";
import { RwiLicence } from "../components/RwiLicence";
import { ranksFor } from "../ranks";
import { RanksContext } from "../ranksContext";

export function PopulationBlock({ sheet }: { sheet: ContextSheet }) {
  const pop = ind(sheet, "people.population");
  const wp = numOf(sheet, "people.population_worldpop");
  const gh = numOf(sheet, "people.population_ghsl");
  const pph = ind(sheet, "people.persons_per_household");
  const ratio = ind(sheet, "people.gridded_over_twin");
  const band = pop?.value.band;
  if (!pop) return null;
  return (
    <Block
      title="How many people live here"
      how="The proposed number is the twin's: the households Demand's Baseline counts by the household rule on Community (homesteads by default), each household's size drawn from the DHS's households by size in the province. The range covers those household sizes only. WorldPop and GHS-POP stand beside it, never merged."
    >
      <div className="tiles" data-testid="population">
        <div className="tile">
          <div className="tl">Population, proposed (P10 to P90)</div>
          <div className="tv">
            <Num v={pop.value} digits={0} />
          </div>
          {band && (
            <div className="ts">
              {fmt(band.p10, 0)} to {fmt(band.p90, 0)}
            </div>
          )}
        </div>
        <div className="tile">
          <div className="tl">WorldPop 2025</div>
          <div className="tv">{wp === null ? "not read" : fmt(wp, 0)}</div>
        </div>
        <div className="tile">
          <div className="tl">GHS-POP 2025</div>
          <div className="tv">{gh === null ? "not read" : fmt(gh, 0)}</div>
        </div>
        {pph && (
          <div className="tile">
            <div className="tl">{pph.label}</div>
            <div className="tv">
              <Num v={pph.value} digits={1} />
            </div>
          </div>
        )}
      </div>
      {pop.value.note && <p className="note">{pop.value.note}</p>}
      {ratio?.value.note && <p className="note">{ratio.value.note}</p>}
    </Block>
  );
}

// what Wealth and consumption reads, for any country with the wealth inputs
export const WEALTH_HOW =
  "Meta's relative wealth index at each building's 2.4 km cell, adjusted by the footprint's rank among every residential building of the cell (a homestead's household by its homestead's roofed area among the cell's homesteads), so it never depends on the polygon, read against the World Bank's consumption distribution for the site's country (PIP, the country's latest national consumption survey). Consumption, not income: PIP measures consumption.";

const SPENDING_LEVELS = ["Lower spending (20th percentile)", "Middle spending (median)", "Higher spending (80th percentile)"];

export function WealthBlock({ w, index }: { w: WealthPanel | null; index?: Indicator["value"] }) {
  const c = w?.consumption;
  const band = w?.rwi_error_band.median_household_month_usd;
  const hasIndex = index?.status === "computed" && typeof index.value === "number";
  // Older saved studies carry the site's index error in the indicator note.
  const error = hasIndex ? index.note?.match(/^error (\d+(?:\.\d+)?)\b/i)?.[1] : null;
  const nearbySpread = w?.local_spread.error_over_spread;

  if (!hasIndex && !c) return <p className="note">The wealth index is unavailable for this site.</p>;
  return (
    <Block title="Wealth and household spending" how={WEALTH_HOW}>
      {hasIndex && (
        <div data-testid="wealth-index">
          <b>Site's relative wealth index</b> <Num v={{ ...index, note: null }} digits={3} bare />
          <p className="note" data-testid="wealth-noise">
            {error ? `The estimated error is about ${fmt(Number(error), 2)} index points. ` : ""}
            {nearbySpread != null && nearbySpread > 1
              ? "Typical differences between nearby areas are smaller than the uncertainty, so the index gives a rough picture of local wealth."
              : "The index is an estimate of relative wealth from the areas where the site's buildings are located."}
          </p>
        </div>
      )}
      {c ? (
        <>
          <div data-testid="consumption">
            <b>Estimated household spending per month</b> <TagChip tag="proxy" />
            <dl className="wealth-spending">
              {SPENDING_LEVELS.map((label, i) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>{c.currency} {fmt(c.household_month_lcu[i], 0)} (USD {fmt(c.household_month_usd[i], 2)})</dd>
                </div>
              ))}
            </dl>
          </div>
          <p className="note">
            {c.persons_per_household} people per household (
            {c.persons_source ?? "the provincial household survey"}
            ){c.persons_tag && <> <TagChip tag={c.persons_tag} /></>}, at {c.price_year} prices
            and {c.currency} {fmt(c.fx_per_usd, 2)} per USD <PriceDate price="fx_per_usd" />.
            {band?.length === 3 && ` With uncertainty in the index, the estimate for a middle-spending household ranges from USD ${fmt(band[0], 0)} to ${fmt(band[2], 0)} per month (10th to 90th percentile).`}
          </p>
        </>
      ) : <p className="note">Household spending estimates are unavailable for this site.</p>}
    </Block>
  );
}

/** Context > Wealth's credit for the Relative Wealth Index: the page's one line, unless the rank
 * rows after the content show the index, whose line is then the page's. */
export function WealthCredit() {
  const { ranks } = useContext(RanksContext);
  if (ranksFor(ranks, "context/wealth").some(([key]) => key === "rwi")) return null;
  return <RwiLicence />;
}

export function ind(sheet: ContextSheet, key: string): Indicator | undefined {
  return sheet.indicators.find((i) => i.key === key);
}

export function numOf(sheet: ContextSheet, key: string): number | null {
  const v = ind(sheet, key)?.value;
  return v && v.status === "computed" && typeof v.value === "number" ? v.value : null;
}
