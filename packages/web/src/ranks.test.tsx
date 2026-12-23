// Which figures a sub-page places, the words, and the block a reader sees.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { RankBlock, WIDE_RANKS, countLabel, countsNeedBand, rankSource, wideTitle } from "./components/RankBlock";
import { CELL_TABS, RANK_TABS, areaWords, captionWords, cellsFor, isFraction, levelWords, placeOf, placesFigures, plainSource, positionWords, ranksFor, rowWords, setWords, valueWords, type RankIndicator, type RankLevel, type RanksResponse } from "./ranks";

const bins = Array.from({ length: 12 }, (_, i) => ({ from: i, to: i + 1, count: (i + 1) * 10 }));
const level = (lvl: string, words: string, extra: Partial<RankLevel> = {}): RankLevel => ({
  level: lvl, name: lvl === "country" ? null : "Funhalouro", set: `DRE Atlas settlements in ${lvl === "country" ? "the country" : "Funhalouro"}`,
  n: 213, percentile: 97, tied: 0, rank: null, shows: "percentile", words, bins, site_bin: 10, ...extra,
});
const population: RankIndicator = {
  label: "Population", unit: "people", value: 5966, higher: "more people",
  levels: [level("admin2", "above 97% of DRE Atlas settlements in Funhalouro"), level("country", "above 99% of DRE Atlas settlements in the country")],
  source: "DRE Atlas settlements, v1", figure_of: "Riverbend (North) as the DRE Atlas counts it",
};
const lit: RankIndicator = {
  label: "Share of buildings lit", unit: "%", value: 0, higher: "more lit",
  levels: [level("admin2", "above 50% of DRE Atlas settlements in Funhalouro", { tied: 99, bins: [{ from: 0, to: 0.5, count: 200 }, { from: 0.5, to: 1, count: 13 }], site_bin: 0 })],
  source: "HREA over each settlement's outline", figure_of: "Riverbend (North) as the settlements table measures it",
};
const ranks: RanksResponse = { status: "computed", indicators: { population, lit_share: lit } };

describe("the ranks", () => {
  it("places each sub-page's own figures, and none where the route has none", () => {
    expect(ranksFor(ranks, "context/people").map(([k]) => k)).toEqual(["population"]);
    expect(ranksFor(ranks, "context/served-today").map(([k]) => k)).toEqual(["lit_share"]);
    expect(ranksFor(ranks, "context/country-and-region")).toEqual([]);
    expect(ranksFor({ status: "unavailable" }, "context/people")).toEqual([]);
    expect(ranksFor(null, "context/people")).toEqual([]);
    // every sub-page in the list is one the page's table names
    expect(Object.keys(RANK_TABS)).toContain("context/wealth");
  });

  it("says a share as a percentage, the ties where most of the set shares the value, and no internal names", () => {
    expect(isFraction(lit)).toBe(true);
    expect(isFraction(population)).toBe(false);
    expect(levelWords(lit.levels[0])).toBe("above 50% of atlas settlements in Funhalouro, 99% of them at the same value");
    expect(levelWords(population.levels[0])).toBe("above 97% of atlas settlements in Funhalouro");
    expect(plainSource(population.figure_of)).toBe("Riverbend (North) as the settlement atlas counts it");
    expect(plainSource(population.source)).toBe("the settlement atlas, v1");
    expect(plainSource(lit.source)).toBe("Estimated share of homes with light over each settlement's outline");
    expect(plainSource(lit.figure_of)).toBe("Riverbend (North) as the night-light reading measures it");
  });

  it("draws one block with each level's words, the site's bar and the source", () => {
    const html = renderToStaticMarkup(<RankBlock ranks={ranks} scope="context/people" />);
    expect(html).toContain("Where this place sits");
    expect(html).toContain("Population: 5966 people"); // the app writes no thousands separator below 10,000 (fmt)
    expect(html).toContain("Riverbend (North) as the settlement atlas counts it");
    // one plain line on what is compared to what, then one row per level in plain words
    expect(html).toContain("Riverbend (North) as the settlement atlas counts it, compared with the other atlas settlements in each area below.");
    expect(html).toContain("More populous than 97% of atlas settlements in Funhalouro district (top 3%).");
    expect(html).toContain("More populous than 97% of atlas settlements in the country (top 3%).");
    expect(html).not.toContain("DRE Atlas");
    expect(html.match(/class="here"/g)).toHaveLength(2);
    expect(html).toContain("Source: the settlement atlas, v1");
    expect(renderToStaticMarkup(<RankBlock ranks={ranks} scope="context/served-today" />)).toContain("Share of buildings lit: 0%");
    expect(renderToStaticMarkup(<RankBlock ranks={ranks} scope="context/flags" />)).toBe("");
    expect(renderToStaticMarkup(<RankBlock ranks={{ status: "no_settlement" }} scope="context/people" />)).toContain("holds no settlement of the settlement atlas");
    // Wealth says so too; a sub-page outside the two stays silent
    expect(renderToStaticMarkup(<RankBlock ranks={{ status: "no_settlement" }} scope="context/wealth" />)).toContain("holds no settlement of the settlement atlas");
    expect(renderToStaticMarkup(<RankBlock ranks={{ status: "no_settlement" }} scope="context/growth" />)).toBe("");
  });
});

const cellLevel = (lvl: string, name: string | null, pct: number, n: number, tied = 0): RankLevel => ({
  level: lvl, name, set: `populated cells of about 0.74 km2 in ${name ?? "the country"}`, n, percentile: pct, tied, rank: null, shows: "percentile",
  words: `above ${pct}% of populated cells of about 0.74 km2 in ${name ?? "the country"}`, bins, site_bin: 10,
});
const cell = (label: string, unit: string, value: number, source: string, tied = 0): RankIndicator => ({
  label, unit, value, higher: "more", source, figure_of: "the site's own 2 populated cells",
  levels: [cellLevel("admin3", "Funhalouro", 98, 1000, tied), cellLevel("admin2", "Funhalouro", 99, 3600, tied), cellLevel("admin1", "Inhambane", 99, 28000, tied), cellLevel("country", null, 99, 450000, tied)],
});
const cells: RanksResponse["cells"] = {
  status: "computed",
  cells: 2,
  units: { admin1: "Inhambane", admin2: "Funhalouro", admin3: "Funhalouro" },
  indicators: {
    population_density: cell("Population density", "people/km2", 1757.11, "WorldPop people per cell, from the national precompute"),
    light_at_night: cell("Light at night (likelihood)", "0 to 1", 0.031, "HREA's probability that a home is lit, from the national precompute"),
    radiance: cell("Night-light radiance", "nW/cm2/sr", 0, "NASA Black Marble (VNP46A4) annual night-light radiance, at each cell's centre", 99.1),
    wind: cell("Wind speed at 50 m", "m/s", 3.526, "Global Wind Atlas mean speed at 50 m, at each cell's centre"),
    growth: cell("Built-up surface added, 2010 to 2020", "percentage points of the land", 0.0462, "GHSL built-up surface, 2010 and 2020 epochs, over each cell's square"),
  },
};

describe("the ranks' cell figures", () => {
  it("places each sub-page's cell figures, with or without a settlement, and asks only where one is placed", () => {
    const withCells: RanksResponse = { ...ranks, cells };
    expect(cellsFor(withCells, "context/people").map(([k]) => k)).toEqual(["population_density"]);
    expect(cellsFor(withCells, "context/night-lights").map(([k]) => k)).toEqual(["light_at_night", "radiance"]);
    expect(cellsFor(withCells, "resource/wind").map(([k]) => k)).toEqual(["wind"]);
    expect(cellsFor({ status: "no_settlement", cells }, "context/growth").map(([k]) => k)).toEqual(["growth"]);
    expect(cellsFor({ status: "computed", cells: { status: "unavailable", note: "no cell set" } }, "context/people")).toEqual([]);
    expect(cellsFor(ranks, "context/people")).toEqual([]);
    expect(placesFigures("resource/wind")).toBe(true);
    expect(placesFigures("context/people")).toBe(true);
    expect(placesFigures("context/flags")).toBe(false);
    expect(Object.keys(CELL_TABS).every((k) => k.includes("/"))).toBe(true);
  });

  it("reads a tie share in percent, as the route gives it", () => {
    expect(levelWords(cells!.indicators!.radiance.levels[0])).toBe("above 98% of populated cells of about 0.74 km² in Funhalouro, 99% of them at the same value");
    expect(levelWords({ ...cells!.indicators!.radiance.levels[0], tied: 2 })).toBe("above 98% of populated cells of about 0.74 km² in Funhalouro");
    expect(levelWords({ ...population.levels[0], words: "above 100% of DRE Atlas settlements in Millbrook" })).toBe("at the top of atlas settlements in Millbrook");
  });

  it("says each figure with its unit in words and its source by the dataset's reader name", () => {
    const ind = cells!.indicators!;
    expect(valueWords(ind.population_density)).toBe("1757 people per km²");
    expect(valueWords(ind.light_at_night)).toBe("0.03 on a scale of 0 to 1");
    expect(valueWords(ind.radiance)).toBe("0 nW/cm²/sr");
    expect(valueWords(ind.wind)).toBe("3.53 m/s");
    expect(valueWords(ind.growth)).toBe("0.046 percentage points of the land");
    expect(plainSource(ind.population_density.source)).toBe("Population grid (WorldPop), people per cell, for every populated cell in the country");
    expect(plainSource(ind.light_at_night.source)).toBe("Estimated share of homes with light, for every populated cell in the country");
    expect(plainSource(ind.radiance.source)).toBe("Night-time lights (NASA), annual radiance, at each cell's centre");
    expect(plainSource(ind.wind.source)).toBe("Wind resource (Global Wind Atlas), mean speed at 50 m, at each cell's centre");
    expect(plainSource(ind.growth.source)).toBe("Built-up area (EU global map), 2010 and 2020, over each cell's square");
    expect(plainSource("Overture buildings per cell, from the national precompute")).toBe("Building footprints (open maps) per cell, for every populated cell in the country");
  });

  it("draws the settlement figures, then the cell figures, in one block, and the cells alone where the site holds no settlement", () => {
    const html = renderToStaticMarkup(<RankBlock ranks={{ ...ranks, cells }} scope="context/people" />);
    expect(html.indexOf("Population: 5966 people")).toBeLessThan(html.indexOf("Population density: 1757 people per km²"));
    expect(html).toContain("The site&#x27;s 2 populated cells taken together, compared with all populated cells of about 0.74 km² in each area below.");
    expect(html).toContain("than 98% of populated cells of about 0.74 km² in Funhalouro locality (top 2%).");
    expect(html).not.toContain("km2");
    const alone = renderToStaticMarkup(<RankBlock ranks={{ status: "no_settlement", cells }} scope="context/people" />);
    expect(alone).toContain("holds no settlement of the settlement atlas");
    expect(alone).toContain("Population density: 1757 people per km²");
    expect(alone.match(/data-testid="ranks"/g)).toHaveLength(1);
    expect(renderToStaticMarkup(<RankBlock ranks={{ status: "no_settlement", cells }} scope="resource/wind" />)).toContain("Wind speed at 50 m: 3.53 m/s");
  });
});

describe("the ranks' rows", () => {
  it("names each level by its name and kind, so a locality and a district of one name read apart", () => {
    const loc = { ...population.levels[0], level: "admin3", name: "Funhalouro", percentile: 95.1, tied: 2 };
    const dis = { ...population.levels[0], level: "admin2", name: "Funhalouro", percentile: 96.9, tied: 0.5 };
    expect(rowWords(loc)).toBe("Funhalouro locality: above 95%");
    expect(rowWords(dis)).toBe("Funhalouro district: above 97%");
    expect(rowWords({ ...dis, level: "admin1", name: "Inhambane" })).toBe("Inhambane province: above 97%");
    expect(rowWords({ ...dis, level: "country", name: null })).toBe("The country: above 97%");
  });

  it("reads the tie share in percent, the top of a set, a rank and no value", () => {
    const l = { ...population.levels[0], level: "admin3", name: "Funhalouro" };
    expect(rowWords({ ...l, percentile: 49, tied: 97.9 })).toBe("Funhalouro locality: above 49%, 98% at the same value");
    expect(rowWords({ ...l, percentile: 99.6, tied: 0 })).toBe("Funhalouro locality: at the top");
    expect(rowWords({ ...l, shows: "rank", rank: 3, n: 12 })).toBe("Funhalouro locality: 3rd of 12");
    expect(rowWords({ ...l, shows: null, percentile: null })).toBe("Funhalouro locality: no value to place");
  });

  it("names the set once, without the place", () => {
    expect(setWords(population)).toBe("atlas settlements");
    expect(setWords(cells!.indicators!.wind)).toBe("populated cells of about 0.74 km²");
  });

  describe("the position in plain words, and the rank bar", () => {
    const at = (p: number, extra: Partial<RankLevel> = {}) =>
      level("admin1", "", { name: "Zambézia", set: "DRE Atlas settlements in Zambézia", n: 15006, percentile: p, tied: 0.1, ...extra });
    it("says the position from the nearer end, the two shares adding to 100", () => {
      expect(positionWords("buildings", at(99.1), "Mozambique")).toBe("Larger than 99.1% of atlas settlements in Zambézia province (top 0.9%).");
      expect(positionWords("rwi", at(93.9))).toBe("Wealthier than 94% of atlas settlements in Zambézia province (top 6%).");
      expect(positionWords("rwi", at(25))).toBe("Poorer than 75% of atlas settlements in Zambézia province (bottom 25%).");
      // 91.5 and 8.5 both round up alone; the second share is taken from the first
      expect(positionWords("population", at(91.5))).toBe("More populous than 92% of atlas settlements in Zambézia province (top 8%).");
      expect(positionWords("grid_km", at(2.7))).toBe("Closer to the grid than 97% of atlas settlements in Zambézia province (bottom 3%).");
      expect(positionWords("grid_km", at(0.4))).toBe("Closer to the grid than 99.6% of atlas settlements in Zambézia province (bottom 0.4%).");
      // never "100%": a place above 99.95% of a large set reads 99.9 and 0.1
      expect(positionWords("buildings", at(100, { n: 56510, tied: 0 }))).toBe("Larger than 99.9% of atlas settlements in Zambézia province (top 0.1%).");
    });
    it("names the place the largest or smallest only where the counts prove it, and ties for an end", () => {
      // 213 members, mid-rank 99.8: nobody above, the place alone at its value
      expect(positionWords("buildings", level("admin2", "", { name: "Funhalouro", n: 213, percentile: 99.8, tied: 0.5 }))).toBe("The largest atlas settlement in Funhalouro district.");
      expect(positionWords("grid_km", level("admin2", "", { name: "Funhalouro", n: 213, percentile: 0.2, tied: 0.5 }))).toBe("The atlas settlement closest to the grid in Funhalouro district.");
      // 431 members, 3.7% share the top value
      expect(positionWords("lit_share", level("admin3", "", { name: "Riverbend", n: 431, percentile: 98.1, tied: 3.7 }))).toBe("Tied for best lit atlas settlement in Riverbend locality, with 4% of them.");
      // a large set, where rounding to 0.1 hides 45 members, is never called the largest
      expect(positionWords("buildings", level("country", "", { name: null, n: 56510, percentile: 100, tied: 0 }), "Mozambique")).toBe("Larger than 99.9% of atlas settlements in Mozambique (top 0.1%).");
      // the site's cells together are not one cell: above every cell, not "the densest cell"
      const cell = level("admin1", "", { name: "Nampula", set: "populated cells of about 0.74 km2 in Nampula", n: 200, percentile: 99.9, tied: 0 });
      expect(positionWords("building_density", cell)).toBe("Denser than every populated cell in Nampula province.");
    });
    it("says a large tie plainly, reads a small set in members, and an unknown figure as higher or lower", () => {
      expect(positionWords("lit_share", at(46.5, { tied: 93 }))).toBe("The same value as 93% of atlas settlements in Zambézia province.");
      expect(positionWords("radiance", at(49.8, { tied: 99.6 }))).toBe("The same value as 99.6% of atlas settlements in Zambézia province.");
      expect(positionWords("radiance", at(50, { tied: 100 }))).toBe("The same value as all atlas settlements in Zambézia province.");
      expect(positionWords("population", level("admin3", "", { name: "Funhalouro", n: 12, shows: "rank", rank: 3, percentile: null, tied: 8.3 }))).toBe("More populous than 9 of the 12 atlas settlements in Funhalouro locality.");
      expect(positionWords("population", level("admin3", "", { name: "Funhalouro", n: 12, shows: "rank", rank: 1, percentile: null, tied: 8.3 }))).toBe("The most populous atlas settlement in Funhalouro locality.");
      expect(positionWords("new_figure", at(80))).toBe("Higher than 80% of atlas settlements in Zambézia province (top 20%).");
      expect(positionWords("rwi", at(80, { shows: null, percentile: null, words: "no value to place" }))).toBe("Zambézia province: no value to place");
    });
    it("says in one line what is compared to what", () => {
      expect(captionWords(population)).toBe("Riverbend (North) as the settlement atlas counts it, compared with the other atlas settlements in each area below.");
      const cellInd = { figure_of: "the site's own 7 populated cells", levels: [level("admin3", "", { set: "populated cells of about 0.74 km2 in Funhalouro" })] };
      expect(captionWords(cellInd)).toBe("The site's 7 populated cells taken together, compared with all populated cells of about 0.74 km² in each area below.");
      expect(areaWords(level("admin3", "", { name: "Riverbend" }))).toBe("Riverbend locality");
      expect(areaWords(level("country", "", { name: null }), "Mozambique")).toBe("Mozambique");
    });
    it("draws each level's histogram with this place's bar dark, the words kept", () => {
      const html = renderToStaticMarkup(<RankBlock ranks={ranks} scope="context/people" country="Mozambique" />);
      expect(html).toContain("places by their figure, from the lowest on the left to the highest on the right; the dark bar is the one this place falls in");
      expect(html).toContain("More populous than 97% of atlas settlements in Mozambique (top 3%).");
      expect(html.match(/class="rank-hist"/g)).toHaveLength(2);
      expect(html).not.toContain('class="rank-bar"');
      // twelve bars a level, the place's (the 11th) the only dark one
      expect(html.match(/<rect /g)).toHaveLength(24);
      expect(html.match(/class="here"/g)).toHaveLength(2);
    });
    it("draws Wealth's index wide, each level's bars on the page with their counts, this place's value marked", () => {
      const rwiBins = Array.from({ length: 12 }, (_, i) => ({ from: -0.6 + i * 0.1, to: -0.5 + i * 0.1, count: [2, 5, 9, 14, 21, 30, 25, 18, 12, 6, 3, 1][i] }));
      const rwiLevel = (lvl: string, name: string | null, pct: number, n: number) =>
        level(lvl, "", { name, set: `DRE Atlas settlements in ${name ?? "the country"}`, n, percentile: pct, bins: rwiBins, site_bin: 4 });
      const rwi: RankIndicator = {
        label: "Relative wealth index", unit: null, value: -0.2, higher: "wealthier",
        levels: [rwiLevel("admin3", "Funhalouro", 81, 51), rwiLevel("admin2", "Funhalouro", 89, 213), rwiLevel("admin1", "Inhambane", 83, 1397), rwiLevel("country", null, 81, 56510)],
        source: "DRE Atlas settlements, 2025-06-10; relative wealth index by Meta and CIESIN, CC BY-NC 4.0 (non-commercial use only)", figure_of: "Riverbend (North) as the DRE Atlas counts it",
      };
      const wealth: RanksResponse = { status: "computed", settlement: { dre_id: "kgbsy662zc", name: "Riverbend (North)" }, indicators: { rwi } };
      expect(WIDE_RANKS["context/wealth"]).toEqual(["rwi"]);
      const html = renderToStaticMarkup(<RankBlock ranks={wealth} scope="context/wealth" country="Mozambique" />);
      // the finding as the chart's title, from the levels' own percentiles
      expect(html).toContain("Riverbend (North): wealthier than 81% to 89% of atlas settlements in its locality, district, province and country");
      // the words stay, one a level, over its full-width bars; no small chart and no hover needed
      expect(html.match(/data-testid="rank-words"/g)).toHaveLength(4);
      expect(html).toContain("Wealthier than 89% of atlas settlements in Funhalouro district (top 11%).");
      expect(html.match(/rank-wide"/g)).toHaveLength(4);
      expect(html).not.toContain('class="rank-hist"');
      // every bar's count written on the page, this place's bar dark once a level, its value marked
      expect(html.match(/class="ck-tick rank-count( here)?"/g)).toHaveLength(48);
      expect(html.match(/<rect[^>]*class="here"/g)).toHaveLength(4);
      expect(html.match(/this place -0.2</g)).toHaveLength(4);
      // the kit's frame: the CSV link with every bar
      expect(html).toContain("Download data (CSV)");
      // the index's licence line, with its links, once, in place of the served "Meta and CIESIN"
      // credit; the atlas keeps its source line
      expect(html.match(/data-testid="rwi-licence"/g)).toHaveLength(1);
      expect(html).toContain("https://data.humdata.org/dataset/relative-wealth-index");
      expect(html).not.toContain("CIESIN");
      expect(html).toContain("Source: the settlement atlas, 2025-06-10</p>");
      // drawn 600 wide on a full panel, 360 on a phone so the counts stay readable there
      expect(html.match(/viewBox="0 0 600 /g)).toHaveLength(4);
      vi.stubGlobal("window", { matchMedia: () => ({ matches: false, addEventListener() {}, removeEventListener() {} }) });
      try {
        const phone = renderToStaticMarkup(<RankBlock ranks={wealth} scope="context/wealth" country="Mozambique" />);
        expect(phone.match(/viewBox="0 0 360 /g)).toHaveLength(4);
        expect(phone.match(/class="ck-tick rank-count( here)?"/g)).toHaveLength(48);
        expect(phone.match(/this place -0.2</g)).toHaveLength(4);
      } finally {
        vi.unstubAllGlobals();
      }
      // the other sub-pages keep the small charts
      const people = renderToStaticMarkup(<RankBlock ranks={ranks} scope="context/people" country="Mozambique" />);
      expect(people).not.toContain("rank-wide");
      expect(people.match(/class="rank-hist"/g)).toHaveLength(2);
    });
    it("drops only the index's served credit from a rank's source line", () => {
      const served = "DRE Atlas settlements, 2025-06-10; relative wealth index by Meta and CIESIN, CC BY-NC 4.0 (non-commercial use only)";
      expect(rankSource("rwi", served)).toBe("DRE Atlas settlements, 2025-06-10");
      expect(rankSource("population", served)).toBe(served);
      expect(rankSource("rwi", "DRE Atlas settlements, 2025-06-10")).toBe("DRE Atlas settlements, 2025-06-10");
      expect(rankSource("rwi", null)).toBe("");
      const d132 = "DRE Atlas settlements, 2025-06-10; Relative Wealth Index: Data for Good at Meta; Chi, Fang, Chatterjee and Blumenstock (2022), PNAS 119(3), e2113658119. CC BY-NC 4.0. Modified by GISEle-L (aggregated and used as a demand input). Non-commercial use only.";
      expect(rankSource("rwi", d132)).toBe("DRE Atlas settlements, 2025-06-10");
    });
    it("writes a bar's count in full with its thousands, in a band where a bar is too narrow for it", () => {
      expect([0, 7, 999, 1000, 1913, 4834, 21870, 1250000].map(countLabel)).toEqual(["0", "7", "999", "1,000", "1,913", "4,834", "21,870", "1,250,000"]);
      // the 600 drawing's bars (pitch 50.25) hold six figures; the phone's 360 (pitch 30.25) do not
      const country = [271, 2333, 21402, 21870, 4834, 1913, 348, 119, 56, 12, 8, 2].map(countLabel);
      expect(countsNeedBand(country, 50.25)).toBe(false);
      expect(countsNeedBand(country, 30.25)).toBe(true);
      expect(countsNeedBand(["1", "4", "9", "16", "2", "7"], 30.25)).toBe(false);
    });
    it("titles a wide chart by its finding, or where the place sits when the levels disagree", () => {
      const at = (pct: number) => level("admin2", "", { percentile: pct });
      expect(wideTitle("rwi", { levels: [at(20), at(10)] }, "Marlow")).toBe("Marlow: poorer than 80% to 90% of atlas settlements in its district and district");
      expect(wideTitle("rwi", { levels: [at(20), at(80)] }, "Marlow")).toBe("Where Marlow sits in its district and district");
      expect(wideTitle("rwi", { levels: [at(60)] }, null)).toBe("This place: wealthier than 60% of atlas settlements in its district");
    });
    it("keeps the rank bar, its mark at the place's percentile, where a level has no bars", () => {
      const bare = { ...population, levels: population.levels.map((l) => ({ ...l, bins: [], site_bin: null })) };
      const html = renderToStaticMarkup(<RankBlock ranks={{ status: "computed", indicators: { population: bare } }} scope="context/people" country="Mozambique" />);
      expect(html.match(/class="rank-bar"/g)).toHaveLength(2);
      // 97th percentile on a 96 px bar: the mark at 93.1 px, less half its width
      expect(html).toContain('x="91.62"');
      expect(placeOf(at(97))?.pct).toBe(97);
    });
    it("gives every figure at every level plain words, the shares adding to 100", () => {
      // ten settlement figures and six cell figures, each at four levels and six places
      const figures = [
        "population", "buildings", "lit_share", "grid_km", "rwi", "demand_kwh_day", "connections", "pv", "town_km", "planned_grid_km",
        "population_density", "building_density", "light_at_night", "wind", "growth", "radiance",
      ];
      const levels: [string, string | null][] = [["admin3", "Funhalouro"], ["admin2", "Funhalouro"], ["admin1", "Inhambane"], ["country", null]];
      let rows = 0;
      for (const k of figures)
        for (const [lvl, name] of levels)
          for (const percentile of [0.4, 12.5, 50, 63.7, 97, 99.99]) {
            const says = positionWords(k, level(lvl, "", { name, percentile, n: 15006 }), "Mozambique");
            expect(says, `${k} ${lvl} ${percentile}`).toMatch(/^(.+ than [\d.]+% of .+ \((top|bottom) [\d.]+%\)|The same value as .+|Tied for .+|The .+ in .+|.+ than every .+)\.$/);
            expect(says).not.toMatch(/Higher than|Lower than|DRE Atlas|km2|undefined|null|at the top|above \d/);
            const m = says.match(/than ([\d.]+)% .*\((?:top|bottom) ([\d.]+)%\)/);
            if (m) expect(Number(m[1]) + Number(m[2])).toBeCloseTo(100, 6);
            rows += 1;
          }
      expect(rows).toBe(16 * 4 * 6);
    });
  });
});
