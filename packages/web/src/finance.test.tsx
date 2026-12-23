// The computed fixture is the methods record's USD 1.00/kWh row (row4-project-finance.md): debt
// 9,128.19, service 962, 4,685 and 5,974 in years 1 to 3, a six-month reserve of 481.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: { table: vi.fn() }, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("./map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./pages/maps", () => ({
  usePageMap: () => undefined,
  Legend: () => null,
  SITE_POINTS: {},
  kindPoints: () => [],
  designLayers: () => [],
  designLegend: () => [],
}));

import { FinanceTab } from "./pages/Business";
import { localTile } from "./viewLines";
import { tabsOf } from "./pagedefs";

type Rec = Record<string, unknown>;

const usd = (x: number | null, unit: string, digits: number) => localTile(x, unit, digits, null);
const mzn = (x: number | null, unit: string, digits: number) => localTile(x, unit, digits, { code: "MZN", fx0: 63.82 });

const tenor = 10;
const computed: Rec = {
  structure: "project",
  status: "computed",
  rule: "the debt is the most that the P90 cash flow over the covenant repays with interest paid in cash every year, sculpted to that cover, capped at the debt share, with a reserve",
  debt_usd: 9128.19,
  capacity_usd: 9128.19,
  capped: false,
  debt_share_cap: 0.6,
  dscr_target: 1.3,
  tenor_years: tenor,
  debt_rate_nominal: 0.1052,
  sized_on: "the 10th percentile of 200 draws (P90) of the cash flow available for debt service, taxed as the unlevered project",
  quantile: "numpy.percentile, linear interpolation (type 7), q 0.10, equal weights, year by year",
  interest: "paid in cash each year; no capitalised interest, no negative principal",
  maturity_residual_usd: 0,
  cfads_p90_usd: [0, 1251, 6090, 7766, 8100, 8500, 9000, 9400, 9800, 10000, -40227, 5000],
  service_usd: [0, 962, 4685, 5974, 0, 0, 0, 0, 0, 0, 0, 0],
  dsra_months: 6,
  dsra_usd: [-481, 0, 0, 481, 0, 0, 0, 0, 0, 0, 0, 0],
};

const render = (rec: Rec | undefined, lt = usd) => renderToStaticMarkup(<FinanceTab rec={rec} lt={lt} />);

describe("the Finance tab", () => {
  it("shows the interest capitalised through the ramp-up only when the record has it", () => {
    expect(render(computed)).not.toContain('data-testid="capitalised"');
    const ramp: Rec = {
      ...computed,
      debt_usd: 32554.04,
      capacity_usd: 32554.04,
      interest: "capitalised through the first 2 years (block9.capitalised_interest_years, a D placeholder): interest the permitted service does not cover is added to the balance; paid in cash every year from year 3, never negative principal after",
      interest_mode: "capitalised",
      capitalised_years: 2,
      capitalised_interest_usd: [0, 2468.62, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    };
    const html = render(ramp);
    expect(html).toContain("Interest capitalised");
    expect(html).toContain(">2469<");
    expect(html).toContain("through year 2, a placeholder, then paid in cash");
    expect(html).toContain("capitalised through the first 2 years");
  });

  it("says the run is corporate and names the edit when there is no record", () => {
    const html = render(undefined);
    expect(html).toContain('data-testid="finance-corporate"');
    expect(html).toContain("Change the financing structure and debt share in Settings, Assumptions");
    expect(html).not.toContain("block9.finance_structure");
    expect(html).not.toContain('class="tiles"');
    expect(html).not.toContain("<svg");
  });

  it("shows the record's note alone when there is no debt or nothing computed", () => {
    for (const status of ["no_debt", "not_computed"]) {
      const html = render({ structure: "project", status, note: `the note for ${status}` });
      expect(html).toContain(`the note for ${status}`);
      expect(html).not.toContain('class="tiles"');
      expect(html).not.toContain("<svg");
    }
  });

  it("shows the debt, the reserve, the service against the P90 cash flow and the rule", () => {
    const html = render(computed);
    expect(html).toContain(">9128<");
    expect(html).toContain('data-testid="reserve-months">6 months');
    expect(html).toContain("481");
    // Both saved series share a scale and retain their exact values in the CSV.
    expect(html).toContain("Cash available and scheduled repayments on the same scale");
    expect(html).toContain("Download data (CSV)");
    expect(html).toContain("Loan repayments");
    expect(html).toContain(`${tenor} years of the tenor`);
    // Year 10's negative cash flow is kept in the chart and named.
    expect(html).toContain("negative in year 10 (USD -40,227)");
    expect(html).toContain('data-testid="finance-rule">the debt is the most that the P90 cash flow');
    expect(html).toContain("90% of the saved simulations");
    expect(html).not.toContain("numpy.percentile");
    expect(html).toContain('data-testid="finance-diagram"');
    expect(html).toContain("never the capital gap or the subsidy");
  });

  it("says capped at the debt share only when the record says so", () => {
    expect(render(computed)).not.toContain('data-testid="capped"');
    expect(render({ ...computed, capped: true })).toContain('data-testid="capped">capped at the debt share');
  });

  it("converts the money tiles with the local-currency view", () => {
    const html = render(computed, mzn);
    expect(html).toContain("MZN");
    expect(html).toContain(">582,561<");
    expect(html).toContain("USD 9128 at 63.82 MZN per USD, year 0");
  });

  it("is a live tab on the Business page, no longer box-only: Bankability's last part", () => {
    // the Finance sub-page became Bankability (docs/bankability-spec.md); its record is the
    // tab's last part, Financing as run, and the old address opens it (route.ts)
    const fin = tabsOf("business").find((t) => t.slug === "bankability");
    expect(fin).toBeTruthy();
    expect(fin?.boxOnly).toBeFalsy();
    expect(tabsOf("business").find((t) => t.slug === "finance")).toBeUndefined();
  });
});
