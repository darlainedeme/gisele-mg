import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { CashChart, DeRisking, GapWaterfall, OfferComparison, PaymentFlows } from "./businessContent";
import { BusinessBandChart } from "./businessCharts";
import { annualTotal } from "./businessData";

vi.mock("../api", () => ({ apiUrl: (p: string) => p }));

const render = renderToStaticMarkup;
const withCsv = (html: string) => html + [...html.matchAll(/href="data:text\/csv[^,]*,([^"]*)"/g)].map((m) => decodeURIComponent(m[1])).join("\n");
const annual = {
  year: [0, 1, 2], project_real_usd: [-1000, 200, -50],
  sales_real_usd: [0, 300, 400], public_support_real_usd: [0, 20, 30], grants_real_usd: [100, 0, 0],
  debt_service_real_usd: [0, 40, 50], equity_real_usd: [-600, 80, 90],
};

describe("Business model's saved accounts", () => {
  it("keeps construction cash and negative years in both cash series and their download", () => {
    const html = withCsv(render(<CashChart annual={annual} />));
    expect(html).toContain("-1000");
    expect(html).toContain("-50");
    expect(html).toContain("-800");
    expect(html).toContain("-850");
    expect(html.match(/Download data/g)).toHaveLength(1);
    expect(render(<CashChart annual={{ ...annual, project_real_usd: [-1000, null, 5] }} />)).not.toContain("<svg");
    expect(render(<CashChart annual={{ ...annual, project_real_usd: [-1000] }} />)).toContain("Coming later");
  });

  it("separates overlapping receipts and payments, excluding owners' construction funding", () => {
    expect(annualTotal(annual, "sales_real_usd")).toBe(700);
    expect(annualTotal(annual, "equity_real_usd", true)).toBe(170);
    const html = render(<PaymentFlows annual={annual} />);
    for (const amount of [700, 150, 90, 170]) expect(html).toContain(`USD ${amount}`);
    expect(html).toContain("do not add the four amounts together");
    const further = render(<PaymentFlows annual={{ ...annual, equity_real_usd: [-600, -20, -30] }} />);
    expect(further).toContain('Owners <span aria-label="pays">→</span> Project');
    expect(further).toContain("USD 50");
  });

  it("distinguishes an actual zero from absent, partial or invalid columns", () => {
    expect(annualTotal({ year: [0, 1], paid: [0, 0] }, "paid")).toBe(0);
    for (const paid of [[], [0], [0, null], [0, NaN]]) expect(annualTotal({ year: [0, 1], paid }, "paid")).toBeNull();
    expect(annualTotal(annual, "missing")).toBeNull();
    expect(annualTotal({ year: [0, null], paid: [0, 10] }, "paid", true)).toBeNull();
    expect(render(<PaymentFlows annual={{ year: [0, 1] }} />)).toContain("Not available in this run");
  });
});

describe("the two saved offers", () => {
  it("shows both prices and matched uptake, with no mode control", () => {
    const html = render(<OfferComparison offered={.2} aff={{ status: "fixed_point", fixed_point: { tariff_usd_kwh: .4, connection_share_p50: .3 }, at_offer: { tariff_usd_kwh: .2, connection_share_p50: .8 } }} />);
    for (const text of ["Cost-reflective offer", "Fixed offer", "USD 0.4 / kWh", "USD 0.2 / kWh", "30%", "80%"]) expect(html).toContain(text);
    expect(html).not.toContain("<button");
  });
  it("does not call a least-subsidy price cost-covering, or turn missing uptake into zero", () => {
    const html = render(<OfferComparison offered={0} aff={{ status: "least_subsidy", fixed_point: { tariff_usd_kwh: .4 }, least_subsidy: { tariff_usd_kwh: .7 } }} />);
    expect(html).toContain("No cost-covering offer found");
    expect(html).toContain("USD 0 / kWh");
    expect(html).toContain("share connecting is not available");
    expect(html).not.toContain("USD 0.7 / kWh");
  });
});

describe("the saved support sequence", () => {
  const first = { toggle: "rbf", capital_gap_before_usd: 1000, capital_gap_after_usd: 700 };
  const next = { toggle: "vgf", capital_gap_before_usd: 700, capital_gap_after_usd: 400 };
  it("draws recorded differences and the final capital gap, separately from operating support", () => {
    const html = withCsv(render(<GapWaterfall toggles={{ waterfall: [first, next] }} />));
    expect(html).toContain("-300");
    expect(html).toContain("400");
    expect(html).toContain("USD per connection");
    expect(html).toContain("Operating support is a recurring payment");
  });
  it("leaves unreachable, incomplete and discontinuous sequences as placeholders", () => {
    for (const row of [{ ...next, capital_gap_after_usd: null }, { ...next, capital_gap_before_usd: 600 }, { ...next, capital_gap_after_usd: Infinity }]) {
      const html = render(<GapWaterfall toggles={{ waterfall: [first, row] }} />);
      expect(html).toContain("Coming later");
      expect(html).not.toContain("<svg");
    }
  });
  it("explains each instrument as visible text", () => {
    const html = render(<DeRisking toggles={{ order: ["rbf", "vgf", "concessional", "guarantee", "hedge", "arrival_rule"] }} />);
    expect(html.match(/<li>/g)).toHaveLength(6);
    expect(html).not.toMatch(/<details|<select|WACC|Paper [AB]/);
    expect(html).toContain("not yet sourced");
  });
});

it("exports the uptake band, saved search points and price markers, on a full share scale", () => {
  const html = withCsv(render(<BusinessBandChart x={[.1, .5]} p10={[.5, .1]} p50={[.7, .2]} p90={[.9, .3]} xLabel="Price" yLabel="Share" yMax={1} yFormat={(n) => `${n * 100}%`} marks={[{ x: .13, label: "Fixed offer", color: "--oi-orange" }]} points={[{ x: .4, y: .25, label: "Saved trial" }]} />));
  expect(html).toContain("100%");
  expect(html).toContain("0%");
  expect(html).toContain("0.13");
  expect(html).toContain("0.25");
  expect(html).toContain("Download data");
  expect(html).toContain("data-tip");
});
