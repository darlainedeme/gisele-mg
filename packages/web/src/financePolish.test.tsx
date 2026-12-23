// The fixture is the record block 9 stores for the methods record's USD 1.00/kWh row
// (row4-project-finance.md), to the cent: year 1's P90 cash flow carries the interest on at most
// USD 9,128, so that is the debt, and the larger cash flows after it clear the loan in year 3 of
// the 10-year tenor.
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

type Rec = Record<string, unknown>;

const usd = (x: number | null, unit: string, digits: number) => localTile(x, unit, digits, null);
const mzn = (x: number | null, unit: string, digits: number) => localTile(x, unit, digits, { code: "MZN", fx0: 63.82 });

const stored: Rec = {
  structure: "project",
  status: "computed",
  rule: "single-site project finance",
  debt_usd: 9128.19,
  capacity_usd: 9128.19,
  capped: false,
  debt_share_cap: 0.6,
  dscr_target: 1.3,
  tenor_years: 10,
  debt_rate_nominal: 0.10538,
  sized_on: "the 10th percentile of 200 draws (P90) of the cash flow available for debt service, taxed as the unlevered project",
  quantile: "numpy.percentile, linear interpolation (type 7), q 0.10, equal weights, year by year",
  interest: "paid in cash each year; no capitalised interest, no negative principal",
  maturity_residual_usd: 0.0,
  cfads_p90_usd: [
    0.0, 1250.51, 6091.02, 8696.25, 8900.61, 9109.77, 9323.85, 9542.96, 9767.22, 9996.75, -40227.3, 10472.12, 10718.21,
    10970.09, 9428.25, 9555.44, 9688.37, 9827.09, 9971.66, 8575.24, 8776.76,
  ],
  service_usd: [0.0, 961.93, 4685.4, 5974.27, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
  dsra_months: 6.0,
  dsra_usd: [-480.96, 0.0, 0.0, 480.96, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
};

const render = (rec: Rec, lt = usd) => renderToStaticMarkup(<FinanceTab rec={rec} lt={lt} />);
const testid = (html: string, id: string) => new RegExp(`data-testid="${id}"[^>]*>([^<]*)<`).exec(html)?.[1] ?? null;
const rows = (html: string) => [...html.matchAll(/<tr data-testid="finance-cover-row"[^>]*>([\s\S]*?)<\/tr>/g)].map((m) => m[1]);
const withService = (i: number, x: number): Rec => {
  const service = [...(stored.service_usd as number[])];
  service[i] = x;
  return { ...stored, service_usd: service };
};

describe("the Finance tab's polish", () => {
  it("says in which year of the tenor the loan is repaid, read from the stored service", () => {
    expect(testid(render(stored), "finance-repaid")).toBe("repaid in year 3 of 10");
    // the last year with service is the year it is repaid, the tenor's own last year included
    expect(testid(render(withService(10, 100)), "finance-repaid")).toBe("repaid in year 10 of 10");
  });

  it("shows the nominal debt rate as a percentage to two decimals", () => {
    const html = render(stored);
    expect(html).toContain(">10.54%<");
    expect(html).not.toContain(">11%<");
  });

  it("says when the reserve is released, and nothing when the record holds no release", () => {
    expect(testid(render(stored), "finance-reserve-release")).toBe("released in year 3");
    const kept = render({ ...stored, dsra_usd: [-480.96, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] });
    expect(kept).not.toContain('data-testid="finance-reserve-release"');
  });

  it("puts the debt beside what the P90 cash flow would carry and the debt share's cap", () => {
    expect(testid(render(stored), "finance-capacity")).toBe("inside the 60% debt share");
    const capped = { ...stored, capped: true, capacity_usd: 12000 };
    expect(testid(render(capped), "finance-capacity")).toBe("the P90 cash flow would carry USD 12,000; the 60% debt share caps it");
    // money follows the local-currency view, like the tiles
    expect(testid(render(capped, mzn), "finance-capacity")).toBe("the P90 cash flow would carry MZN 765,840; the 60% debt share caps it");
  });

  it("tables the cover year by year against the minimum cover, one row per year of the tenor", () => {
    const html = render(stored);
    expect(html).toContain('data-testid="finance-cover"');
    expect(html).toContain("USD, nominal");
    // 1.3x named in the words on hover, never as a lender's covenant
    expect(html).toContain(">Against 1.3x<");
    expect(html).toContain('title="1.3x, the minimum in AfDB&#x27;s appraisal of Nigeria&#x27;s programme (a forecast; no public mini-grid loan discloses its covenant)"');
    expect(html).not.toContain("1.3 covenant");
    const r = rows(html);
    expect(r).toHaveLength(10);
    // year 1: 1,250.51 over 961.93 is the covenant's 1.3
    expect(r[0]).toContain(">1<");
    expect(r[0]).toContain(">1251<");
    expect(r[0]).toContain(">962<");
    expect(r[0]).toContain(">1.3<");
    expect(r[0]).toContain("meets");
    // year 3 pays what is left, so its cover is above the covenant
    expect(r[2]).toContain(">5974<");
    expect(r[2]).toContain(">1.46<");
    expect(r[2]).toContain("meets");
    // years 4 to 10 pay no service: no cover, no verdict
    for (const row of r.slice(3)) {
      expect(row).toContain("no service");
      expect(row).not.toContain("meets");
      expect(row).not.toContain('data-testid="finance-cover-below"');
    }
    // year 10's negative P90 cash flow is shown as it is stored
    expect(r[9]).toContain(">-40,227<");
    expect(html).not.toContain('data-testid="finance-cover-below"');
  });

  it("marks a year below the covenant, but not one a cent's rounding puts a hair under it", () => {
    const below = rows(render(withService(2, 5000)));
    expect(below[1]).toContain(">1.22<");
    expect(below[1]).toContain('data-testid="finance-cover-below"');
    expect(below[0]).not.toContain('data-testid="finance-cover-below"');
    // 1,250.51 over 961.94 is 1.29999: within 0.0001 of the covenant, it meets it
    const hair = rows(render(withService(1, 961.94)));
    expect(hair[0]).toContain("meets");
    expect(hair[0]).not.toContain('data-testid="finance-cover-below"');
  });

  it("says what is owing at the end of the tenor", () => {
    expect(testid(render(stored), "finance-residual")).toBe("none");
    expect(testid(render({ ...stored, maturity_residual_usd: 12345 }), "finance-residual")).toBe("USD 12,345");
  });
});
