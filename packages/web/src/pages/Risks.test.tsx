// An overlap with a listed mini-grid reads "review", a referral, never a severity.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

// the page's map and API modules need a browser; the level chip and the counts do not
vi.mock("../map/MapView", () => ({ siteLayer: () => null }));
vi.mock("./maps", () => ({ Legend: () => null, usePageMap: () => null }));
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { LEVEL_COLOR, LevelChip, counts, EnvironmentalScreen, RiskEvidence, hazardLayers, hazardsForTab, riskNarrativeValues, riskSource, riskThresholdDetails, riskWords, thresholdChange } from "./Risks";
import { narrativeText } from "../components/Narrative";
import { PlannedHere } from "../components/Planned";
import { combine } from "../pending";
import { ofRun } from "../fixtures/example";
import { LEXICON } from "../lexicon";
import type { FC, RiskRegister, RiskRow } from "../types";

const register = ofRun<RiskRegister>("/risks?lens=planner");

describe("the review level", () => {
  it("shows as review in its own colour, apart from the severities", () => {
    const html = renderToStaticMarkup(<LevelChip level="review" />);
    expect(html).toContain(">review<");
    expect(LEVEL_COLOR.review).not.toEqual(LEVEL_COLOR.high);
    expect(LEVEL_COLOR.review).not.toEqual(LEVEL_COLOR.medium);
    expect(LEVEL_COLOR.review).not.toEqual(LEVEL_COLOR.low);
  });

  it("is counted on its own", () => {
    const rows = [{ level: "review" }, { level: "not_assessed" }, { level: "high" }] as RiskRow[];
    const c = counts(rows);
    expect(c.review).toBe(1);
    expect(c.not_assessed).toBe(1);
    expect(c.high).toBe(1);
    expect(c.medium).toBe(0);
  });
});

describe("Risks, from the stored register", () => {
  it("keeps missing evidence distinct from low and review levels", () => {
    const row = { ...register.rows[0], level: "not_assessed", value_tag: null, evidence: "The hazard source could not be read.", sources: [] } as RiskRow;
    const html = renderToStaticMarkup(<RiskEvidence row={row} />);
    expect(html).toContain("The hazard source could not be read.");
    expect(html).toContain("Field check:");
    expect(html).toContain('title="Source not yet available.');
    expect(html).not.toContain(">Source:");
    expect(html).not.toMatch(/<details|<summary/);
    expect(counts([row]).not_assessed).toBe(1);
    expect(counts([row]).low).toBe(0);
  });

  it("keeps the register's source and threshold in the evidence hover", () => {
    const row = register.rows.find((r) => r.id === "tree_cover")!;
    const html = renderToStaticMarkup(<RiskEvidence row={row} />);
    expect(html).toContain(riskWords(row.evidence));
    expect(html).toContain("Walk the route for clearances, growth, pruning access and land permissions.");
    expect(html).toContain(`title="Data: ${riskSource(row.sources[0])}. Threshold: ${riskWords(row.threshold!)}. The 10% share of the network is a screening choice in this tool, not a published standard."`);
    expect(html).not.toMatch(/>(?:Threshold|Source):/);
    expect(html).not.toMatch(/<details|<summary|block\d/);
  });

  it("keeps each threshold's note and any supplied source in its hover", () => {
    const value = register.parameters.flood_depth_high_m;
    expect(riskThresholdDetails("flood_depth_high_m", value)).toBe("Source: ThinkHazard! v2.0, p. 30: a damaging flood depth. A 100-year flood depth at the plot above this is high");
    expect(riskThresholdDetails("conflict_window_months", register.parameters.conflict_window_months)).toBe(
      "This is a screening choice in this tool, not a published standard. Events over 24 months, whole months back from the latest event's day",
    );
    expect(riskThresholdDetails("flood_depth_high_m", { ...value, sources: ["jrc-flood-rp100@2016-11-22"] }))
      .toContain(`Source: ${riskSource("jrc-flood-rp100@2016-11-22")}. A 100-year flood depth`);
  });

  it("labels every framework as indicative and keeps its criteria and standards visible", () => {
    for (const fw of ["ifc", "wb", "afdb", "national"] as const) {
      const html = renderToStaticMarkup(<EnvironmentalScreen reg={register} fw={fw} setFw={() => undefined} />);
      expect(html).toContain("Indicative, not an approval.");
      expect(html).toContain("cannot rule it out");
      for (const s of register.screen.standards) expect(html).toContain(s.title);
      expect(html).not.toMatch(/<details|<summary/);
    }
  });

  it.each([
    ["the-register", /Lightning and fire/],
    ["environmental-and-social", /Country-specific environmental and social research with dated sources/],
    ["hazards-on-the-map", /Hazard comparisons.*summary/],
    ["mitigations", /ranked list of actions.*owner.*cost.*risk that remains/],
  ])("describes upcoming evidence in a single box on %s", (tab, details) => {
    const html = renderToStaticMarkup(<PlannedHere page="risks" tab={tab} />);
    expect(html.match(/data-testid="planned-here"/g)).toHaveLength(1);
    expect(html).toMatch(details);
    expect(html).not.toMatch(/data not yet available|more under What/);
  });

  it("uses returned geometry with a faint network and never fabricates a tree raster", () => {
    const empty: FC = { type: "FeatureCollection", features: [] };
    const layers = hazardLayers(register, { "block7/backbone": empty }, { flood: true, protected: true, tree: true, heritage: true });
    expect(layers.find((l) => l.id === "risk-tree")?.props.data).toBe(register.layers.tree_points);
    expect(layers.find((l) => l.id === "risk-flood")?.props.data).toBe(register.layers.flood);
    expect(layers[0].id).toBe("risk-network-backbone");
    expect(layers[0].props.getLineColor).toEqual([...LEVEL_COLOR.none, 90]);
    expect(hazardLayers(register, {}, { flood: false, protected: false, tree: false, heritage: false })).toEqual([]);
    expect(hazardLayers(null, {}, { flood: true, protected: true, tree: true, heritage: true })).toEqual([]);
  });

  it("opens each Risk tab with its sentence row and skips figures the register does not hold", () => {
    const opening = (tab: string, reg = register, framework: "ifc" | "wb" = "ifc") =>
      narrativeText("risks", tab, riskNarrativeValues(reg, tab, framework), null);
    expect(opening("the-register")?.shows).toContain("high-priority item");
    expect(opening("the-register", { ...register, rows: [] })?.shows).toBe("");
    expect(opening("environmental-and-social")?.shows).toContain(`category ${register.screen.frameworks.ifc.category} under the International Finance Corporation framework`);
    expect(opening("environmental-and-social", register, "wb")?.shows).toContain(`category ${register.screen.frameworks.wb.category} under the World Bank framework`);
    expect(opening("hazards-on-the-map")?.shows).toMatch(/^The map lays four kinds of hazard.*where a layer is blank\.$/);
    // the first action the register lists, by its standard
    expect(opening("mitigations")?.shows).toMatch(/^The plan proposes \d+ actions, starting with the action on [a-z]/);
    expect(opening("mitigations")?.change).toContain("press Run at the top");
  });

  it.each([
    [0, 0, "0 high-priority items and 0 items"],
    [1, 1, "1 high-priority item and 1 item"],
    [2, 3, "2 high-priority items and 3 items"],
  ])("inflects %i high and %i unassessed risks", (high, unassessed, phrase) => {
    const row = register.rows[0];
    const reg: RiskRegister = { ...register, rows: [
      { ...row, level: "field" },
      ...Array.from({ length: high }, (): RiskRow => ({ ...row, level: "high" })),
      ...Array.from({ length: unassessed }, (): RiskRow => ({ ...row, level: "not_assessed" })),
    ] };
    const opening = narrativeText("risks", "the-register", riskNarrativeValues(reg, "the-register", "ifc"), null);
    expect(opening?.shows).toContain(`${phrase} still needing evidence`);
  });

  it("uses only hazard layers with a returned safeguard on the mitigations map", () => {
    const reg: RiskRegister = {
      ...register,
      rows: register.rows.map((row) => ({ ...row, standards: row.id === "protected_area" ? ["PS4"] : [] })),
    };
    expect(hazardsForTab("mitigations", reg).map((hazard) => hazard.key)).toEqual(["protected"]);
    for (const tab of ["the-register", "hazards-on-the-map", "environmental-and-social"]) {
      expect(hazardsForTab(tab, reg).map((hazard) => hazard.key)).toEqual(["flood", "protected", "tree", "heritage"]);
    }
    expect(hazardsForTab("mitigations", { ...reg, screen: { ...reg.screen, mitigations: {} } })).toEqual([]);
  });

  it("holds thresholds for one run and preserves unrelated assumptions", () => {
    const changes = combine({ assumptions: { "block3.example": 7 } }, [thresholdChange("flood_depth_high_m", 0.8), thresholdChange("tree_share_medium", 0.2)]);
    expect(changes.assumptions).toEqual({ "block3.example": 7, "block10.flood_depth_high_m": 0.8, "block10.tree_share_medium": 0.2 });
    expect(register.parameters.flood_depth_high_m.value).toBe(0.5);
  });

  it("uses reader names without changing the returned source edition", () => {
    expect(riskSource("esa-worldcover@v200-2021")).toContain("v200-2021");
    expect(riskSource("esa-worldcover@v200-2021")).not.toContain("esa-worldcover");
    expect(riskWords("no desk source: always a field item")).not.toContain("spec");
    expect(riskWords("WDPA; Overture places; IBTrACS; UCDP")).not.toMatch(/WDPA|Overture places|IBTrACS|UCDP/);
    expect(riskWords("plot in WorldCover class 30")).toBe("plot in grassland on the global land-cover map");
    expect(riskWords("placeholder: see cyclone_medium_storms")).not.toContain("cyclone_medium_storms");
  });

  it("expands inline dataset names in both views' registers and their threshold notes", () => {
    const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const datasets = LEXICON.filter((r) => r.kind === "dataset");
    const names = datasets.flatMap((r) => [...r.internal, ...r.also]).sort((a, b) => b.length - a.length);
    const raw = new RegExp(`(?<![\\p{L}\\p{N}_&-])(?:${names.map(escape).join("|")})(?![\\p{L}\\p{N}_&-])`, "gu");
    const readers = new RegExp(datasets.map((r) => r.reader).sort((a, b) => b.length - a.length).map(escape).join("|"), "g");
    for (const reg of [register, ofRun<RiskRegister>("/risks?lens=investor")]) {
      for (const text of [...reg.rows.flatMap((r) => [r.evidence, r.field_check, r.threshold ?? "", ...r.affects]), ...Object.values(reg.parameters).map((p) => p.note ?? "")]) {
        const shown = riskWords(text).replace(readers, "");
        expect([...shown.matchAll(raw)].map((m) => m[0]), text).toEqual([]);
      }
    }
  });
});
