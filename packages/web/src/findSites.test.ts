import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  candidatesView,
  clearPick,
  COMMUNITY_NOTE,
  copySettings,
  defaultSettings,
  EDGE_OUTLINES,
  estimateLine,
  handOff,
  km,
  parsedValue,
  passLine,
  peekPick,
  proposesPick,
  removedLines,
  share,
  shownValue,
  sourceWords,
  STUDY_PICKS,
  studyPicks,
  takePick,
  unitLabel,
  type FindAnswer,
  type FindRow,
  type FindConfig,
  type ScreenInfo,
  PRODUCTIVE_PARTS,
  floodCredit,
  scoreText,
} from "./findSites";
import { defaultWidthOf, tabsOf } from "./pagedefs";
import { ALSO_ON, PLANNED } from "./content/planned";

const screen = (key: string, unit: string | null, kind: ScreenInfo["kind"] = "min"): ScreenInfo => ({
  key,
  label: key === "mv" ? "Distance from the nearest medium-voltage line" : "Outside flood zones",
  kind,
  unit,
  on: true,
  value: unit ? 5 : 0.5,
  value2: null,
  param: null,
  param2: null,
});

const cfg: FindConfig = {
  version: "find-sites/1",
  screens: [screen("mv", "km"), screen("flood", null, "max")],
  terms: [
    { key: "access", label: "Access to a town and a road", weight: 1 },
    { key: "growth", label: "Growth", weight: 1 },
  ],
  presets: [],
  wealth: { note: "", tension: "", terms: "" },
  unserved_parts: [],
  countries: [],
};

const answer = (passed: number, removed: Record<string, number>, unit: FindAnswer["unit"] = "outlines"): FindAnswer => ({
  iso3: "MOZ",
  unit,
  unit_words: "",
  version: "find-sites/1",
  region: { admin1: "Niassa", admin2: "Lago", name: "Lago", count: 1712 },
  passed,
  removed,
  near_line: 0,
  settings: defaultSettings(cfg),
  rows: [],
  notes: [],
  sources: [],
});

describe("Find sites", () => {
  it("starts from the config's defaults and copies settings deeply", () => {
    const s = defaultSettings(cfg);
    expect(s.screens.mv).toEqual({ on: true, value: 5, value2: null });
    expect(s.weights).toEqual({ access: 1, growth: 1 });
    const c = copySettings(s);
    c.screens.mv.value = 9;
    expect(s.screens.mv.value).toBe(5);
  });

  it("shows a share as a percentage and reads it back", () => {
    const flood = cfg.screens[1];
    expect(shownValue(flood, 0.5)).toBe("50");
    expect(parsedValue(flood, "25")).toBe(0.25);
    expect(parsedValue(cfg.screens[0], "7.5")).toBe(7.5);
    expect(parsedValue(cfg.screens[0], "")).toBeNull();
    expect(parsedValue(cfg.screens[0], "abc")).toBeNull();
  });

  it("says what passed and what each screen removed", () => {
    const a = answer(312, { mv: 900, flood: 0 });
    expect(passLine(a)).toBe("312 of 1,712 settlements in Lago pass.");
    expect(passLine(answer(40, {}, "communities-500m"))).toBe("40 of 1,712 communities in Lago pass.");
    expect(removedLines(a, cfg.screens)).toEqual(["Distance from the nearest medium-voltage line: 900 fail"]);
  });

  it("names each distance's source in plain words", () => {
    expect(sourceWords("gridfinder")).toBe("predicted line (gridfinder)");
    expect(sourceWords("osm")).toBe("mapped line (OpenStreetMap)");
    expect(sourceWords(null)).toBe("no reading");
    expect(km(12.34)).toBe("12.3 km");
    expect(share(0.004)).toBe("under 1%");
    expect(share(0)).toBe("none");
  });

  it("states an estimate as one, and says when there is none", () => {
    expect(estimateLine(null)).toBeNull();
    expect(estimateLine({ dre_id: "x", status: "unavailable", area_km2: 0.2, note: "" })).toMatch(/No estimate yet/);
    const line = estimateLine({ dre_id: "x", status: "estimate", minutes: 3, samples: 2, area_km2: 0.2, basis: "the median of 2 recent studies" });
    expect(line).toBe("About 3 minutes of compute: the median of 2 recent studies.");
  });

  it("hands a pick to Site once", () => {
    handOff({ dreId: "kv3", name: "Alpha", lon: 35, lat: -15, estimate: null });
    expect(takePick()?.dreId).toBe("kv3");
    expect(takePick()).toBeNull();
  });

  it("proposes a picked settlement's outline once, and never a community's or while combining", () => {
    const one = { dreId: "kv1", name: "Alpha", lon: 35, lat: -15, estimate: null };
    const community = { ...one, members: [{ id: "kv1", name: "Alpha" }, { id: "kv2", name: "Beta" }] };
    expect(proposesPick(one, false, false)).toBe(true);
    // once: a cancelled proposal does not come back when the map moves
    expect(proposesPick(one, true, false)).toBe(false);
    // never beside the combine step, where its one-outline button would start the wrong study
    expect(proposesPick(one, false, true)).toBe(false);
    expect(proposesPick(community, false, false)).toBe(false);
    expect(proposesPick(null, false, false)).toBe(false);
    // and Site draws no proposal while combining
    const src = readFileSync(join(__dirname, "pages", "Site.tsx"), "utf8");
    expect(src).toMatch(/\{proposal && !combining && \(/);
    expect(src).toMatch(/proposesPick\(pick, pickProposed\.current, combiningLive\.current\)/);
  });

  it("lets Site read the pick twice while it first renders, then clears it", () => {
    const p = { dreId: "kv4", name: "Beta", lon: 35, lat: -15, estimate: null };
    handOff(p);
    // React's development mode renders a new page twice: both reads see the pick
    expect(peekPick()?.dreId).toBe("kv4");
    expect(peekPick()?.dreId).toBe("kv4");
    clearPick(p);
    expect(peekPick()).toBeNull();
    // a newer pick is never cleared by an older one's page
    const q = { ...p, dreId: "kv5" };
    handOff(q);
    clearPick(p);
    expect(peekPick()?.dreId).toBe("kv5");
    clearPick(q);
  });

  it("wraps its presets on a phone and keeps each filter's words beside its box", () => {
    const src = readFileSync(join(__dirname, "pages", "PortfolioFindSites.tsx"), "utf8");
    expect(src).toMatch(/<div className="seg wraps" role="group" aria-label="presets">/);
    expect(src).toMatch(/<div className="seg wraps" role="group" aria-label="merge outlines">/);
    expect(src).toMatch(/<label className="row filter-label"/);
    const css = readFileSync(join(__dirname, "styles.css"), "utf8");
    expect(css).toMatch(/\.seg\.wraps \{[^}]*flex-wrap: wrap/);
    expect(css).toMatch(/\.row\.filter-label \{[^}]*flex-wrap: nowrap/);
  });

  it("sends the map to the candidates, and back after an open study's site draws it away", () => {
    const at = (lon: number, lat: number, rank: number) =>
      ({ rank, lon, lat, dre_id: `kv${rank}`, members: 1, member_ids: [`kv${rank}`], member_names: [""] }) as unknown as FindRow;
    const a: FindAnswer = { ...answer(3, {}, "communities-500m"), rows: [at(35, -14, 1), at(36, -13, 2), at(35.5, -13.5, 3)] };
    const v = candidatesView(a, "");
    expect(v?.bounds).toEqual([35, -14, 36, -13]);
    expect(v?.maxZoom).toBe(11); // the answer's region is a district
    // a study's site opening changes the key, so the map goes back to the candidates
    expect(candidatesView(a, "s_1")?.key).not.toBe(v?.key);
    // a new filter keeps the key: the map stays where the reader left it
    expect(candidatesView({ ...a, passed: 1, rows: a.rows.slice(0, 2) }, "")?.key).toBe(v?.key);
    // the unit is in the key; a lone candidate is a point; none, no move
    expect(candidatesView({ ...a, unit: "outlines" }, "")?.key).not.toBe(v?.key);
    expect(candidatesView({ ...a, rows: [at(35, -14, 1)] }, "")).toMatchObject({ lon: 35, lat: -14, zoom: 11 });
    expect(candidatesView({ ...a, rows: [] }, "")).toBeNull();
    expect(candidatesView(null, "")).toBeNull();
  });

  it("names the merge switch plainly and says what merging does", () => {
    expect(unitLabel({ key: "communities-500m", words: "", merge_m: 500, rows: 2 })).toBe("Merge within 500\u00a0m");
    expect(unitLabel({ key: "communities-1000m", words: "", merge_m: 1000, rows: 2 })).toBe("Merge within 1,000\u00a0m");
    expect(unitLabel({ key: "outlines", words: "", merge_m: null, rows: 3 })).toBe("Don't merge");
    expect(COMMUNITY_NOTE).toMatch(/several outlines/);
    expect(COMMUNITY_NOTE).toMatch(/all its outlines as one study/);
    expect(COMMUNITY_NOTE).not.toMatch(/—/);
  });

  it("hands a community to Site as one study, or its largest outline when it has too many", () => {
    const row = (n: number): FindRow => ({
      rank: 1,
      dre_id: "kv0",
      members: n,
      member_ids: Array.from({ length: n }, (_, i) => `kv${i}`),
      member_names: Array.from({ length: n }, (_, i) => (i === 1 ? "" : `Place ${i}`)),
      name: "Place 0",
      admin1: null,
      admin2: null,
      admin3: null,
      lon: 35,
      lat: -15,
      score: 50,
      terms: {},
      wealth_pct: null,
      rwi: null,
      values: {},
      sources: {},
      radiance_year: null,
      reasons: [],
    });
    expect(studyPicks(row(1))).toEqual({ members: [], note: null });
    const three = studyPicks(row(3));
    expect(three.note).toBeNull();
    expect(three.members).toEqual([
      { id: "kv0", name: "Place 0" },
      { id: "kv1", name: "Settlement kv1" },
      { id: "kv2", name: "Place 2" },
    ]);
    expect(studyPicks(row(STUDY_PICKS)).members).toHaveLength(STUDY_PICKS);
    const many = studyPicks(row(STUDY_PICKS + 5));
    expect(many.members).toEqual([]);
    expect(many.note).toBe(`This community has ${STUDY_PICKS + 5} outlines, more than the ${STUDY_PICKS} a study can combine, so Site opens on its largest outline.`);
    handOff({ dreId: "kv0", name: "Place 0", lon: 35, lat: -15, estimate: null, members: three.members, note: null });
    expect(takePick()?.members).toHaveLength(3);
  });

  it("opens on Home too, the same section, at Narrow as every tab, with Home's studies off its map", () => {
    const tab = tabsOf("home").find((t) => t.slug === "find-sites");
    expect(tab).toMatchObject({ title: "Find sites", dot: "live" });
    expect(tab?.boxOnly).not.toBe(true);
    expect(defaultWidthOf("home", "find-sites")).toBe("narrow");
    // Home still opens on its studies
    expect(tabsOf("home")[0].slug).toBe("studies");
    const src = readFileSync(join(__dirname, "pages", "Home.tsx"), "utf8");
    expect(src).toMatch(/on\("find-sites"\) && <FindSitesSection study=\{study\} go=\{go\} setMap=\{setMap\} \/>/);
    expect(src).toMatch(/usePageMap\(on\("find-sites"\) \? NO_MAP : setMap/);
  });

  it("opens Find sites at Narrow, as every tab", () => {
    expect(defaultWidthOf("portfolio", "find-sites")).toBe("narrow");
  });

  it("fills Portfolio's Explorer slot as a live tab, and the planned boxes follow it", () => {
    const tab = tabsOf("portfolio").find((t) => t.slug === "find-sites");
    expect(tab).toMatchObject({ title: "Find sites", dot: "live" });
    expect(tab?.boxOnly).not.toBe(true);
    expect(tabsOf("portfolio").some((t) => t.slug === "explorer")).toBe(false);
    expect(ALSO_ON.portfolio).toBe("find-sites");
    for (const b of PLANNED.filter((x) => x.page === "portfolio")) {
      for (const t of b.tabs) expect(tabsOf("portfolio").some((x) => x.slug === t), `${b.id} ${t}`).toBe(true);
    }
  });

  it("says how a score is computed, names the productive-use parts and the flood credit", () => {
    expect(scoreText(97.4)).toBe("score 97 of 100, the weighted mean of the percentiles within the region");
    expect(scoreText(null)).toBe("score n/a");
    expect(PRODUCTIVE_PARTS).toBe(
      "Productive use potential: cropland near year-round water, travel time to a town of 50,000, and economic mass within 25 km.",
    );
    expect(floodCredit([{ dataset: "jrc-flood-rp100", version: "v", licence: "L", attribution: "JRC credit" }])).toBe("JRC credit");
    expect(floodCredit([])).toBeNull();
    expect(floodCredit(undefined)).toBeNull();
    const src = readFileSync(join(__dirname, "pages", "PortfolioFindSites.tsx"), "utf8");
    expect(src).toContain("Wealth percentile, within the region");
    expect(src).toContain("scoreText(r.score)");
    expect(src).toContain("PRODUCTIVE_PARTS");
  });

  it("speaks plainly: no internal names, no em dashes, the wealth tension stated", () => {
    const src = readFileSync(join(__dirname, "pages", "PortfolioFindSites.tsx"), "utf8");
    // the strings a reader sees: JSX text and quoted strings, not the comments
    const shown = src
      .split("\n")
      .filter((l) => !l.trim().startsWith("//"))
      .join("\n");
    expect(shown).not.toMatch(/—/);
    expect(shown).toMatch(/cfg\.wealth\.tension/);
    expect(shown).toMatch(/doesn't rank or filter/);
    expect(shown).toMatch(/data-testid="find-sites-edge-outlines"/);
  });

  it("says that some cities show as small edge outlines, kept out by the grid distance", () => {
    expect(EDGE_OUTLINES).toMatch(/small outlines at their edge/);
    expect(EDGE_OUTLINES).toMatch(/low night light/);
    expect(EDGE_OUTLINES).toMatch(/distance-to-grid filters keep them out of “Likely unserved”/);
    expect(EDGE_OUTLINES).not.toMatch(/—/);
  });
});
