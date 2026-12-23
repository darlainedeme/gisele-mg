// The Business cases tab with the preview off shows the cases the run stored, how each activity is
// in the run, and each activity's bill adding up.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

// the page module reads the API's host at import, which a server render has no window for
vi.mock("./api", () => ({ api: {}, apiUrl: (p: string) => p, BASE: "" }));

const { Bills, inRunWords, paybackWords } = await import("./pages/ProductiveV2");

describe("the stored business cases", () => {
  it("say how each activity is in the run", () => {
    expect(inRunWords({ found: 2, candidate: 0 })).toBe("2 found");
    expect(inRunWords({ found: 0, candidate: 1 })).toBe("sized in");
    expect(inRunWords({ found: 1, candidate: 1 })).toBe("1 found, sized in");
    expect(inRunWords(undefined)).toBe("not in the run");
  });

  it("bill each activity and add the bills up", () => {
    const bills = {
      year: 5,
      kwh: 3000,
      usd_year: 900,
      rows: [
        { name: "Hammer mill", kind: "candidate", units: 1, kwh: 2000, usd_month: 50, usd_year: 600 },
        { name: "Retail shop", kind: "found", units: 3, kwh: 1000, usd_month: 25, usd_year: 300 },
      ],
    };
    const html = renderToStaticMarkup(<Bills bills={bills} rate={0.95} tariff={0.3} />);
    expect(html).toContain("Each activity&#x27;s bill, year 5");
    expect(html).toContain("Hammer mill");
    expect(html).toContain("<b>3000</b>");
    expect(html).toContain("block 9 collects 95% of the gross bill, its payment rate, once");
    expect(renderToStaticMarkup(<Bills bills={{ rows: [] }} rate={null} tariff={0.3} />)).toBe("");
  });

  it("show the collected amount beside the gross bill and an unallocated row", () => {
    const bills = {
      year: 1,
      kwh: 108,
      usd_year: 21.6,
      collected_usd_year: 19.44,
      basis_note: "A flat energy rate, as block 9 bills a productive kWh.",
      rows: [
        { name: "a", kind: "found", units: 1, kwh: 60, usd_month: 1, usd_year: 12, collected_usd_year: 10.8 },
        { name: "b", kind: "found", units: 1, kwh: 30, usd_month: 0.5, usd_year: 6, collected_usd_year: 5.4 },
        { name: "Not allocated to an activity", kind: "unallocated", units: null, kwh: 18, usd_month: 0.3, usd_year: 3.6, collected_usd_year: 3.24 },
      ],
    };
    const html = renderToStaticMarkup(<Bills bills={bills} rate={0.9} tariff={0.2} />);
    expect(html).toContain("Collected a year");
    expect(html).toContain("Not allocated to an activity");
    expect(html).toContain("no activity row carries");
    expect(html).toContain("A flat energy rate");
    // a payload from before carries no collected figure, and says so rather than a zero
    const old = renderToStaticMarkup(<Bills bills={{ ...bills, collected_usd_year: undefined }} rate={null} tariff={0.2} />);
    expect(old).toContain("n/a");
  });

  it("name what a case misses instead of saying it never pays back", () => {
    expect(paybackWords({ payback_months: null, capability: { status: "not computable", missing: ["revenue_usd"] } })).toBe(
      "not computable (revenue missing)",
    );
    expect(paybackWords({ payback_months: null })).toBe("never");
    expect(paybackWords({ payback_months: 10, finance: { status: "pre-finance case" } })).toBe(
      "withheld: the case is its pre-finance use",
    );
    expect(paybackWords({ payback_months: 12 })).toBe("12 months");
  });
});
