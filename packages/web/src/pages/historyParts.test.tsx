// Context's Growth, Night lights and People, from an invented village's history. Their narrative slots, the night lights' trend rule (a placeholder display
// rule), the shared year axis of the kit's charts, and each tab drawn with no table in reader
// mode.

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null }));

import { VILLAGE_HISTORY as village } from "../fixtures/history";
import { rowsFor } from "../narrative";
import { historyValues, lightTrend, TREND_BAND, underFifteen } from "../narrativeValues";
import { PAGE_DEFS } from "../pagedefs";
import type { History } from "../types";
import { HistoryView, litWords, onYears, shortSensitivity, sureWords, trendTail, yearsOf } from "./History";

describe("the narrative's slots from the history", () => {
  it("Growth: the yearly growth and the year it is measured from", () => {
    expect(historyValues(village, "growth")).toEqual({
      growth_rate: "3%",
      start_year: "2015",
      // buildings seen from space and the built-up area, first and last
      buildings_seen_first: "1,000",
      first_seen_year: "2016",
      buildings_seen_last: "1,140",
      last_seen_year: "2023",
      built_ha_first: "10",
      built_first_year: "1975",
      built_ha_last: "14.5",
      built_last_year: "2020",
    });
  });

  it("fills the People and Age pyramid narratives with the saved figures", () => {
    expect(historyValues(village, "people")).toEqual({ population: "2,000", growth_rate: "3%", start_year: "2015", people_tool: "2,200", people_2035: "2,605" });
    expect(historyValues(village, "age-and-sex")).toEqual({ share_under_15: "45%", sex_ratio: "95", dependants: "91" });
    expect(underFifteen(village)).toBe("45%");
  });

  it("Night lights: no first-lit year, so the sentence has nothing to say", () => {
    expect(historyValues(village, "night-lights")).toEqual({ first_lit_year: null, trend_text: null, last_lit_year: "2020", last_lit_share: "26%" });
  });

  it("the night lights' trend: the last year's mean DN against the first lit year's, by the history's band", () => {
    const band = { value: 0.1, unit: "share of the first lit year's mean brightness", tag: "default" as const, basis: "placeholder" };
    const lit = (last: number, withBand = true): History => ({
      ...village,
      parameters: withBand ? { ...village.parameters, [TREND_BAND]: band }: village.parameters,
      night_lights: {
        ...village.night_lights,
        first_lit_year: 2015,
        joined: [
          { ...village.night_lights.joined[0], year: 2015, mean_dn: 2 },
          { ...village.night_lights.joined[0], year: 2025, mean_dn: last },
        ],
      },
    });
    expect(lightTrend(lit(2.5))).toBe("grown");
    expect(lightTrend(lit(1.5))).toBe("dimmed");
    expect(lightTrend(lit(2.1))).toBe("held about steady");
    expect(historyValues(lit(2.5), "night-lights")).toMatchObject({ first_lit_year: "2015", trend_text: "grown" });
    // the band is the register's parameter, never a constant in the page: without it, no word
    expect(village.parameters[TREND_BAND]).toBeUndefined();
    expect(lightTrend(lit(2.5, false))).toBeNull();
    expect(lightTrend({ ...lit(2.5), parameters: { ...lit(2.5).parameters, [TREND_BAND]: { ...band, value: 0.3 } } })).toBe("held about steady");
  });
});

describe("the kit's charts on one year axis", () => {
  it("lines up series of different years, a gap where one has no value", () => {
    const a = [{ year: 2020, value: 1 }, { year: 2015, value: 0 }];
    const b = [{ year: 2025, value: 3 }];
    const years = yearsOf(a, b);
    expect(years).toEqual([2015, 2020, 2025]);
    expect(onYears(years, a)).toEqual([0, 1, null]);
    expect(onYears(years, b)).toEqual([null, null, 3]);
  });

  it("reads a population series' end from its own last year", () => {
    const up = [{ year: 2025, value: 10 }, { year: 2030, value: 12 }, { year: 2035, value: 14 }];
    expect(trendTail(up)).toBe(", still rising in 2035");
    expect(trendTail([...up, { year: 2040, value: 13 }])).toBe(", peaking in 2035");
    expect(trendTail([{ year: 2025, value: 10 }, { year: 2030, value: 10 }])).toBe("");
    expect(trendTail([{ year: 2025, value: null }])).toBe("");
  });

  it("puts a threshold in words, not a score", () => {
    expect(sureWords(0.5)).toBe("fairly sure");
    expect(sureWords(0.8)).toBe("at least 80% sure");
    expect(litWords(0.5)).toBe("more likely lit than not");
  });

  it("labels projection cases in plain words", () => {
    expect(shortSensitivity("illustrative +0.5 points a year, no published magnitude")).toBe("+0.5 points a year after grid arrival (illustrative)");
    expect(shortSensitivity("illustrative +1.0 point a year, no published magnitude")).toBe("+1.0 point a year after grid arrival (illustrative)");
    expect(shortSensitivity("national rate (UN WPP 2024), 2.68% a year")).toBe("National population growth, 2.68% a year");
    expect(shortSensitivity("something else")).toBe("something else");
  });
});

describe("each tab, drawn from the village's history", () => {
  const html = (part: "growth" | "night-lights" | "people" | "age-and-sex") => renderToStaticMarkup(<HistoryView h={village} part={part} />);

  it("states each chart's finding in its title", () => {
    expect(html("growth")).toMatch(/\d+ buildings seen from space in 2016, \d+ in 2023/);
    expect(html("night-lights")).toContain("Not lit at night in any year to 2025");
    expect(html("people")).toContain("2,000 people in 2025, still rising in 2035");
    expect(html("age-and-sex")).toContain("45% of the people here are under 15");
  });

  it("shows Age pyramid at the same tab address with its narrative", () => {
    const tab = PAGE_DEFS.find((p) => p.id === "context")?.tabs.find((t) => t.slug === "age-and-sex");
    expect(tab?.title).toBe("Age pyramid");
    expect(rowsFor("context", "age-and-sex")).toHaveLength(1);
    expect(html("people")).not.toContain('data-testid="pyramid"');
    expect(html("age-and-sex")).toContain("<h2>Age pyramid</h2>");
    expect(html("age-and-sex")).toContain('data-testid="pyramid"');
  });

  it("draws all saved projection cases on one chart with the central line emphasized", () => {
    const people = html("people");
    const figures = people.match(/<figure[\s\S]*?<\/figure>/g) ?? [];
    expect(figures).toHaveLength(1);
    expect(people).not.toContain("<select");
    const chart = figures[0]!;
    const paths = chart.match(/<path[^>]*>/g) ?? [];
    const sensitivities = Object.values(village.population.projection!.sensitivities);
    expect(paths).toHaveLength(3 + sensitivities.length + 1);
    for (const path of paths.slice(3, -1)) expect(path).toContain('stroke-dasharray="4 3"');
    expect(paths.at(-1)).toContain('style="stroke:var(--ink)"');
    expect(paths.at(-1)).not.toContain("stroke-dasharray");
    const legend = chart.match(/<div class="ck-legend">[\s\S]*?<\/div>/)?.[0];
    const end = chart.match(/data-tip="2035: [^"]+"/)?.[0];
    expect(legend).toContain("Central projection");
    expect(end).toContain("Central projection 2605 people");
    for (const { label, series } of sensitivities) {
      const name = shortSensitivity(label);
      expect(legend).toContain(name);
      expect(end).toContain(`${name} ${Math.round(series.find((p) => p.year === 2035)!.people)} people`);
    }
  });

  it("shows both current counts and every 2035 count in the page content", () => {
    const people = html("people");
    const counts = people.split('data-testid="population-counts"')[1]?.split("<figure")[0];
    expect(counts).toMatch(/Population grid, 2025<\/div>.*?>2,000<\/span>/);
    expect(counts).toMatch(/People the tool counts<\/div>.*?>2,200<\/span>/);
    const afterChart = people.split("</figure>")[1];
    expect(afterChart).toContain('data-testid="projection-2035"');
    expect(afterChart).toContain("People in 2035");
    for (const [grid, tool] of [["2,605", "2,866"], ["2,321", "2,553"], ["2,735", "3,009"], ["2,871", "3,158"], ["2,688", "2,957"]]) {
      expect(afterChart).toContain(`Population grid <b class="num">${grid}</b> · Tool estimate <b class="num">${tool}</b>`);
    }
  });

  it("titles and labels carry the lexicon's reader names, no dataset name or score", () => {
    for (const part of ["growth", "night-lights", "people", "age-and-sex"] as const) {
      const h = html(part).replace(/<div class="ck-sr">[\s\S]*?<\/div>/g, "").replace(/<details[\s\S]*?<\/details>/g, "");
      for (const raw of ["twin", "Li harmonised", "presence 0.5", "lightscore", "DN 7", "Open Buildings", "HREA", "Black Marble", "WorldPop puts", "GHSL"]) {
        expect(h, `${part}: ${raw}`).not.toContain(raw);
      }
    }
    // the series by plain names, the two population grids told apart; How this is calculated keeps
    // the datasets' names
    const plain = (part: "growth" | "people") => html(part).replace(/<details[\s\S]*?<\/details>/g, "");
    expect(plain("people")).toContain("Population grid, its projection");
    expect(plain("people")).toContain("Second population grid");
    expect(plain("people")).not.toMatch(/WorldPop|EU global map/);
    expect(plain("growth")).toContain("Built-up area, its projection");
    expect(plain("growth")).not.toContain("EU global map");
  });

  it("shows no table in reader mode: the assumptions, sources and outputs are working notes", () => {
    for (const part of ["growth", "night-lights", "people", "age-and-sex"] as const) {
      const h = html(part).replace(/<div class="ck-sr">[\s\S]*?<\/div>/g, "");
      expect(h, part).not.toContain("<table");
      expect(h, part).not.toContain("This page&#x27;s assumptions");
    }
  });
});
