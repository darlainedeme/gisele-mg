// the context page's people and wealth: the population as a number and a range with the two gridded counts beside
// it, and the wealth index's cells with the households' consumption, labelled consumption, with the
// index's error against the spread between cells.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { ContextSheet, Indicator, Value, WealthPanel } from "../types";
import { PopulationBlock, WEALTH_HOW, WealthBlock } from "./contextPeople";

const v = (value: number, over: Partial<Value> = {}): Value => ({
  value,
  unit: null,
  tag: "proxy",
  status: "computed",
  sources: [],
  band: null,
  note: null,
  ...over,
});

const row = (key: string, label: string, value: Value): Indicator => ({ key, label, section: "3.3", value });

const sheet = (indicators: Indicator[]) => ({ indicators }) as unknown as ContextSheet;

const panel = (homesteads: number | undefined): WealthPanel => ({
  tiles: [
    {
      x: 9744,
      y: 9335,
      rwi: -0.412,
      error: 0.381,
      national_rank: 0.31,
      cell: "own cell",
      residential_in_tile: 640,
      homesteads_in_tile: homesteads,
      site_buildings: 245,
    },
  ],
  local_spread: {
    cells: 12,
    rwi_min: -0.6,
    rwi_max: -0.2,
    rwi_sd_between_cells: 0.18,
    error_median: 0.37,
    error_over_spread: 2.08,
  },
  consumption: {
    quantiles: [0.2, 0.5, 0.8],
    per_person_usd_2017ppp_day: [1.1, 1.6, 2.4],
    household_month_lcu: [3300, 4800, 7200],
    household_month_usd: [51.7, 75.21, 112.82],
    persons_per_household: 4,
    currency: "MZN",
    price_year: 2025,
    fx_per_usd: 63.82,
  },
  rwi_error_band: { median_household_month_usd: [52, 75, 104] },
  between_share: 0.5,
  national_percentile: [0.2, 0.4, 0.6],
  rural_percentile: [0.3, 0.5, 0.7],
});

describe("the context page's people and wealth", () => {
  it("shows the proposed population with its range, and the gridded counts beside it", () => {
    const out = renderToStaticMarkup(
      <PopulationBlock
        sheet={sheet([
          row(
            "people.population",
            "Population",
            v(328, { band: { p10: 301, p50: 328, p90: 356 }, note: "82 households (households from homesteads, ...)" }),
          ),
          row("people.population_worldpop", "WorldPop", v(514.2)),
          row("people.population_ghsl", "GHS-POP", v(470.6)),
          row("people.persons_per_household", "Persons per household (Inhambane, DHS 2022-23)", v(4)),
        ])}
      />,
    );
    expect(out).toContain('data-testid="population"');
    expect(out).toContain("301 to 356");
    expect(out).toContain("514");
    expect(out).toContain("82 households (households from homesteads");
    expect(renderToStaticMarkup(<PopulationBlock sheet={sheet([])} />)).toBe("");
  });

  it("shows the site's index, its uncertainty, and three household spending estimates", () => {
    const out = renderToStaticMarkup(<WealthBlock w={panel(88)} index={v(-0.309, { note: "error 0.34 (Meta's estimate for the cell)" })} />);
    expect(out).toContain('data-testid="wealth-index"');
    expect(out).toContain("-0.309");
    expect(out).toContain("The estimated error is about 0.34 index points.");
    expect(out).toContain("Typical differences between nearby areas are smaller than the uncertainty");
    expect(out.match(/<dt>/g)).toHaveLength(3);
    expect(out).toContain("MZN 4800 (USD 75.21)");
    expect(out).toContain("ranges from USD 52 to 104 per month");
    expect(out).not.toContain("<table");
    expect(out).not.toContain("homestead count");
    expect(renderToStaticMarkup(<WealthBlock w={null} index={v(-0.309)} />)).toContain("Household spending estimates are unavailable");
  });

  it("names the country table's row where the survey has none for the country", () => {
    const w = panel(88);
    const own = "the country table's persons per household for the site's country: 2024 census 4.4 (4.7 in 2014); urban and rural unverified";
    const out = renderToStaticMarkup(
      <WealthBlock w={{ ...w, consumption: { ...w.consumption!, persons_per_household: 4.4, persons_source: own, persons_tag: "default", currency: "UGX" } }} />,
    );
    expect(out).toContain(
      "4.4 people per household (the country table&#x27;s persons per household for the site&#x27;s country: 2024 census 4.4 (4.7 in 2014); urban and rural unverified)",
    );
    expect(out).not.toContain("Mozambique&#x27;s DHS");
    expect(out).toContain('class="tag default"');
    // a survey row's record carries no source of its own: the sentence is as before, no chip
    expect(renderToStaticMarkup(<WealthBlock w={w} />)).not.toContain('class="tag default"');
  });

  it("names the site's country's distribution, not Mozambique's survey, and leaves the credit to the page's one line", () => {
    expect(WEALTH_HOW).toContain("for the site's country (PIP, the country's latest national consumption survey)");
    expect(WEALTH_HOW).not.toContain("Mozambique");
    expect(WEALTH_HOW).not.toContain("fine for research");
  });
});
