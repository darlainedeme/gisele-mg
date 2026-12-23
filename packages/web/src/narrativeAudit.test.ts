// Site card's people, Public facilities' kinds a site has none of, and Land cover's leading class,
// each filled from what the run holds.

import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { NARRATIVE, fill, pageOf, singular, tabOf } from "./narrative";
import { narrativeValues } from "./narrativeValues";
import type { Study } from "./study";

const v = (value: number | string) => ({ value });
const study = {
  site: { site: { name: "Riverbend (North)", area_km2: v(1.029), district: v("Funhalouro"), province: v("Inhambane"), country: v("MOZ") } },
  blocks: {
    block2: { summary: { buildings: v(1928), persons: v(4691.9), by_class: { public: 1, residential: 1921, commercial: 3 }, by_subtype: { "public/school": 1, "residential/house": 1921 } } },
    block1: { indicators: [{ key: "landcover.tree_cover", value: v(0.1502) }, { key: "landcover.grassland", value: v(0.4447) }, { key: "landcover.built-up", value: v(0.2258) }] },
  },
} as unknown as Study;
const row = (page: string, tab: string) => NARRATIVE.find((r) => pageOf(r) === page && tabOf(r) === tab)!;

describe("the audit's sentence figures", () => {
  it("fills Site card's people from the twin", () => {
    expect(fill(row("site", "site-card").shows, narrativeValues(study, "site", "site-card", "central"))).toBe(
      "Riverbend (North) covers 1.03 km2 and holds about 4,692 people in 1,928 buildings.",
    );
  });

  it("counts a kind of public building the site has none of as 0, and one in the singular", () => {
    expect(fill(row("community", "public-facilities").shows, narrativeValues(study, "community", "public-facilities", "central"))).toBe(
      "1 school, 0 health facilities and 0 other public buildings.",
    );
  });

  it("splits the buildings by type, grouped, with one public building in the singular", () => {
    expect(fill(row("community", "buildings-by-type").shows, narrativeValues(study, "community", "buildings-by-type", "central"))).toBe(
      "1,928 buildings: 1,921 homes, 3 businesses, 1 public building and 3 other buildings.",
    );
  });

  it("counts a class the twin has no building of as 0, once it lists its classes", () => {
    const millbrook = {
      site: study.site,
      blocks: { block2: { summary: { buildings: v(220), by_class: { ancillary: 21, public: 1, residential: 198 } } } },
    } as unknown as Study;
    const values = narrativeValues(millbrook, "community", "buildings-by-type", "central");
    expect(fill(row("community", "buildings-by-type").shows, values)).toBe("220 buildings: 198 homes, 0 businesses, 1 public building and 21 other buildings.");
    expect(values.n_ancillary).toBe("21");
    const none = { site: study.site, blocks: { block2: { summary: { buildings: v(220) } } } } as unknown as Study;
    expect(fill(row("community", "buildings-by-type").shows, narrativeValues(none, "community", "buildings-by-type", "central"))).toBe("");
  });

  it("names Land cover's leading class and its share", () => {
    const values = narrativeValues(study, "context", "land-cover", "central");
    expect([values.top_cover, values.top_cover_share]).toEqual(["grassland", "44%"]);
  });

  it("puts a count of one in the singular, and leaves other counts alone", () => {
    expect(singular("1 schools, 11 schools, 0.1 buildings and 1,928 buildings")).toBe("1 school, 11 schools, 0.1 buildings and 1,928 buildings");
  });
});

describe("the rows split at a semicolon, so a clause whose figure the run holds stays", () => {
  it("keeps Land cover's leading class without the tree-cover loss", () => {
    expect(fill(row("context", "land-cover").shows, narrativeValues(study, "context", "land-cover", "central"))).toBe("Grassland covers 44% of the site.");
  });
  it("keeps the peak hour without the months, and the public load without the critical share", () => {
    expect(fill(row("demand", "the-day-and-the-year").shows, { peak_time: "18:00" })).toBe("Use peaks at 18:00.");
    expect(fill(row("demand", "public-and-critical-loads").shows, { kwh_public: "2190" })).toBe("Public buildings use 2190 kWh a year.");
  });
});
