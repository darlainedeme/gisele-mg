// The Relative Wealth Index's one credit: word for word from one constant, "Relative Wealth Index"
// linking the data and "CC BY-NC 4.0" the legal code; once on each page that reads the index, App's
// line after the content on the study pages from Demand onward when the wealth score reads it; the
// "BY-NC" mark, the credit as its title, where a figure stands alone (the verdict's grid); never
// the old words.

import { describe, expect, it, vi } from "vitest";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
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

import baseline from "../../../tests/fixtures/shs_eligibility_off.json";
import { RwiLicence, RwiMark } from "./components/RwiLicence";
import { BusinessGrid, lensRow } from "./pages/BusinessGrid";
import type { Study } from "./study";
import type { Sizing } from "./sizing";
import type { Lens } from "./types";
import { CC_BY_NC_URL, RWI_CREDIT, RWI_CREDIT_WHERE, RWI_DATA_URL } from "./content/licences";
import { RWI_CREDIT_PLACED_BY_PAGE, studyPageCredits, wealthReadsIndex } from "./rwiCredit";
import type { Blocks } from "./types";
import { PAGE_DEFS } from "./pagedefs";
import type { RanksResponse } from "./ranks";
import { RanksContext } from "./ranksContext";
import { WealthCredit } from "./pages/contextPeople";
import { SubsidyCurve } from "./pages/Business";
import { AffordabilityLines } from "./pages/affordability";

const text = (html: string) => html.replace(/<[^>]+>/g, "").replace(/&#x27;/g, "'");
const licence = (html: string) => /<p class="note" data-testid="rwi-licence" data-reader-keep="true">(.*?)<\/p>/.exec(html)?.[1] ?? null;

// a two-tariff curve, the least the subsidy block draws
const ls = {
  tariff_usd_kwh: 0.6,
  subsidy_pv_per_connection_usd: 90,
  bound_usd_kwh: 0.6,
  curve: [
    { tariff_usd_kwh: 0.5, subsidy_pv_per_connection_usd: 100, gap_usd_kwh: 0.1 },
    { tariff_usd_kwh: 0.6, subsidy_pv_per_connection_usd: 90, gap_usd_kwh: 0.09 },
  ],
};

describe("the credit", () => {
  it("is the licence note's words, verbatim", () => {
    expect(RWI_CREDIT).toBe(
      "Relative Wealth Index: Data for Good at Meta; Chi, Fang, Chatterjee and Blumenstock (2022), PNAS 119(3), e2113658119. CC BY-NC 4.0. Modified by GISEle-L (aggregated and used as a demand input). Non-commercial use only.",
    );
    expect(RWI_DATA_URL).toBe("https://data.humdata.org/dataset/relative-wealth-index");
    expect(CC_BY_NC_URL).toBe("https://creativecommons.org/licenses/by-nc/4.0/legalcode");
  });

  it("says the constant's words, the name linking the data and the licence its legal code", () => {
    const one = renderToStaticMarkup(<RwiLicence />);
    expect(text(licence(one)!)).toBe(RWI_CREDIT);
    expect(one).toContain(`<a href="${RWI_DATA_URL}" target="_blank" rel="noreferrer">Relative Wealth Index</a>`);
    expect(one).toContain(`<a href="${CC_BY_NC_URL}" target="_blank" rel="noreferrer">CC BY-NC 4.0</a>`);
    expect(one.match(/<a /g)).toHaveLength(2);
  });

  // Every site whose households read the index, never tied to the affordable tariff; the server's
  // files say the same (rwi_credit.WHERE)
  it("has a form for a block of many sites: who reads it, then the credit", () => {
    expect(RWI_CREDIT_WHERE).toBe(`For each site whose households read the index: ${RWI_CREDIT}`);
    const many = renderToStaticMarkup(<RwiLicence where />);
    expect(text(licence(many)!)).toBe(RWI_CREDIT_WHERE);
    expect(many.match(/<a /g)).toHaveLength(2);
    expect(RWI_CREDIT_WHERE).not.toMatch(/affordable tariff/);
  });

  it("never says the old words", () => {
    for (const html of [renderToStaticMarkup(<RwiLicence />), renderToStaticMarkup(<RwiLicence where />), renderToStaticMarkup(<RwiMark />)]) {
      expect(html).not.toContain("CIESIN");
      expect(html).not.toContain("fine for research");
    }
  });
});

describe("the study pages' credit, once a page", () => {
  const rwi = { block3: { wealth: { source: "rwi", rule: "" } } } as unknown as Blocks;
  const site = { block3: { wealth: { source: "site", rule: "the rank within the site" } } } as unknown as Blocks;
  const consumption = { ...site, block9: { tariffs: { affordable: { basis: "consumption" } } } } as unknown as Blocks;

  it("shows on every page from Demand onward when the wealth score reads the index", () => {
    const from = PAGE_DEFS.filter((p) => p.n !== null && p.n >= 4).map((p) => p.id);
    expect(from).toEqual(expect.arrayContaining(["demand", "productive", "resource", "supply", "network", "costs", "business", "risks", "fieldplan", "report"]));
    for (const id of from) expect(studyPageCredits(id, "any", rwi), id).toBe(true);
    for (const id of ["home", "summary", "site", "context", "community", "portfolio", "settings"] as const) expect(studyPageCredits(id, "any", rwi), id).toBe(false);
  });

  it("leaves Demand's Baseline to its own line, beside the Wealth score", () => {
    expect(RWI_CREDIT_PLACED_BY_PAGE.has("demand/baseline")).toBe(true);
    expect(studyPageCredits("demand", "baseline", rwi)).toBe(false);
    expect(studyPageCredits("demand", "who-connects", rwi)).toBe(true);
  });

  // On a fallback site the consumption levels are the national survey's, read at the roof-area
  // ranks, so no page reads the index, Business model's included
  it("has none where the score fell back to the roof-area rank, Business model's included", () => {
    expect(studyPageCredits("network", "any", site)).toBe(false);
    expect(studyPageCredits("business", "the-verdict", site)).toBe(false);
    expect(studyPageCredits("business", "the-verdict", consumption)).toBe(false);
    expect(studyPageCredits("business", "tariff-and-uptake", consumption)).toBe(false);
    expect(studyPageCredits("demand", "price", null)).toBe(false);
    expect(wealthReadsIndex(consumption)).toBe(false);
    expect(wealthReadsIndex(rwi)).toBe(true);
  });
});

describe("the business page's blocks", () => {
  it("no longer repeat the credit in a block: the page's one line is App's", () => {
    expect(renderToStaticMarkup(<SubsidyCurve ls={ls} offered={0.4} />)).not.toContain("rwi-licence");
    const consumption = { basis: "consumption", tariff_usd_kwh: 0.1561, consumption_usd_month: 94.99 };
    const lines = [{ name: "consumption_p20", tariff_usd_kwh: 0.0939 }];
    expect(renderToStaticMarkup(<AffordabilityLines affordable={consumption} lines={lines} headline={ls} searched={[]} />)).not.toContain("rwi-licence");
  });
});

describe("the verdict's grid, a default tab with no line to spare", () => {
  const grid = (rwi: boolean) => {
    const lenses: Lens[] = ["planner", "investor"];
    const study = {
      lenses,
      lensView: (lens: Lens) => ({
        // a figure at the affordable tariff, which the mark sits beside
        unswapped: { affordability: { at_affordable: { tariff_usd_kwh: 0.16, connections_year5: 196, subsidy_pv_per_connection_usd: 1008 } } },
        blocks: { block9: (baseline as unknown as Record<string, unknown>)[lens] },
        swapped: false,
      }),
    } as unknown as Study;
    return renderToStaticMarkup(<BusinessGrid rows={lenses.map((l) => lensRow(study, l))} sizing={{ state: "absent" } as Sizing} rwi={rwi} />);
  };

  it("marks the affordable column's figures BY-NC, linked, the credit as its title", () => {
    const mark = renderToStaticMarkup(<RwiMark />);
    expect(mark).toContain(`href="${CC_BY_NC_URL}"`);
    expect(mark).toContain(`title="${RWI_CREDIT}"`);
    expect(mark).toContain(">BY-NC</a>");
    expect(grid(true).match(/data-testid="rwi-mark"/g)).toHaveLength(2); // one a lens
    expect(grid(true)).toMatch(/data-col="affordable"><div class="tile"[^]*?data-testid="rwi-mark"/);
  });

  it("carries no mark when the affordable tariff reads no index", () => {
    expect(grid(false)).not.toContain("rwi-mark");
  });
});

describe("Context > Wealth's credit", () => {
  const credit = (ranks: RanksResponse | null) =>
    renderToStaticMarkup(
      <RanksContext.Provider value={{ ranks, scope: "context/wealth" }}>
        <WealthCredit />
      </RanksContext.Provider>,
    );
  const rwiRank = { label: "Relative wealth index", unit: null, value: 0.1, higher: "wealthier", levels: [] };

  it("is the page's line where the rank rows show no index", () => {
    expect(text(licence(credit(null))!)).toBe(RWI_CREDIT);
    expect(text(licence(credit({ status: "no_settlement" }))!)).toBe(RWI_CREDIT);
    expect(text(licence(credit({ status: "computed", indicators: {} }))!)).toBe(RWI_CREDIT);
  });

  it("stays out where the rank rows show the index, whose line is then the page's", () => {
    expect(credit({ status: "computed", indicators: { rwi: rwiRank } })).toBe("");
  });
});

describe("the pages and the server", () => {
  // one constant on each side: the API's rwi_credit.py holds the same words
  it("say the same credit, word for word", () => {
    const py = readFileSync(resolve(__dirname, "../../api/src/gisele/api/rwi_credit.py"), "utf8");
    const block = /^CREDIT = \(\n([\s\S]*?)\n\)/m.exec(py)?.[1] ?? "";
    const server = [...block.matchAll(/"([^"]*)"/g)].map((m) => m[1]).join("");
    expect(server).toBe(RWI_CREDIT);
    expect(py).toContain(`DATA_URL = "${RWI_DATA_URL}"`);
    expect(py).toContain(`LICENCE_URL = "${CC_BY_NC_URL}"`);
    expect(py).toContain('WHERE = f"For each site whose households read the index: {FILE_LINE}"');
  });
});
