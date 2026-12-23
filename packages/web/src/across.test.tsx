// The pooled curve stays labelled pooled and is never offered as a programme's ranking across
// countries.
//
// A carries every input, B the consumption inputs but neither the census by district nor the
// facility lists; B's household size is the real country table's row for Uganda. No country's
// figures.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { POOLED, POOLED_NAME, PIPELINE_CHECK, PIPELINE_CHECK_WHY, TAKE_UP_BAR, TAKE_UP_KEY, clearingText, curveOf, flipsText, levelOf, sizeBasisText, takeUpText, usdSigned } from "./across";
import { TAG_TEXT, fmt, fmtCount } from "./components/Num";
import { RWI_CREDIT_WHERE } from "./content/licences";
import { tabsOf } from "./pagedefs";
import { AcrossView, paidOf, totalsText } from "./pages/PortfolioAcross";
import type { AcrossView as View } from "./types";

const view: View = {
  "version": 2,
  "lens": "planner",
  "key": "subsidy_at_affordable_usd@planner",
  "key_label": "subsidy per connection at the site's affordable tariff, present value",
  "pair": [
    "planner",
    "investor"
  ],
  "countries": [
    {
      "iso3": "MOZ",
      "name": "Mozambique",
      "batch_id": "b_test_moz",
      "sites": 3,
      "done": 2,
      "failed": 1,
      "deliberate_failures": 1,
      "threshold": {
        "key": "block13.clear_threshold_usd_per_connection",
        "value": null,
        "unit": "USD per connection",
        "tag": "default",
        "basis": "the country table's rbf_usd_per_connection, the results-based financing a connection earns; not on record for Mozambique (BRILHO and +SOL give grants per company, the per-connection rate unverified); MOZ: no per-connection rate on record: BRILHO and +SOL give grants and RBF per company, rate unverified (country register v0)",
        "label": "no threshold on record"
      },
      "lenses": {
        "planner": {
          "lens": "planner",
          "sites": 2,
          "p10": 120.0,
          "p50": 200.0,
          "p90": 280.0,
          "clear": null,
          "not": null,
          "judged": null,
          "share": null,
          "connections": 15,
          "paid_usd": 2500.0,
          "surplus_usd": 0.0,
          "surplus_sites": 0,
          "need_signed_usd": 2500.0,
          "observations": 2,
          "repeats": 0,
          "unidentified": 2,
          "take_up": 0,
          "take_up_sites": [],
          "basis_unrecorded": 0
        },
        "investor": {
          "lens": "investor",
          "sites": 2,
          "p10": 177.0,
          "p50": 285.0,
          "p90": 393.0,
          "clear": null,
          "not": null,
          "judged": null,
          "share": null,
          "connections": 15,
          "paid_usd": 3600.0,
          "surplus_usd": 0.0,
          "surplus_sites": 0,
          "need_signed_usd": 3600.0,
          "observations": 2,
          "repeats": 0,
          "unidentified": 2,
          "take_up": 0,
          "take_up_sites": [],
          "basis_unrecorded": 0
        }
      },
      "flips": {
        "pair": [
          "planner",
          "investor"
        ],
        "sites": 2,
        "rank_correlation": 1.0,
        "rank_correlation_method": "Spearman, ties at their mean rank",
        "clear": null,
        "lost": null,
        "gained": null,
        "lost_sites": [],
        "gained_sites": []
      },
      "coverage": {
        "inputs": [
          {
            "key": "census",
            "label": "census households by district",
            "has": true
          },
          {
            "key": "wealth",
            "label": "the registered relative wealth index",
            "has": true
          },
          {
            "key": "tiles",
            "label": "the published wealth tiles",
            "has": true
          },
          {
            "key": "consumption",
            "label": "the consumption distribution",
            "has": true
          },
          {
            "key": "prices",
            "label": "the price tables",
            "has": true
          },
          {
            "key": "size",
            "label": "a household size for the consumption read",
            "has": true
          },
          {
            "key": "health",
            "label": "the official health facility list",
            "has": true
          },
          {
            "key": "schools",
            "label": "the official school list",
            "has": true
          }
        ],
        "lacks": [],
        "line": "Mozambique: every Mozambique-only input on record"
      },
      "size_basis": {
        "basis": "census",
        "value": null,
        "note": "census households by district (INE 2017): each site reads its own district's persons per household, else its province's, as block 2 resolves it",
        "tag": "measured",
        "secondary": false
      },
      "curve": [
        {
          "iso3": "MOZ",
          "batch_id": "b_test_moz",
          "n": 1,
          "name": "synthetic A1",
          "run_id": "r_test_01",
          "site_id": null,
          "repeat_of": null,
          "subsidy": 100.0,
          "connections": 10,
          "stored": 10.0,
          "need": 1000.0,
          "from": 0,
          "to": 10,
          "cum_need": 1000.0,
          "paid": 1000.0,
          "surplus": 0.0,
          "cum_paid": 1000.0,
          "basis": "consumption"
        },
        {
          "iso3": "MOZ",
          "batch_id": "b_test_moz",
          "n": 2,
          "name": "synthetic A2",
          "run_id": "r_test_02",
          "site_id": null,
          "repeat_of": null,
          "subsidy": 300.0,
          "connections": 5,
          "stored": 5.0,
          "need": 1500.0,
          "from": 10,
          "to": 15,
          "cum_need": 2500.0,
          "paid": 1500.0,
          "surplus": 0.0,
          "cum_paid": 2500.0,
          "basis": "consumption"
        }
      ]
    },
    {
      "iso3": "UGA",
      "name": "Uganda",
      "batch_id": "b_test_uga",
      "sites": 2,
      "done": 2,
      "failed": 0,
      "deliberate_failures": 0,
      "threshold": {
        "key": "block13.clear_threshold_usd_per_connection",
        "value": 175.0,
        "unit": "USD per connection",
        "tag": "default",
        "basis": "the country table's rbf_usd_per_connection, the results-based financing a connection earns; not on record for Mozambique (BRILHO and +SOL give grants per company, the per-connection rate unverified); UGA: MEMD and EASP connection grant USD 150 to 200 per connection, the middle (country register v0)",
        "label": "USD 175 per connection"
      },
      "lenses": {
        "planner": {
          "lens": "planner",
          "sites": 2,
          "p10": -25.0,
          "p50": 75.0,
          "p90": 175.0,
          "clear": 1,
          "not": 1,
          "judged": 2,
          "share": 0.5,
          "connections": 28,
          "paid_usd": 4000.0,
          "surplus_usd": 420.0,
          "surplus_sites": 1,
          "need_signed_usd": 3580.0,
          "observations": 2,
          "repeats": 0,
          "unidentified": 2,
          "take_up": 1,
          "take_up_sites": [
            "synthetic B1"
          ],
          "basis_unrecorded": 0
        },
        "investor": {
          "lens": "investor",
          "sites": 2,
          "p10": 172.0,
          "p50": 180.0,
          "p90": 188.0,
          "clear": 1,
          "not": 1,
          "judged": 2,
          "share": 0.5,
          "connections": 28,
          "paid_usd": 4996.0,
          "surplus_usd": 0.0,
          "surplus_sites": 0,
          "need_signed_usd": 4996.0,
          "observations": 2,
          "repeats": 0,
          "unidentified": 2,
          "take_up": 0,
          "take_up_sites": [],
          "basis_unrecorded": 0
        }
      },
      "flips": {
        "pair": [
          "planner",
          "investor"
        ],
        "sites": 2,
        "rank_correlation": -1.0,
        "rank_correlation_method": "Spearman, ties at their mean rank",
        "clear": {
          "planner": 1,
          "investor": 1
        },
        "lost": 1,
        "gained": 1,
        "lost_sites": [
          {
            "n": 2,
            "name": "synthetic B2",
            "run_id": "r_test_02"
          }
        ],
        "gained_sites": [
          {
            "n": 1,
            "name": "synthetic B1",
            "run_id": "r_test_01"
          }
        ]
      },
      "coverage": {
        "inputs": [
          {
            "key": "census",
            "label": "census households by district",
            "has": false
          },
          {
            "key": "wealth",
            "label": "the registered relative wealth index",
            "has": false
          },
          {
            "key": "tiles",
            "label": "the published wealth tiles",
            "has": false
          },
          {
            "key": "consumption",
            "label": "the consumption distribution",
            "has": true
          },
          {
            "key": "prices",
            "label": "the price tables",
            "has": true
          },
          {
            "key": "size",
            "label": "a household size for the consumption read",
            "has": true
          },
          {
            "key": "health",
            "label": "the official health facility list",
            "has": false
          },
          {
            "key": "schools",
            "label": "the official school list",
            "has": false
          }
        ],
        "lacks": [
          "census households by district",
          "the registered relative wealth index",
          "the published wealth tiles",
          "the official health facility list",
          "the official school list"
        ],
        "line": "Uganda lacks census households by district, the registered relative wealth index, the published wealth tiles, the official health facility list and the official school list; its sites use the country-neutral defaults with notes"
      },
      "size_basis": {
        "basis": "country_table",
        "value": 4.4,
        "note": "2024 census 4.4 (4.7 in 2014) from a secondary source (a news report of UBOS's preliminary results; register [51]) until the census tables replace it; urban and rural unverified",
        "tag": "default",
        "secondary": true
      },
      "curve": [
        {
          "iso3": "UGA",
          "batch_id": "b_test_uga",
          "n": 2,
          "name": "synthetic B2",
          "run_id": "r_test_02",
          "site_id": null,
          "repeat_of": null,
          "subsidy": -50.0,
          "connections": 8,
          "stored": 8.4,
          "need": -420.0,
          "from": 0,
          "to": 8,
          "cum_need": -420.0,
          "paid": 0.0,
          "surplus": 420.0,
          "cum_paid": 0.0,
          "basis": "consumption"
        },
        {
          "iso3": "UGA",
          "batch_id": "b_test_uga",
          "n": 1,
          "name": "synthetic B1",
          "run_id": "r_test_01",
          "site_id": null,
          "repeat_of": null,
          "subsidy": 200.0,
          "connections": 20,
          "stored": 20.0,
          "need": 4000.0,
          "from": 8,
          "to": 28,
          "cum_need": 3580.0,
          "paid": 4000.0,
          "surplus": 0.0,
          "cum_paid": 4000.0,
          "basis": "take_up"
        }
      ]
    }
  ],
  "pooled": {
    "label": "pooled: the countries' sites in one order, each ranked within its own country",
    "curve": [
      {
        "iso3": "UGA",
        "batch_id": "b_test_uga",
        "n": 2,
        "name": "synthetic B2",
        "run_id": "r_test_02",
        "site_id": null,
        "repeat_of": null,
        "subsidy": -50.0,
        "connections": 8,
        "stored": 8.4,
        "need": -420.0,
        "from": 0,
        "to": 8,
        "cum_need": -420.0,
        "paid": 0.0,
        "surplus": 420.0,
        "cum_paid": 0.0,
        "basis": "consumption"
      },
      {
        "iso3": "MOZ",
        "batch_id": "b_test_moz",
        "n": 1,
        "name": "synthetic A1",
        "run_id": "r_test_01",
        "site_id": null,
        "repeat_of": null,
        "subsidy": 100.0,
        "connections": 10,
        "stored": 10.0,
        "need": 1000.0,
        "from": 8,
        "to": 18,
        "cum_need": 580.0,
        "paid": 1000.0,
        "surplus": 0.0,
        "cum_paid": 1000.0,
        "basis": "consumption"
      },
      {
        "iso3": "UGA",
        "batch_id": "b_test_uga",
        "n": 1,
        "name": "synthetic B1",
        "run_id": "r_test_01",
        "site_id": null,
        "repeat_of": null,
        "subsidy": 200.0,
        "connections": 20,
        "stored": 20.0,
        "need": 4000.0,
        "from": 18,
        "to": 38,
        "cum_need": 4580.0,
        "paid": 4000.0,
        "surplus": 0.0,
        "cum_paid": 5000.0,
        "basis": "take_up"
      },
      {
        "iso3": "MOZ",
        "batch_id": "b_test_moz",
        "n": 2,
        "name": "synthetic A2",
        "run_id": "r_test_02",
        "site_id": null,
        "repeat_of": null,
        "subsidy": 300.0,
        "connections": 5,
        "stored": 5.0,
        "need": 1500.0,
        "from": 38,
        "to": 43,
        "cum_need": 6080.0,
        "paid": 1500.0,
        "surplus": 0.0,
        "cum_paid": 6500.0,
        "basis": "consumption"
      }
    ],
    "connections": 43,
    "paid_usd": 6500.0,
    "surplus_usd": 420.0,
    "surplus_sites": 1,
    "need_signed_usd": 6080.0,
    "observations": 4,
    "repeats": 0,
    "unidentified": 4,
    "take_up": 1,
    "take_up_sites": [
      "synthetic B1"
    ],
    "basis_unrecorded": 0
  },
  "need_rule": {
    "rule": "paid: each site is paid its need, its subsidy per connection times its connections, where that need is positive, and nothing where it is negative; the totals sum what is paid",
    "beside": "surplus_usd sums the negative needs, reported and never used to fund another site; surplus_sites counts those sites; need_signed_usd is the signed sum, for the record",
    "tag": "default",
    "basis": "a programme rule: a site whose need is negative is paid zero and reported as a surplus, never used to fund other sites"
  },
  "asymmetry": "Mozambique has census households by district and the official facility lists; Uganda has neither, as their coverage lines say",
  "references": [
    {
      "key": "block13.dares_low",
      "value": 350.0,
      "unit": "USD per connection",
      "tag": "reference",
      "basis": "Nigeria's DARES, the low end of its AC per-connection grant, USD 350 to 600 (the DARES programme manual, Table 1.7, p. 43); a reference from another country"
    },
    {
      "key": "block13.dares_high",
      "value": 600.0,
      "unit": "USD per connection",
      "tag": "reference",
      "basis": "Nigeria's DARES, the high end of its AC per-connection grant, USD 350 to 600 (the DARES programme manual, Table 1.7, p. 43); a reference from another country"
    }
  ],
  "scenarios_note": "the flips are between the two lenses every batch carries; the rate scenarios (a flat 10% real rate and country rates) are not carried"
};

// the same view's /api/across/schedule.csv, as across.py's schedule_csv writes it (with the
// warnings, and the household-size lines, empty for these rows)
const schedule = "# 19-site samples per country on partial inputs, not national estimates or a programme ranking across countries\n# Licence: Where a site's affordable tariff reads its households' consumption, that consumption comes from Meta's relative wealth index (Chi et al. 2022; data https://data.humdata.org/dataset/relative-wealth-index), CC BY-NC 4.0 (https://creativecommons.org/licenses/by-nc/4.0/legalcode.en): fine for research, not for commercial use\n# lens: planner; key: subsidy per connection at the site's affordable tariff, present value\n# pooled: the countries' sites in one order, each ranked within its own country\n# 4 site observations: 4 carry no site identity, so a repeat among them can't be ruled out. The totals count scenario observations, not unique settlements or customers\n# each site is paid its need, its grant per connection times its connections, where positive, and nothing where negative; a negative need is the site's surplus, reported and never used to fund another site. Paid USD 6,500.00; 1 site sits at a negative need, surplus USD 420.00; the signed sum, for the record, USD 6,080.00\n# MOZ b_test_moz: Mozambique: every Mozambique-only input on record\n# MOZ b_test_moz: household size: the census households of each site's district (M)\n# UGA b_test_uga: Uganda lacks census households by district, the registered relative wealth index, the published wealth tiles, the official health facility list and the official school list; its sites use the country-neutral defaults with notes\n# UGA b_test_uga: household size: 4.4 persons, the country table's national default (D), from a secondary source; its note: 2024 census 4.4 (4.7 in 2014) from a secondary source (a news report of UBOS's preliminary results; register [51]) until the census tables replace it; urban and rural unverified\n# Mozambique has census households by district and the official facility lists; Uganda has neither, as their coverage lines say\n# affordable_basis: consumption, the 5% rule on the site's median household's consumption; take_up, the 90% take-up rule, where the site's households had no consumption read (no wealth index cell within reach); empty where the batch's table predates the column. Take-up rows stay in the figures\n# code_sha: the commit of the code that ran the site's run; step_versions: for each step its figures come from, the version of the step that computed it and, in brackets where it differs, the format version its output prints; empty where the batch's table predates the columns\nrank,iso3,country,batch_id,n,name,run_id,site_id,repeat_of_rank,connections,grant_usd_per_connection,need_signed_usd_per_connection,paid_usd,surplus_usd,cumulative_connections,cumulative_paid_usd,affordable_basis,code_sha,step_versions\r\n1,UGA,Uganda,b_test_uga,2,synthetic B2,r_test_02,,,8,0.0,-50.0,0.0,420.0,8,0.0,consumption,,\r\n2,MOZ,Mozambique,b_test_moz,1,synthetic A1,r_test_01,,,10,100.0,100.0,1000.0,0.0,18,1000.0,consumption,,\r\n3,UGA,Uganda,b_test_uga,1,synthetic B1,r_test_01,,,20,200.0,200.0,4000.0,0.0,38,5000.0,take_up,,\r\n4,MOZ,Mozambique,b_test_moz,2,synthetic A2,r_test_02,,,5,300.0,300.0,1500.0,0.0,43,6500.0,consumption,,\r\n";

const MOZ = view.countries[0];
const UGA = view.countries[1];
const html = (pick: string, v: View = view) =>
  renderToStaticMarkup(<AcrossView view={v} pick={pick} scheduleUrl="/api/across/schedule.csv?lens=planner" />);
// a table row's cell by its data-k
const cell = (markup: string, iso3: string, k: string) => {
  const row = new RegExp(`<tr data-testid="across-country" data-iso3="${iso3}"[^>]*>(.*?)</tr>`).exec(markup)![1];
  // a cell's words, without the span that holds a longer phrase to two lines
  return new RegExp(`data-k="${k}"[^>]*>(.*?)</td>`).exec(row)![1].replace(/<[^>]+>/g, "");
};
const unescape = (s: string) => s.replace(/&#x27;/g, "'").replace(/&amp;/g, "&").replace(/&quot;/g, '"');

describe("the countries side by side", () => {
  it("shows each country's figures as its own batch's, on the lens shown", () => {
    for (const lens of ["planner", "investor"] as const) {
      const markup = html(MOZ.batch_id!, { ...view, lens });
      for (const c of view.countries) {
        const f = c.lenses[lens];
        expect(cell(markup, c.iso3!, "p10")).toBe(fmt(f.p10!));
        expect(cell(markup, c.iso3!, "p50")).toBe(fmt(f.p50!));
        expect(cell(markup, c.iso3!, "p90")).toBe(fmt(f.p90!));
        expect(cell(markup, c.iso3!, "connections")).toBe(fmtCount(f.connections));
        // what is paid and the surplus beside it
        expect(cell(markup, c.iso3!, "paid")).toBe(usdSigned(f.paid_usd));
        expect(cell(markup, c.iso3!, "surplus")).toBe(usdSigned(f.surplus_usd));
        expect(cell(markup, c.iso3!, "surplus-sites")).toBe(String(f.surplus_sites));
        expect(unescape(cell(markup, c.iso3!, "clearing"))).toBe(clearingText(c, lens));
      }
    }
  });

  it("reads a country with no threshold as not judged, never as clearing none", () => {
    expect(clearingText(MOZ, "planner")).toBe("not judged: no threshold on record");
    expect(flipsText(MOZ)).toBe("not judged: no threshold on record");
    expect(clearingText(UGA, "planner")).toBe("1 of 2 (50%)");
    expect(flipsText(UGA)).toBe("1 clears on planner only, 1 on investor only");
    const markup = html(MOZ.batch_id!);
    expect(cell(markup, "MOZ", "rank")).toBe(fmt(1, 2));
    expect(cell(markup, "UGA", "rank")).toBe(fmt(-1, 2));
  });

  it("carries each country's coverage line verbatim, and the threshold's tag", () => {
    const markup = unescape(html(MOZ.batch_id!));
    for (const c of view.countries) expect(markup).toContain(`<li>${c.coverage.line}</li>`);
    expect(markup).toContain('<i class="tag default"');
  });
});

describe("the samples banner", () => {
  it("opens on the samples banner, above every figure", () => {
    for (const pick of [MOZ.batch_id!, POOLED]) {
      const markup = unescape(html(pick));
      expect(PIPELINE_CHECK).toBe("19-site samples per country on partial inputs: see each coverage line; not national estimates or a ranking.");
      expect(PIPELINE_CHECK_WHY).toContain("The countries are comparable as samples");
      expect(PIPELINE_CHECK_WHY).toContain("not a national estimate");
      expect(PIPELINE_CHECK_WHY).toContain("nothing here is a programme's ranking across countries");
      const banner = markup.indexOf('data-testid="across-banner"');
      expect(banner).toBeGreaterThanOrEqual(0);
      expect(markup.slice(banner, banner + 400)).toContain(PIPELINE_CHECK);
      for (const id of ["across-countries", "across-curve", "across-totals"]) {
        expect(markup.indexOf(`data-testid="${id}"`)).toBeGreaterThan(banner);
      }
    }
  });

  it("labels the pooled curve pooled, and offers its schedule only with it", () => {
    const pooled = unescape(html(POOLED));
    expect(pooled).toMatch(new RegExp(`data-testid="across-pooled"[^>]*>${view.pooled.label.replace(/[()]/g, "\\$&")}\\. Pipeline samples, not a programme's ranking across countries\\.`));
    expect(pooled).toContain(`<option value="pooled" selected="">${POOLED_NAME}</option>`);
    expect(pooled).toContain("Download the pooled schedule (CSV), pipeline samples</a>");
    expect(pooled).toContain('<a href="/api/across/schedule.csv?lens=planner" download="" data-testid="across-schedule">');
    const country = html(MOZ.batch_id!);
    expect(country).not.toContain('data-testid="across-pooled"');
    expect(country).not.toContain('data-testid="across-schedule"');
  });

  it("asks for no budget and no target: nothing reads off the pooled curve", () => {
    for (const pick of [MOZ.batch_id!, UGA.batch_id!, POOLED]) {
      const markup = html(pick);
      expect(markup).not.toContain("<input");
      expect(markup).not.toContain("programme-ask");
      expect(markup.toLowerCase()).not.toContain("budget");
    }
  });

  // The index's credit once on the page, under the curve that reads it, after its totals and the
  // pooled schedule's download
  it("carries the Relative Wealth Index's credit once, with its links, under the curve", () => {
    for (const pick of [MOZ.batch_id!, POOLED]) {
      const markup = html(pick);
      const lines = [...markup.matchAll(/<p class="note" data-testid="rwi-licence" data-reader-keep="true">(.*?)<\/p>/g)];
      expect(lines).toHaveLength(1);
      expect(unescape(lines[0][1].replace(/<[^>]+>/g, ""))).toBe(RWI_CREDIT_WHERE);
      const at = lines[0].index!;
      expect(at).toBeGreaterThan(markup.indexOf('data-testid="across-curve"'));
      expect(at).toBeGreaterThan(markup.indexOf('data-testid="across-totals"'));
      if (pick === POOLED) expect(at).toBeGreaterThan(markup.indexOf('data-testid="across-schedule"'));
    }
  });
});

describe("what the banner's rule needs", () => {
  it("names each country's household-size basis, one line a country under the coverage lines", () => {
    expect(sizeBasisText(MOZ)).toBe("Mozambique's household size: the census households of each site's district.");
    expect(sizeBasisText(UGA)).toBe("Uganda's household size: 4.4 persons, the country table's national default, from a secondary source until the census tables replace it.");
    const markup = unescape(html(MOZ.batch_id!));
    const list = /<ul class="note" data-testid="across-size">(.*?)<\/ul>/.exec(markup)![1];
    const lines = [...list.matchAll(/<li data-iso3="([A-Z]+)" title="([^"]*)">(.*?)<\/li>/g)];
    expect(lines.map((l) => l[1])).toEqual(["MOZ", "UGA"]);
    expect(lines[0][3]).toBe(`${sizeBasisText(MOZ)} <i class="tag measured" title="${TAG_TEXT.measured}">M</i>`);
    expect(lines[1][3]).toContain(`${sizeBasisText(UGA)} <i class="tag default"`);
    expect(lines[1][2]).toBe(UGA.size_basis!.note); // the country table's note, in the title
    expect(markup.indexOf('data-testid="across-size"')).toBeGreaterThan(markup.indexOf('data-testid="across-coverage"'));
    expect(markup.indexOf('data-testid="across-size"')).toBeLessThan(markup.indexOf('data-testid="across-pick"'));
    // a national default not from a secondary source, and no figure at all
    const ken = { ...UGA, name: "Kenya", size_basis: { ...UGA.size_basis!, value: 3.9, secondary: false } };
    expect(sizeBasisText(ken)).toBe("Kenya's household size: 3.9 persons, the country table's national default.");
    expect(sizeBasisText({ ...UGA, size_basis: { ...UGA.size_basis!, basis: null, value: null, secondary: false } })).toBe("Uganda's household size: none on record in the country table.");
    // an answer that predates the field shows no line
    expect(sizeBasisText({ ...UGA, size_basis: undefined })).toBeNull();
    const older = html(POOLED, { ...view, countries: view.countries.map((c) => ({ ...c, size_basis: undefined })) });
    expect(older).not.toContain('data-testid="across-size"');
  });

  it("names the inputs' asymmetry beside the coverage lines, and only where there is one", () => {
    expect(view.asymmetry).toBe("Mozambique has census households by district and the official facility lists; Uganda has neither, as their coverage lines say");
    const markup = unescape(html(MOZ.batch_id!));
    expect(markup).toContain(`<p class="note" data-testid="across-asymmetry">${view.asymmetry}.</p>`);
    const at = markup.indexOf('data-testid="across-asymmetry"');
    expect(at).toBeGreaterThan(markup.indexOf('data-testid="across-coverage"'));
    expect(at).toBeLessThan(markup.indexOf('data-testid="across-coverage-reads"'));
    for (const asymmetry of [null, undefined]) {
      expect(html(MOZ.batch_id!, { ...view, asymmetry })).not.toContain('data-testid="across-asymmetry"');
    }
  });

  it("outlines a take-up step on the curve, names it, and keeps it in the figures", () => {
    for (const pick of [UGA.batch_id!, POOLED]) {
      const markup = unescape(html(pick));
      const svg = /<svg[^>]*data-testid="across-curve"[^>]*>(.*?)<\/svg>/.exec(markup)![1];
      const bars = [...svg.matchAll(/<rect ([^>]*)><title>(.*?)<\/title>/g)];
      const steps = curveOf(view, pick);
      expect(bars).toHaveLength(steps.length); // nothing dropped
      bars.forEach((b, i) => {
        const takeUp = steps[i].basis === "take_up";
        expect(b[1].includes('data-basis="take_up"'), steps[i].name).toBe(takeUp);
        expect(b[1].includes("stroke-dasharray:3 2"), steps[i].name).toBe(takeUp);
        expect(b[2].endsWith(`, ${TAKE_UP_BAR}`), steps[i].name).toBe(takeUp);
      });
      expect(bars.filter((b) => b[2].includes("take-up basis"))).toHaveLength(1);
      expect(TAKE_UP_BAR).toContain("take-up basis: no wealth index cell within reach");
      expect(markup).toContain(`<p class="note" data-testid="across-take-up-key">${TAKE_UP_KEY}</p>`);
      expect(markup).toContain('<p class="note" data-testid="across-take-up">1 site on the take-up basis (synthetic B1), included in these figures.</p>');
    }
    // the country's row says it, and its figures are its batch's as stored
    const markup = unescape(html(MOZ.batch_id!));
    // on its own line across the table, under the country's row
    const note = /<tr class="follow method" data-take-up="UGA">(.*?)<\/tr>/.exec(markup)![1];
    expect(note).toContain('class="note" data-k="take-up" title="synthetic B1">1 site on the take-up basis (synthetic B1), included in these figures.</td>');
    expect(markup).toContain('<tr data-testid="across-country" data-iso3="UGA" class="lead">');
    expect(cell(markup, "UGA", "connections")).toBe(fmtCount(UGA.lenses.planner.connections));
    expect(UGA.lenses.planner.connections).toBe(28);
    expect(/data-iso3="MOZ">(.*?)<\/tr>/.exec(markup)![1]).not.toContain("take-up");
    // Mozambique's curve has no take-up step, so no outline key
    expect(markup).not.toContain('data-testid="across-take-up-key"');
    // on the investor's lens every site read consumption
    expect(unescape(html(POOLED, { ...view, lens: "investor" }))).not.toContain('data-k="take-up"');
  });

  it("words the take-up sites, many and unrecorded", () => {
    expect(takeUpText({ take_up: 0, take_up_sites: [], basis_unrecorded: 0 })).toBeNull();
    expect(takeUpText({})).toBeNull(); // an older answer
    expect(takeUpText({ take_up: 1, take_up_sites: ["Site 3"], basis_unrecorded: 0 })).toBe(
      "1 site on the take-up basis (Site 3), included in these figures.",
    );
    expect(takeUpText({ take_up: 5, take_up_sites: ["a", "b", "c", "d", "e"], basis_unrecorded: 0 })).toBe(
      "5 sites on the take-up basis (a, b, c and 2 more), included in these figures.",
    );
    expect(takeUpText({ take_up: 0, take_up_sites: [], basis_unrecorded: 19 })).toBe(
      "The affordable basis is not on record for 19 sites (a table built before it).",
    );
  });
});

describe("the curves", () => {
  it("pools to the sum of the countries' curves at every budget", () => {
    const levels = [...new Set(view.pooled.curve.map((s) => s.subsidy)), -1000, 0, 150, 250, 1e9];
    for (const level of levels) {
      const pooled = levelOf(curveOf(view, POOLED), level);
      const parts = view.countries.map((c) => levelOf(curveOf(view, c.batch_id!), level));
      expect(pooled.connections).toBe(parts.reduce((a, p) => a + p.connections, 0));
      expect(pooled.paid).toBeCloseTo(parts.reduce((a, p) => a + p.paid, 0), 6);
    }
    expect(levelOf(curveOf(view, POOLED), 200)).toEqual({ connections: 38, paid: 5000 });
  });

  it("shows the pooled totals, what is paid and the surplus beside it, tagged D", () => {
    const markup = html(POOLED);
    const totals = /data-testid="across-totals">(.*?)<\/p>/.exec(markup)![1];
    expect(totals).toContain("43 connections, USD 6,500 paid, USD 420 surplus at 1 site, never spent on another site");
    expect(totals).toContain('<i class="tag default"');
    const sum = view.countries.reduce((a, c) => a + c.lenses.planner.connections, 0);
    expect(view.pooled.connections).toBe(sum);
  });

  it("reads a view kept from an older version the same way", () => {
    expect(paidOf({ need_usd: 6080, need_positive_usd: 6500, negative_sites: 1 })).toEqual({ paid: 6500, surplus: 420, surplusSites: 1, signed: 6080 });
    expect(totalsText({ connections: 43, need_usd: 6080, need_positive_usd: 6500, negative_sites: 1 })).toBe(
      "43 connections, USD 6,500 paid, USD 420 surplus at 1 site, never spent on another site",
    );
    expect(totalsText({ connections: 26553, paid_usd: 34757038.36, surplus_usd: 0, surplus_sites: 0, need_signed_usd: 34757038.36 })).toBe(
      "26,553 connections, USD 34,757,038 paid, no site with a surplus",
    );
  });

  it("draws one bar a site, on the curve picked", () => {
    for (const pick of [MOZ.batch_id!, UGA.batch_id!, POOLED]) {
      const svg = /<svg[^>]*data-testid="across-curve"[^>]*>(.*?)<\/svg>/.exec(html(pick))![1];
      expect(svg.match(/<rect /g)).toHaveLength(curveOf(view, pick).length);
    }
    expect(curveOf(view, "b_not_here")).toEqual([]);
  });

  it("matches the exported schedule's cumulative cost to the curve's at each site", () => {
    const lines = schedule.split(/\r?\n/).filter((l) => l && !l.startsWith("#"));
    const head = lines[0].split(",");
    const rows = lines.slice(1).map((l) => Object.fromEntries(l.split(",").map((v, i) => [head[i], v])));
    expect(rows).toHaveLength(view.pooled.curve.length);
    view.pooled.curve.forEach((s, i) => {
      // the schedule's cumulative cost is what is paid
      expect(Number(rows[i].cumulative_paid_usd)).toBeCloseTo(s.cum_paid!, 2);
      expect(Number(rows[i].paid_usd)).toBeCloseTo(s.paid!, 2);
      expect(Number(rows[i].cumulative_connections)).toBe(s.to);
      expect(rows[i].iso3).toBe(s.iso3);
      // the grant is what is granted, nothing at a negative need; the signed need beside it
      expect(Number(rows[i].grant_usd_per_connection)).toBeCloseTo(Math.max(s.subsidy, 0), 2);
      expect(Number(rows[i].need_signed_usd_per_connection)).toBeCloseTo(s.subsidy, 2);
    });
  });
});

describe("the tab", () => {
  it("is live on Portfolio, after Programme", () => {
    const tabs = tabsOf("portfolio");
    const i = tabs.findIndex((t) => t.slug === "across-countries");
    expect(tabs[i]).toMatchObject({ title: "Across countries", dot: "live" });
    expect(tabs[i - 1].slug).toBe("programme");
  });

  it("writes signed dollars", () => {
    expect(usdSigned(-420)).toBe("USD -420");
    expect(usdSigned(6080)).toBe("USD 6,080");
  });
});
