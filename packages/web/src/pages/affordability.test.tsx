// The affordability lines on the business page: the headline's bound at 5% of the median
// household's consumption, with the P20 and P80 households' tariffs and the 90% take-up rule beside
// it, each with the smallest subsidy at or below it.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { AffordabilityLines } from "./affordability";

const affordable = {
  basis: "consumption",
  tariff_usd_kwh: 0.1561,
  consumption_usd_month: 94.99,
  consumption_lcu_month: 6062,
  currency: "MZN",
};
const lines = [
  { name: "consumption_p20", tariff_usd_kwh: 0.0939 },
  { name: "consumption_p80", tariff_usd_kwh: 0.2441 },
  { name: "take_up_90", tariff_usd_kwh: 1.2625 },
];
const headline = { tariff_usd_kwh: 0.1561, subsidy_pv_per_connection_usd: 3498.2, connection_share_p50: 0.5062 };

describe("the affordability lines", () => {
  it("lists the headline's bound and the three sensitivity lines with their smallest subsidies", () => {
    const out = renderToStaticMarkup(
      <AffordabilityLines
        affordable={affordable}
        lines={lines}
        headline={headline}
        searched={[
          { name: "consumption_p20", status: "computed", bound_usd_kwh: 0.0939, tariff_usd_kwh: 0.0939, at_bound: true, subsidy_pv_per_connection_usd: 3665.1, connection_share_p50: 0.5062 },
          { name: "consumption_p80", status: "computed", bound_usd_kwh: 0.2441, tariff_usd_kwh: 0.19766, at_bound: false, subsidy_pv_per_connection_usd: 3359.1, connection_share_p50: 0.5062 },
          { name: "take_up_90", status: "no tariff at or below it counts", bound_usd_kwh: 1.2625 },
        ]}
      />,
    );
    expect(out).toContain('data-testid="affordability-lines"');
    expect(out).toContain("the median household&#x27;s 5%, the headline&#x27;s bound");
    expect(out).toContain("<td class=\"n\">0.156</td><td class=\"n\">USD 3498</td><td class=\"n\">50.6%</td>");
    expect(out).toContain("the 20th percentile household&#x27;s 5%");
    expect(out).toContain("USD 3359, at USD 0.198");
    expect(out).toContain("no tariff at or below it counts");
    expect(out).toContain("USD 94.99 a month (MZN 6062)");
  });

  it("says the lines come with the range search until it lands, and stays out on old runs", () => {
    const out = renderToStaticMarkup(
      <AffordabilityLines affordable={affordable} lines={lines} headline={headline} searched={[]} />,
    );
    expect(out).toContain("with the range search");
    expect(renderToStaticMarkup(<AffordabilityLines affordable={null} lines={[]} headline={null} searched={[]} />)).toBe("");
  });
});

describe("the Relative Wealth Index's credit", () => {
  it("is the page's one line, App's, not the block's, when the bound reads the households' consumption", () => {
    const out = renderToStaticMarkup(<AffordabilityLines affordable={affordable} lines={lines} headline={headline} searched={[]} />);
    expect(out).toContain('data-testid="affordability-lines"');
    expect(out).not.toContain("rwi-licence");
  });

  it("carries none on the take-up rule, which reads no index", () => {
    const takeUp = { basis: "take_up", tariff_usd_kwh: 1.17 };
    const out = renderToStaticMarkup(<AffordabilityLines affordable={takeUp} lines={lines} headline={headline} searched={[]} />);
    expect(out).toContain('data-testid="affordability-lines"');
    expect(out).not.toContain("rwi-licence");
    expect(out).not.toContain("BY-NC");
  });
});
