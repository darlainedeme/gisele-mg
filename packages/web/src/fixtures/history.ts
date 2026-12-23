// A village's history with every series filled in: the example's own record, with invented
// populations, buildings and built-up area where the example has none. No real place is in it.
import type { History } from "../types";
import { ofRun } from "./example";

const span = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => from + i);
/** `people` grown at `rate` a year from `from` to `to`. */
const grown = (people: number, rate: number, from: number, to: number) => span(from, to).map((year) => ({ year, people: people * (1 + rate) ** (year - from) }));

const GRID = 2000; // people in 2025 by the population grid
const TOOL = 2200; // people in 2025 by the tool's own count
const NATIONAL = 0.0268;
const both = (rate: number) => ({ factor: (1 + rate) ** 10, series: grown(GRID, rate, 2025, 2035), twin: grown(TOOL, rate, 2025, 2035) });

// five-year bands: women and men per band, the young ones first
const AGES = ["0", "1-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30-34", "35-39", "40-44", "45-49", "50-54", "55-59", "60-64", "65-69", "70-74", "75-79", "80-84", "85-89", "90+"];
const WOMEN = [38, 142, 145, 125, 100, 85, 75, 65, 55, 45, 40, 32, 25, 20, 12, 8, 4, 2, 1, 1];
const MEN = [38, 142, 145, 125, 98, 78, 66, 58, 50, 42, 36, 28, 22, 18, 10, 6, 3, 1, 1, 0];
const groups = AGES.map((age, i) => ({ age, from: parseInt(age, 10), female: WOMEN[i], male: MEN[i] }));
const people = (lo: number, hi: number) => groups.filter((g) => g.from >= lo && g.from < hi).reduce((s, g) => s + g.female + g.male, 0);
const sum = (v: number[]) => v.reduce((a, b) => a + b, 0);

const base = ofRun<History>("/history");
const { ntl_trend_band: _band, ...parameters } = base.parameters;

export const VILLAGE_HISTORY: History = {
  ...base,
  parameters,
  unavailable: {},
  // never lit in any year the satellites cover
  night_lights: {
    ...base.night_lights,
    joined: span(1992, 2025).map((year) => ({ year, lit_share: 0, mean_dn: 0, sum_dn: 0, source: (year <= 2024 ? "li" : "black_marble") as "li" | "black_marble" })),
    first_lit_year: null,
    black_marble_first_light: null,
  },
  growth: {
    ghsl: [1975, 1980, 1985, 1990, 1995, 2000, 2005, 2010, 2015, 2020, 2025, 2030].map((year, i) => ({ year, built_ha: 10 + 0.5 * i, projected: year > 2020 })),
    open_buildings: span(2016, 2023).map((year, i) => ({ year, buildings: 1000 + 20 * i })),
  },
  population: {
    ...base.population,
    worldpop: grown(1500, 0.03, 2015, 2030).map((p) => (p.year === 2025 ? { ...p, people: GRID } : p)),
    growth_rate: 0.03,
    growth_period: [2015, 2025],
    peak_year: 2030,
    peak_is_last: true,
    ghsl: [{ year: 2020, people: 2400 }, { year: 2025, people: 2600 }, { year: 2030, people: 2800 }],
    buildings_estimate: TOOL,
    projection: {
      method: "The population grid's count over the polygon in 2025, grown each year to 2035 at the national rate.",
      tag: "proxy",
      anchor_year: 2025,
      growth_class: "rural",
      smod: 13,
      rate: NATIONAL,
      national_growth: NATIONAL,
      rate_held_constant: false,
      rate_source: "UN WPP 2024",
      factor: both(NATIONAL).factor,
      central: both(NATIONAL).series,
      twin: both(NATIONAL).twin,
      sensitivities: {
        class_rate: { label: "the rural rate (World Bank WDI), 1.50% a year, held constant", value: null, ...both(0.015) },
        migration_illustrative_0_5: { label: "illustrative +0.5 points a year, no published magnitude", value: 0.5, ...both(NATIONAL + 0.005) },
        migration_illustrative_1_0: { label: "illustrative +1.0 point a year, no published magnitude", value: 1, ...both(NATIONAL + 0.01) },
        site_trend: { label: "this site's WorldPop trend 2015 to 2025, 3.00% a year, held constant", value: null, ...both(0.03) },
      },
    },
    pyramid: {
      groups,
      total: sum(WOMEN) + sum(MEN),
      sex_ratio: (100 * sum(MEN)) / sum(WOMEN),
      dependency_ratio: (100 * (people(0, 15) + people(65, 200))) / people(15, 65),
      child_dependency: (100 * people(0, 15)) / people(15, 65),
      old_dependency: (100 * people(65, 200)) / people(15, 65),
    },
  },
};
