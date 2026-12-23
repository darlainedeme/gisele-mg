// G3: every productive activity the run assumes will start, in one table, with the map drawing the
// same year's placements and the same counts.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { ofRun } from "../fixtures/example";
import type { FC } from "../types";
import { ActivitiesTable, activitiesStory, bySector, cardWords, colourKeys, mapCounts, yearPlacements, type ActivitiesAnswer } from "./productiveActivities";

vi.mock("../api", () => ({ api: {} }));

const a = ofRun<ActivitiesAnswer>("/productive/activities");
const record = ofRun<Record<string, unknown>>("/productive");
const loads = ofRun<FC>("/layers/block4/loads");

describe("every activity the run assumes will start", () => {
  it("counts year 5's users by where they come from, adding up to the total", () => {
    expect(a.year).toBe(5);
    expect(a.total).toEqual({ count: 37, kwh_year: 17992.8 });
    expect(Object.fromEntries(Object.entries(a.by_origin).map(([o, v]) => [o, v!.count]))).toEqual({ found: 6, screen: 4, plan: 13, households: 14 });
    expect(a.rows.reduce((s, r) => s + (r.count ?? 0), 0)).toBe(37);
  });

  it("draws on the map the year's placements, the table's counts without the household businesses", () => {
    const fc = yearPlacements(a, record, loads);
    expect(fc.features).toHaveLength(23);
    const byOrigin = new Map<string, number>();
    for (const f of fc.features) byOrigin.set(String(f.properties?.origin), (byOrigin.get(String(f.properties?.origin)) ?? 0) + 1);
    expect(Object.fromEntries(byOrigin)).toEqual({ found: 6, plan: 13, screen: 4 });
    // each activity as many times as the table counts it
    for (const r of a.rows.filter((x) => x.origin !== "households")) {
      expect(fc.features.filter((f) => f.properties?.activity === r.activity && f.properties?.origin === r.origin)).toHaveLength(r.count ?? 0);
    }
  });

  it("colours by where each comes from until the answer names the sector, then by the sector", () => {
    // an answer from before the sectors
    const without = { ...a, rows: a.rows.map((r) => ({ ...r, sector: null })) } as ActivitiesAnswer;
    expect(bySector(without)).toBe(false);
    expect(colourKeys(without).map((k) => k.words)).toEqual(["Found on the map", "Placed by the resource screen", "Placed from the household density"]);
    expect(Object.fromEntries(mapCounts(yearPlacements(without, record, loads)))).toEqual({ found: 6, screen: 4, plan: 13 });
    expect(renderToStaticMarkup(<ActivitiesTable a={without} />)).not.toContain("<th>Type</th>");
    // with them, the legend and the table's Type column match
    expect(bySector(a)).toBe(true);
    const counts = mapCounts(yearPlacements(a, record, loads));
    expect([...counts.values()].reduce((s, n) => s + n, 0)).toBe(23);
    expect(Object.fromEntries(counts)).toEqual({ "trade and services": 6, hospitality: 1, manufacturing: 10, "livestock and dairy": 2, "agro-processing": 4 });
    expect(renderToStaticMarkup(<ActivitiesTable a={a} />)).toContain("<th>Type</th>");
  });

  it("puts the card's count beside the table's, and says so in words", () => {
    const carpentry = a.rows.find((r) => r.origin === "plan" && r.activity === "carpentry")!;
    expect(cardWords(carpentry)).toBe("the same, 9");
    expect(cardWords({ ...carpentry, card: { in_run: 8, year: 5 } })).toBe("the card says 8");
    expect(cardWords(a.rows.find((r) => r.origin === "households")!)).toBe("counted, not costed one by one");
    const html = renderToStaticMarkup(<ActivitiesTable a={a} />);
    expect(html.match(/<tr data-origin=/g)).toHaveLength(a.rows.length);
    expect(html).toContain("All of them, year 5");
    expect(html).not.toMatch(/block\s*4|v2:|population:|business_cases/);
  });

  it("says the finding in one sentence", () => {
    expect(activitiesStory(a, 23)).toBe(
      "In year 5, the run counts 37 productive users: 6 found on the map, 4 placed by the resource screen, 13 placed from the household density and 14 counted from households, using 17,993 kWh. The map draws the 23 placed or found; household businesses are counted, not placed on a building.",
    );
  });
});
