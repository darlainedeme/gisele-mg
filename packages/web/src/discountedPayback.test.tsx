// A stored venture's discounted payback beside the simple payback, with its rate named as the
// run's, not the business owner's.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiUrl: (p: string) => p, BASE: "" }));

const { DiscountNote, discountedWords } = await import("./pages/ProductiveV2");

describe("the discounted payback", () => {
  it("reads a year, a shortfall within the life or what is missing", () => {
    expect(discountedWords({ status: "pays back", year: 2 })).toBe("year 2");
    expect(discountedWords({ status: "pays back", year: 2, later_deficit: true })).toBe("year 2, falls back later");
    expect(discountedWords({ status: "not computable", missing: ["rate", "lifetime_years"] })).toBe(
      "not computable (rate, lifetime years missing)",
    );
    expect(discountedWords({ status: "does not pay back within catalogue life", horizon_years: 2, remaining_usd: 30.6 })).toContain(
      "not within its 2-year life",
    );
    expect(discountedWords(null)).toBe("n/a");
  });

  it("names the run's lens rate and says it is not the owner's cost of capital", () => {
    const html = renderToStaticMarkup(<DiscountNote rate={0.08} lens="planner" />);
    expect(html).toContain("8% real, the run&#x27;s planner rate");
    expect(html).toContain("not the business owner&#x27;s own");
    expect(renderToStaticMarkup(<DiscountNote rate={null} lens="investor" />)).toContain("not computable");
  });
});
