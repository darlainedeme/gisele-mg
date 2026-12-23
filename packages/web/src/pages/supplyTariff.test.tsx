// Supply, Sizes: the three prices in one plain line: the offer the study starts from, the affordable
// tariff the headline grant is read at, and what the power plant alone costs for each kWh it serves,
// the detailed sizing's own once its sizes are shown.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Study } from "../study";

vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("../api", () => ({ api: {} }));
import { pricesLine, sizedAtWhy, SupplyPrices } from "./supplyTariff";

const study = (swapped: boolean, kind = "fixed_point", verdict = 0.655, offer = 0.104) => {
  const affordability = { verdict_supply: { kind, tariff_usd_kwh: verdict }, at_affordable: { tariff_usd_kwh: 0.1255 } };
  const blocks = {
    block3: { offer: { tariff_usd_per_kwh: offer } },
    affordability,
    // the detailed sizing's own generation cost, the NPC over the energy served, discounted
    block6_mgpy: { lcoe_usd_kwh: { value: 0.153, status: "computed" } },
  };
  return { runId: "r_x", lens: "planner", swapped, blocks, lensView: () => ({ blocks, unswapped: blocks, swapped }) } as unknown as Study;
};
// the page's sizing: block 6's quick sizing costs its own sizes at USD 0.17
const b = { lcoe_usd_kwh: { value: 0.17, status: "computed" } };

describe("Supply's three prices in one line", () => {
  it("names the offer, the affordable tariff the grant is read at and the detailed sizing's own cost, in that order", () => {
    expect(pricesLine(study(true), b)!.text).toBe(
      "The offer tariff, USD 0.104/kWh, is the price the study starts from, where Demand counts who connects; the grant is read at the affordable tariff, USD 0.126/kWh, what households can pay; the power plant alone costs USD 0.153 for each kWh it serves.",
    );
    const html = renderToStaticMarkup(<SupplyPrices study={study(true)} b={b} />);
    expect(html).toContain('data-testid="supply-prices"');
    expect(html).toContain("The offer tariff is the price the study starts from");
    expect(html).toContain("the headline grant per connection is read there, so it is not what the system is sized at");
    expect(html).toContain("The generation cost is the power system&#x27;s cost over the project, discounted, for each kWh it serves");
    expect(pricesLine(study(true), b)!.text).not.toContain("0.655");
  });

  it("costs the first estimate's own sizes until the detailed sizing is in", () => {
    expect(pricesLine(study(false), b)!.text).toMatch(/the power plant alone costs USD 0\.17 for each kWh it serves\.$/);
  });

  it("says why the system is sized at the business model's tariff, in the hover", () => {
    expect(sizedAtWhy(study(true))).toBe("The cost-covering tariff: the price that pays for the system at the uptake it brings.");
    expect(sizedAtWhy(study(true, "least_subsidy"))).toBe("The least-subsidy tariff: the price that needs the smallest subsidy, as no price covers the cost.");
    expect(sizedAtWhy(study(false))).toBeNull();
  });

  it("leaves out what the run does not hold", () => {
    const bare = { ...study(false), blocks: { block3: { offer: { tariff_usd_per_kwh: 0.104 } } }, lensView: () => ({ blocks: {}, unswapped: {}, swapped: false }) } as unknown as Study;
    expect(pricesLine(bare, {})!.text).toBe("The offer tariff, USD 0.104/kWh, is the price the study starts from, where Demand counts who connects.");
    expect(pricesLine({ blocks: {}, lensView: () => ({ blocks: {}, unswapped: {} }) } as unknown as Study, b)).toBeNull();
  });
});
