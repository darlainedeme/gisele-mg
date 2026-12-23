import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { RateScenarios } from "./RateScenarios";

describe("discount-rate scenarios", () => {
  it("adds no markup when off or absent in an old run", () => {
    expect(renderToStaticMarkup(<RateScenarios results={[{ lens: "planner" }]} />)).toBe("");
    expect(renderToStaticMarkup(<RateScenarios results={[{ lens: "planner", result: { status: "off" } }]} />)).toBe("");
  });

  it("shows five rates, tags, signed subsidies and unavailable solves beside both lenses", () => {
    const rows = [0.06, 0.10, 0.1206, 0.13, 0.156].map((r, i) => ({
      rate_real: r, label: i === 4 ? "Stress case" : "Rate case", tag: i === 3 ? "proxy" : "default",
      source: "synthetic", subsidy: { pv_per_connection_usd: i === 4 ? null : -12.34 },
      cost_reflective: { status: i === 4 ? "not_converged" : "solved", residual_usd_kwh: 0.002 },
    }));
    const result = { status: "computed", rows };
    const html = renderToStaticMarkup(<RateScenarios results={[{ lens: "planner", result }, { lens: "investor", result }]} />);
    for (const rate of ["6%", "10%", "12.06%", "13%", "15.6%"]) expect(html).toContain(rate);
    expect(html).toContain('class="n">Planner</th>');
    expect(html).toContain('class="n">Investor</th>');
    expect(html).toContain("USD per connection, at 2025 prices");
    expect(html).toContain("-12.34");
    expect(html).toContain("unavailable");
    expect(html).toContain("not converged");
    expect(html).toContain("Stress case");
    expect(html).toContain('class="tag proxy"');
  });
});
