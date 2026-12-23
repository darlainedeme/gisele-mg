import { describe, expect, it, vi } from "vitest";
import { FEW, blankFew, cellsOf, demandCells, hatch, heatShare, mostlyFew, topKwh, type DemandCell } from "./demandCells";
import { ofRun } from "../fixtures/example";
import { heatColor, heatNote, heatTooltip } from "./demandHeat";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ Legend: () => null, usePageMap: () => null }));

// the demand step's download on the example, as `gisele.api.downloads.step_download` makes it: one
// row per building, and the 100 m squares beside them
const ROWS = ofRun<{ bundles: { central: { buildings_cells: { cell_m: number; cells: DemandCell[] } } } }>("/download/block3");
const SQUARES = ROWS.bundles.central.buildings_cells;
// the release view (version 2) holds the squares alone, with none marked
const VILLAGE = {
  download_version: 2,
  bundles: { central: { buildings: { cell_m: SQUARES.cell_m, cells: SQUARES.cells.map(({ few_buildings: _marked, ...c }) => c) } } },
};

// a second, denser site: 30 squares of 4 to 9 customer buildings beside 4 squares of 1 and 2
const dense = (k: number) => (k < 30 ? 4 + (k % 6) : 1 + (k % 2));
const TOWN = {
  bundles: { central: { buildings: { cell_m: 100, cells: Array.from({ length: 34 }, (_, k) => ({ cell: [k, 0], bounds: [k, 0, k + 1, 1], rows: dense(k), kwh_day: dense(k) * 0.4, peak_kw: 0.1, households: dense(k) })) } } },
};

const sq = (rows: number, kwh = rows * 0.3, k = 0): DemandCell => ({ cell: [k, 0], bounds: [k, 0, k + 1, 1], rows, kwh_day: kwh, households: rows });

// Demand, The day and the year: the heat map draws the download's squares
describe("The heat map's squares", () => {
  it("reads the download's 100 m squares of a bundle's customer buildings", () => {
    const m = cellsOf(VILLAGE, "central");
    expect(m?.cellM).toBe(100);
    expect(m?.cells).toHaveLength(199);
    expect(m?.cells.reduce((a, c) => a + (c.rows ?? 0), 0)).toBe(265);
    // the download as it stands (version 2) marks no square: the rule is applied here
    expect(m?.marked).toBe(false);
    expect(cellsOf(VILLAGE, "no such bundle")).toBeNull();
    expect(cellsOf(null, "central")).toBeNull();
  });

  it("shows no figures for a square of fewer than 3 customer buildings", () => {
    const d = demandCells(VILLAGE, "central");
    expect(d?.few).toBe(183);
    const few = d?.cells.filter((c) => c.few) ?? [];
    expect(few.map((c) => [c.rows, c.kwh_day, c.peak_kw, c.households])).toEqual(few.map(() => [null, null, null, null]));
    for (const c of d?.cells.filter((x) => !x.few) ?? []) expect(c.rows).toBeGreaterThanOrEqual(FEW);
    // the squares blanked hold 216 buildings together, so no guard is needed
    const raw = cellsOf(VILLAGE, "central")?.cells ?? [];
    expect(raw.filter((c) => (c.rows ?? 0) < FEW).reduce((a, c) => a + (c.rows ?? 0), 0)).toBe(216);
    expect(d?.cells.some((c) => c.why === "held")).toBe(false);
  });

  it("blanks the smallest shown squares too where the blanked ones hold fewer than 3", () => {
    // one square of 1 building blanked: alone it could be had from a total less the rest
    expect(blankFew([sq(1, 0.3, 0), sq(5, 1.5, 1), sq(4, 1.2, 2), sq(10, 3, 3)], false)).toEqual(["few", null, "held", null]);
    // two of 1 and the smallest shown of 3: blanked until the set holds 3 or more
    expect(blankFew([sq(1, 0.3, 0), sq(1, 0.3, 1), sq(3, 1, 2), sq(3, 1, 3)], false)).toEqual(["few", "few", "held", null]);
    // nothing blanked, nothing to subtract
    expect(blankFew([sq(3), sq(8)], false)).toEqual([null, null]);
    // blanked squares holding 3 or more need no more
    expect(blankFew([sq(2), sq(2), sq(9)], false)).toEqual(["few", "few", null]);
  });

  it("reads the server's own marks as they are once it applies the rule", () => {
    const marked: DemandCell[] = [
      { cell: [0, 0], bounds: [0, 0, 1, 1], few_buildings: true },
      { cell: [1, 0], bounds: [1, 0, 2, 1], rows: 4, kwh_day: 2 },
    ];
    expect(blankFew(marked, true)).toEqual(["few", null]);
    const d = demandCells({ download_version: 3, bundles: { central: { buildings: { cell_m: 100, cells: marked } } } }, "central");
    expect(d?.cells.map((c) => c.few)).toEqual([true, false]);
    expect(d?.cells[0].rows).toBeNull();
  });

  it("reads the same squares beside the rows until the release, none hatched", () => {
    // the granular view: one row per building as stored, and the release view's squares beside
    // them, each marked as showing its figures
    const rows = [{ building_id: "b1", kwh_day: 0.3 }];
    const m = cellsOf(ROWS, "central");
    expect(m?.cells).toHaveLength(199);
    expect(m?.marked).toBe(true);
    const d = demandCells(ROWS, "central");
    expect(d?.few).toBe(0);
    expect(d?.cells.every((c) => !c.few && c.rows !== null)).toBe(true);
    expect(d?.cells.reduce((a, c) => a + (c.rows ?? 0), 0)).toBe(265);
    // rows with no squares beside them draw nothing
    expect(cellsOf({ bundles: { central: { buildings: rows } } }, "central")).toBeNull();
  });

  it("says so where most squares show nothing, or gives the server's note on 500 m squares", () => {
    const village = demandCells(VILLAGE, "central");
    expect(village?.cells).toHaveLength(199);
    expect(village && mostlyFew(village)).toBe(true);
    expect(village && heatNote(village)).toBe("Most of this site's 100 m squares hold fewer than 3 customer buildings, so most show no figures.");
    const town = demandCells(TOWN, "central");
    expect(town?.few).toBe(4);
    expect(town && mostlyFew(town)).toBe(false);
    expect(town && heatNote(town)).toBeNull();
    const served = demandCells(
      { download_version: 3, bundles: { central: { buildings: { cell_m: 500, map_note: "Shown on 500 m squares.", cells: [{ ...sq(9), few_buildings: false }] } } } },
      "central",
    );
    expect(served?.cellM).toBe(500);
    expect(served && heatNote(served)).toBe("Shown on 500 m squares.");
  });

  it("colours a square by its kWh a day on a square-root ramp, top at the busiest square shown", () => {
    const d = demandCells(VILLAGE, "central");
    const top = d ? topKwh(d) : 0;
    expect(top).toBeGreaterThan(0);
    expect(top).toBe(Math.max(...(d?.cells.filter((c) => !c.few).map((c) => c.kwh_day ?? 0) ?? [])));
    expect(heatShare(top, top)).toBe(1);
    expect(heatShare(top / 4, top)).toBeCloseTo(0.5, 9);
    expect(heatShare(0, top)).toBe(0);
    expect(heatColor(0)).toEqual([222, 235, 247]);
    expect(heatColor(0.5)).toEqual([66, 146, 198]);
    expect(heatColor(1)).toEqual([8, 48, 107]);
  });

  it("hatches a few square with four strokes inside it", () => {
    const strokes = hatch([10, 20, 11, 21]);
    expect(strokes).toHaveLength(4);
    for (const s of strokes) for (const [x, y] of s) {
      expect(x).toBeGreaterThanOrEqual(10);
      expect(x).toBeLessThanOrEqual(11);
      expect(y).toBeGreaterThanOrEqual(20);
      expect(y).toBeLessThanOrEqual(21);
    }
  });

  it("scales every square by one factor so that all of them add up to the design year's use a day", () => {
    const raw = cellsOf(VILLAGE, "central")?.cells ?? [];
    const rawTotal = raw.reduce((a, c) => a + (c.kwh_day ?? 0), 0);
    expect(rawTotal).toBeCloseTo(67.79, 1);
    const design = { year: 6, kwhDay: 43_292 / 365 };
    const d = demandCells(VILLAGE, "central", design);
    expect(d?.designYear).toBe(6);
    const factor = design.kwhDay / rawTotal;
    // a shown square is its own figure times the factor; the hatched ones still show nothing
    raw.forEach((c, k) => {
      const drawn = d?.cells[k];
      if (drawn?.few) expect(drawn.kwh_day).toBeNull();
      else expect(drawn?.kwh_day).toBeCloseTo((c.kwh_day ?? 0) * factor, 9);
    });
    // all squares, the hatched ones at their own figures scaled, add up to the design year
    const shown = d?.cells.reduce((a, c) => a + (c.kwh_day ?? 0), 0) ?? 0;
    const hidden = raw.filter((_, k) => d?.cells[k].few).reduce((a, c) => a + (c.kwh_day ?? 0), 0) * factor;
    expect(shown + hidden).toBeCloseTo(design.kwhDay, 6);
    // with no design year, the squares keep their own figures
    expect(demandCells(VILLAGE, "central")?.designYear).toBeNull();
  });

  it("tells the pointer a square's figures, or why it has none", () => {
    const d = demandCells({ bundles: { central: { buildings: { cell_m: 100, cells: [sq(1, 0.4, 0), sq(4, 1.25, 1), sq(12, 3.5, 2)] } } } }, "central");
    const [few, held, shown] = d?.cells ?? [];
    expect(heatTooltip(few, 100)).toBe("Fewer than 3 customer buildings in this 100 m square: no figures shown");
    expect(heatTooltip(held, 100)).toContain("held back with the squares of fewer than 3 customer buildings");
    expect(heatTooltip(shown, 100, 6)).toBe("12 customer buildings, 12 households · 3.5 kWh a day in the design year");
    expect(heatTooltip(shown, 100, null)).toBe("12 customer buildings, 12 households · 3.5 kWh a day at the household decision");
    expect(heatTooltip(undefined, 100)).toBeNull();
  });
});
