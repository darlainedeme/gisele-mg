// Supply, Sizes: the three prices in one plain line. Demand and Network are drawn at the offer, the
// tariff the study starts from. Once the detailed sizing is in, Supply and Costs are drawn at the
// business model's tariff, the point the loop settles on, where the uptake that tariff brings is
// the load sized.

import { fmt } from "../components/Num";
import { offerDrawn, pageTariff, type Drawn } from "../drawnAt";
import type { Study } from "../study";
import { num, str, type Rec } from "./common";

// why the business model's tariff is the one sized, by the loop's kind of point
const WHY: Record<string, string> = {
  fixed_point: "the price that pays for the system at the uptake it brings",
  least_subsidy: "the price that needs the smallest subsidy, as no price covers the cost",
  least_gap: "the price closest to covering the cost, as no price covers it",
};

const usd = (t: number | null) => (t === null ? "–" : `USD ${fmt(t, 3)}/kWh`);

/** The three prices in one plain line: the offer the study starts from, the affordable tariff the
 * headline grant is read at, and what the power plant alone costs for each kWh it serves. The
 * plant's cost is the sizing's own on the page: the detailed sizing's net present cost over the
 * energy it serves, discounted, once its sizes are shown, else the first estimate's. */
export function pricesLine(study: Study, b: unknown): { text: string; why: string } | null {
  const offer = offerDrawn(study);
  if (!offer || offer.tariff === null) return null;
  // the loop's own output before the detailed sizing's swap keeps the affordable point (Summary reads it so)
  const affordable = num(study.lensView(study.lens).unswapped.affordability, "at_affordable", "tariff_usd_kwh");
  const lcoe = study.swapped ? (num(study.blocks.block6_mgpy, "lcoe_usd_kwh") ?? num(b, "lcoe_usd_kwh")) : num(b, "lcoe_usd_kwh");
  const parts = [
    `${cap(offer.words)}, ${usd(offer.tariff)}, is the price the study starts from, where Demand counts who connects`,
    affordable !== null ? `the grant is read at the affordable tariff, ${usd(affordable)}, what households can pay` : null,
    lcoe !== null ? `the power plant alone costs USD ${fmt(lcoe, 3)} for each kWh it serves` : null,
  ].filter(Boolean);
  return {
    text: `${parts.join("; ")}.`,
    why: [OFFER_WHY, affordable !== null ? AFFORDABLE_WHY : null, lcoe !== null ? PLANT_WHY : null].filter(Boolean).join(" "),
  };
}

export function sizedAtWhy(study: Study): string | null {
  const d = pageTariff(study, "supply");
  if (!d || d.kind !== "verdict") return null;
  const kind = str(study.blocks.affordability as Rec | undefined, "verdict_supply", "kind") ?? "";
  return WHY[kind] ? `${cap((d as Drawn).words)}: ${WHY[kind]}.` : null;
}

const cap = (w: string) => `${w[0].toUpperCase()}${w.slice(1)}`;
const OFFER_WHY = "The offer tariff is the price the study starts from, at which Demand counts who connects and Network lays out the grid.";
const AFFORDABLE_WHY =
  "The affordable tariff is the price households can pay at the study's affordability rule; the headline grant per connection is read there, so it is not what the system is sized at.";
const PLANT_WHY =
  "The generation cost is the power system's cost over the project, discounted, for each kWh it serves: the solar, the battery, the generator and its fuel, without the network or the business's other costs.";

export function SupplyPrices({ study, b }: { study: Study; b: unknown }) {
  const p = pricesLine(study, b);
  return p ? (
    <p className="note" data-testid="supply-prices" title={p.why}>
      {p.text}
    </p>
  ) : null;
}
