// The Results map's Export: what the image's legend, header and file name say, and where the scene
// is cut, from the run's own figures.
import { describe, expect, it } from "vitest";
import { exportFileName, exportLegend, groupSlices, headerLines, homeCellColour, sceneCrop, wrapWords, type ExportSpec, type HomeCell } from "./exportImage";

const cells: HomeCell[] = [
  { bounds: [0, 0, 1, 1], households: 12, few: false },
  { bounds: [1, 0, 2, 1], households: 3, few: false },
  { bounds: [2, 0, 3, 1], households: null, few: true },
];

describe("the exported image", () => {
  it("shades a square by its homes against the fullest, and a few square grey with no figure", () => {
    expect(homeCellColour(cells[0], cells)).toEqual([158, 116, 52, 220]);
    expect(homeCellColour(cells[1], cells)).toEqual([234, 214, 170, 200]);
    expect(homeCellColour(cells[2], cells)).toEqual([200, 200, 196, 170]);
  });

  it("says in its legend that homes show only as counts in 100 m squares", () => {
    const rows = exportLegend(cells);
    expect(rows[0].label).toBe("homes, counted in 100 m squares (15 in squares with 3 or more); darker holds more");
    expect(rows[1].label).toBe("a square with fewer than 3 homes shows no count");
    expect(rows.map((r) => r.kind)).toEqual(["square", "square", "square", "square", "square", "line", "line"]);
  });

  it("names the run, the view and the day, and the file after the site, the run and the lens", () => {
    const spec = { view: "Planner's view, the central case", runId: "r_1", date: "2026-11-23" } as ExportSpec;
    expect(headerLines(spec)).toEqual(["Planner's view, the central case", "Run r_1", "Made on 2026-11-23"]);
    expect(exportFileName("Riverbend (North)", "r_1", "planner")).toBe("riverbend-north-r_1-planner-3d.png");
    expect(exportFileName("", "r_1", "investor")).toBe("site-r_1-investor-3d.png");
  });

  it("keeps the scene left of the floating panel, or all of it where the panel is elsewhere", () => {
    expect(sceneCrop(2000, 1000, 1400)).toEqual([0, 0, 1400, 1000]);
    expect(sceneCrop(2000, 1000, null)).toEqual([0, 0, 2000, 1000]);
    expect(sceneCrop(2000, 1000, 300)).toEqual([0, 0, 2000, 1000]);
  });

  it("breaks text into lines no wider than the panel", () => {
    expect(wrapWords("one two three four", 9, (t) => t.length)).toEqual(["one two", "three", "four"]);
  });
});

describe("the image's energy key", () => {
  it("groups the run's slices by kind of user, the largest first", () => {
    expect(
      groupSlices([
        { name: "households", kwh: 83274 },
        { name: "productive/bakery", kwh: 3312 },
        { name: "productive/feed mill", kwh: 8317 },
        { name: "public/school", kwh: 2190 },
        { name: "safety margin", kwh: 0 },
        { name: "network losses", kwh: 15559 },
      ]),
    ).toEqual([
      { name: "homes", kwh: 83274 },
      { name: "network losses", kwh: 15559 },
      { name: "businesses", kwh: 11629 },
      { name: "public facilities", kwh: 2190 },
    ]);
  });
});
