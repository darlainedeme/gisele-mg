import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => {
  class ApiError extends Error {
    status: number;
    detail: unknown;
    constructor(status: number, detail: unknown) {
      super(`answered ${status}`);
      this.status = status;
      this.detail = detail;
    }
  }
  return { api: {}, apiUrl: (p: string) => p, ApiError };
});
import { ApiError } from "./api";
import { benchmarkParts, benchmarkValue, csv, irrWords, routeWords, termsQuery } from "./bankability";
import { ofRun } from "./fixtures/example";
import { bankAnswer } from "./pages/Bankability";

const body = ofRun<Record<string, any>>("/bankability");
const col = body.columns.affordable;

describe("the IRR as the route rules it", () => {
  it("gives one rate where there is one, with a warning where another may exist", () => {
    expect(irrWords({ status: "unique", real: 0.081, nominal_usd: 0.106 })).toEqual({ figure: "8.1% real, 10.6% nominal in USD", note: null, status: "unique" });
    const one = irrWords(col.a_returns.irr);
    expect(one.status).toBe("one_found");
    expect(one.figure).toBe("-3.3% real, -1% nominal in USD");
    expect(one.note).toBe("one IRR found (flows change sign more than once, so another may exist)");
  });

  it("never picks one rate where there are several: the warning leads, every rate listed", () => {
    const w = irrWords({ status: "not_unique", label: "IRR not unique (4 sign changes): 2 rates found between -95% and 300%", sign_changes: 4, roots_real: [-0.4, 0.12] });
    expect(w.status).toBe("not_unique");
    expect(w.figure).toMatch(/^IRR not unique \(4 sign changes\)/);
    expect(w.note).toMatch(/^rates found: .* and .* real$/);
    expect(irrWords({ status: "none", label: "no IRR: no rate brings the value to zero" }).figure).toBe("no IRR: no rate brings the value to zero");
  });
});

describe("what the page reads and writes", () => {
  it("asks only the terms set, as typed, so a default read stays the kept one and the route judges the bounds", () => {
    expect(termsQuery({})).toEqual({});
    expect(termsQuery({ dscr: 1.5, tenor_years: 12, rate_real: 0.08, currency: "local", gearing_cap: 0.6 })).toEqual({ dscr: 1.5, tenor_years: 12, rate_real: 0.08, currency: "local", gearing_cap: 0.6 });
    // out of the route's bounds: asked, so its 422 says why in its own words; not a number: not asked
    expect(termsQuery({ dscr: 0.5, rate_real: Number.NaN })).toEqual({ dscr: 0.5 });
  });

  it("gives a refusal in the route's own words", () => {
    expect(routeWords(new ApiError(422, [{ loc: ["query", "dscr"], msg: "Input should be greater than or equal to 1" }]))).toBe("Input should be greater than or equal to 1");
    expect(routeWords(new ApiError(422, "gearing_cap must be between 0 and 1"))).toBe("gearing_cap must be between 0 and 1");
  });

  it("words a benchmark's figure, a share as a percentage and a range low to high", () => {
    expect(benchmarkValue(body.benchmarks.owner_hurdle)).toBe("10% to 15%");
    expect(benchmarkValue(body.benchmarks.uef_grant)).toBe("433 USD per connection");
    // in the table, the figure keeps its line and the unit sits under it
    expect(benchmarkParts(body.benchmarks.uef_grant)).toEqual({ fig: "433", unit: "USD per connection" });
    expect(benchmarkParts(body.benchmarks.owner_hurdle)).toEqual({ fig: "10% to 15%", unit: "" });
    // AfDB's 1.3x, named in the words, prints its figure, not a dash
    const afdb = { label: "The minimum in AfDB's appraisal of Nigeria's programme (a forecast; no public mini-grid loan discloses its covenant)", unit: "ratio", value: 1.3, minimum: 1.3, average: 2.01 };
    expect(benchmarkValue(afdb)).toBe("1.3x");
    expect(benchmarkValue({ ...afdb, value: undefined })).toBe("–");
    expect(benchmarkValue(body.benchmarks.dscr_sizing)).toBe("2x");
    expect(benchmarkValue(body.benchmarks.dscr_contracted)).toBe("1.2x to 1.35x");
  });

  it("writes CSV with quoted cells where they need it", () => {
    expect(csv(["a", "b"], [["x, y", 1], ['say "no"', null]])).toBe('a,b\n"x, y",1\n"say ""no""",');
  });

  it("leads with the case before support and the route's grant-alone sentence where it applies", () => {
    const a = bankAnswer(col);
    expect(a).toMatch(/^Before any support, the project IRR is -3\.3% real, -1% nominal in USD, and the NPV at the WACC is USD -[\d,]+\./);
    // no rate, and several rates: the route's words, never "IRR: no IRR"
    expect(bankAnswer({ a_returns: { irr: { status: "none", label: "no IRR: no rate brings the value to zero" }, npv_wacc_usd: -772092 } })).toBe(
      "Before any support, no rate brings the project's value to zero (no IRR), and the NPV at the WACC is USD -772,092.",
    );
    expect(bankAnswer({ a_returns: { irr: { status: "not_unique", label: "IRR not unique (2 sign changes): 2 rates found between -95% and 300%" }, npv_wacc_usd: 10 } })).toBe(
      "Before any support, the project's IRR is not unique (2 sign changes), and the NPV at the WACC is USD 10.",
    );
  });
});

describe("the page from the example's answer", () => {
  it("draws A to E with every benchmark's source on hover", async () => {
    const { BankabilityCards } = await import("./pages/Bankability");
    const html = renderToStaticMarkup(<BankabilityCards data={body} col={col} go={() => undefined} />);
    for (const s of ["a", "b", "c", "d", "e"]) expect(html).toContain(`data-testid="bank-${s}"`);
    expect(html).toContain("one IRR found (flows change sign more than once, so another may exist)");
    expect(html).toContain("The planner&#x27;s grant, the public-economics figure");
    const benches = html.match(/<li class="bank-bench"[^>]*>/g) ?? [];
    expect(benches.length).toBeGreaterThan(10);
    for (const b of benches) expect(b).toContain('title="Source: ');
  });
});
