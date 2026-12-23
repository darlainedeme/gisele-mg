// The portfolio SPV panel on the Portfolio page: the pooled loan beside each site alone, summed,
// the signed difference, the cash screen and the placeholders.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SpvPanel } from "./components/PortfolioSpv";

const computed = {
  structure: "portfolio",
  status: "computed",
  sites: 2,
  site_ids: ["s_a", "s_b"],
  draws: 50,
  paths: "a joint path is draw i at every site, on one study seed",
  order: "no ordering is presumed",
  placeholders: ["the SPV's shared overhead: not set (D), so none is taken off", "the reserve, 6 months"],
  terms: { tenor_years: 10, debt_rate_nominal: 0.1016, dscr_target: 1.3, dsra_months: 6 },
  pooled: { debt_usd: 18420.5, capped: false, short_paths: 3, dsra_usd: 962.0, dscr_p90_min: 1.3 },
  single_sites: {
    debt_usd: 18256.38,
    short_paths: 5,
    by_site: [
      { site: "s_a", debt_usd: 9128.19, capped: false },
      { site: "s_b", debt_usd: 9128.19, capped: true },
    ],
  },
  difference_usd: 164.12,
};

describe("the portfolio SPV panel", () => {
  it("shows the pooled loan beside the sites alone, signed, with the screen and the placeholders", () => {
    const html = renderToStaticMarkup(<SpvPanel spv={computed} />);
    expect(html).toContain("Debt, the sites pooled");
    expect(html).toContain("18");
    expect(html).toContain("Debt, each site alone, summed");
    expect(html).toContain("Pooled minus summed");
    expect(html).toContain("either can be larger");
    expect(html).toContain("2 sites, one loan");
    expect(html).not.toContain('data-testid="spv-capped"');
    expect(html).toContain("each site alone: 5 of 50");
    expect(html).toContain("never a default");
    expect(html).toContain("10.16%");
    expect(html).toContain("draw i at every site");
    expect(html).toContain("shared overhead: not set (D)");
    expect((html.match(/<tr>/g) ?? []).length).toBe(3); // the header and the two sites
  });

  it("says capped only when the pooled loan is", () => {
    const html = renderToStaticMarkup(<SpvPanel spv={{ ...computed, pooled: { ...computed.pooled, capped: true } }} />);
    expect(html).toContain("capped at the debt share");
  });

  it("gives the reason when the pool is not assessed", () => {
    const html = renderToStaticMarkup(
      <SpvPanel spv={{ structure: "portfolio", status: "not_assessed", reason: "a portfolio SPV needs two sites or more with stored paths" }} />,
    );
    expect(html).toContain('data-testid="spv-not-assessed"');
    expect(html).toContain("needs two sites or more");
    expect(html).not.toContain("Debt, the sites pooled");
  });
});
