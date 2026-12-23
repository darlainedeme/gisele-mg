import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("../api", () => ({ apiUrl: (p: string) => p, api: {} }));

import { SensitivityChart } from "./businessContent";

const investorRows = [
  { parameter: "capex", range: "block 8's P10 to P90 (0.86 to 1.19)", swing_npv_usd: 232854.79 },
  { parameter: "opex", range: "-20% to +20%", swing_npv_usd: 70091.64 },
  { parameter: "wacc", range: "-3 to +3 points", swing_npv_usd: 68689.88 },
  { parameter: "connections", range: "households -20% to +20%", swing_npv_usd: 22885.79 },
  { parameter: "cost_of_debt", range: "-2 to +2 points", swing_npv_usd: 0 },
  { parameter: "inflation_differential", range: "none to +3 points", swing_npv_usd: 0 },
  { parameter: "tax_rate", range: "-10 to +10 points", swing_npv_usd: 0 },
];

describe("What moves the project's value", () => {
  it("names the rows not tested in this run in words, never as USD 0 bars", () => {
    const html = renderToStaticMarkup(<SensitivityChart rows={investorRows} lens="investor" />);
    const note = html.match(/data-testid="sensitivity-not-tested">([^<]*)</)?.[1] ?? "";
    expect(note).toMatch(/^Not tested in this run: .+, .+ and .+\. Their saved change is zero, so no bar is drawn for them\.$/);
    expect(note.toLowerCase()).toContain("tax");
    // the bars are the four that moved, with full names, and the tested ranges written out beneath
    const ranges = html.match(/data-testid="sensitivity-ranges">(.*?)<\/dl>/)?.[1] ?? "";
    expect(ranges.match(/<dt>/g)).toHaveLength(4);
    expect(ranges).toContain("Construction cost");
    expect(ranges).not.toMatch(/tax/i);
    expect(html).not.toContain("…");
  });

  it("says in its heading what the bars measure, the unit and the view", () => {
    const html = renderToStaticMarkup(<SensitivityChart rows={investorRows} lens="investor" />);
    expect(html).toContain("What moves the project&#x27;s value");
    expect(html).toContain("How much the project&#x27;s net present value changes, in USD, on the investor view, as each assumption moves across its tested range; the largest change first");
  });

  it("keeps the planner's financing rows as not applicable, not as untested", () => {
    const planner = renderToStaticMarkup(<SensitivityChart rows={investorRows.map((r) => (r.parameter === "wacc" ? { ...r, swing_npv_usd: 0 } : r))} lens="planner" />);
    expect(planner).toContain("Not applicable: the planner uses the public discount rate");
    expect(planner).not.toContain("sensitivity-not-tested");
  });

  it("shows the untested note alone where no row moved, and the placeholder only where nothing is saved", () => {
    const none = renderToStaticMarkup(<SensitivityChart rows={investorRows.map((r) => ({ ...r, swing_npv_usd: 0 }))} lens="investor" />);
    expect(none).toContain("Not tested in this run");
    expect(none).not.toContain("sensitivity-ranges");
    expect(renderToStaticMarkup(<SensitivityChart rows={[]} lens="investor" />)).toContain("The saved sensitivity results will show");
  });
});
