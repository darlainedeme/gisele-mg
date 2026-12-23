// PV layout on the map: the fitted plots, fences, panel tables and lines the PV job stored, drawn
// from the answer the tab reads.
import { describe, expect, it, vi } from "vitest";
import layout from "./fixtures/pv-layout.json";
import type { PvSiting } from "./pvLayout";
import { PANEL_PX, moduleOf, panelsZoom, pvBounds, pvDrawable, pvDrawn, pvLayoutLayers, pvLayoutLegend, pvLayoutTip, pvPanels, tablePanels, tablesOf, wholeTables } from "./pvLayoutMap";

vi.mock("./api", () => ({ api: {} }));

const pv = layout as unknown as PvSiting;
// the centre of the load, where every line ends
const LOAD = [34.73, -23.06];

describe("the PV layout on the map", () => {
  it("draws each fitted plot's outline, fence, tables, power house, track and line, in rank order", () => {
    const d = pvDrawn(pv);
    expect(d.map((x) => x.candidate.candidate_id)).toEqual(["Pexample1", "Pexample2", "Pexample3"]);
    for (const x of d) {
      expect(x.outline?.geometry.type).toBe("Polygon");
      const roles = x.layout.map((f) => f.properties?.role);
      expect(new Set(roles)).toEqual(new Set(["access_track", "enclosure", "pv_table", "power_house"]));
      expect(roles.filter((r) => r === "pv_table")).toHaveLength(6);
      // straight from the power house to the centre of the load, as the job priced it
      const line = x.line!.geometry as GeoJSON.LineString;
      expect(line.coordinates[0]).toEqual((x.candidate as unknown as { power_house: GeoJSON.Point }).power_house.coordinates);
      expect(line.coordinates[1]).toEqual(LOAD);
    }
    expect(d.map((x) => x.line?.properties?.voltage)).toEqual(["LV", "MV", "MV"]);
    expect(pvLayoutLayers(d).map((l) => l.id)).toEqual(["pv-plots", "pv-layout", "pv-lines", "pv-ranks"]);
  });

  it("follows a line's mapped route where the job routed it round water", () => {
    const route = { type: "LineString", coordinates: [[34.731, -23.058], [34.7305, -23.059], LOAD] };
    const c = structuredClone(layout.candidates[0]) as unknown as Record<string, unknown> & { cost: { connection: Record<string, unknown> } };
    c.cost.connection = { ...c.cost.connection, route: "lv_routed", route_line: route };
    const [x] = pvDrawn({ ...pv, candidates: [c as never] });
    expect(x.line?.geometry).toEqual(route);
  });

  it("keys only what it draws, and draws nothing for a result without geometry", () => {
    const keys = pvLayoutLegend(pvDrawn(pv)).map(([label]) => label);
    expect(keys).toEqual([
      "the 1st plot, built here",
      "the fallback plots",
      "fence",
      "panel tables",
      "power house",
      "access track",
      "LV line to the centre of the load",
      "MV line to the centre of the load",
    ]);
    const bare = { status: "complete", candidates: [{ ...layout.candidates[0], polygon: undefined, layout: undefined, power_house: undefined }] };
    const d = pvDrawn(bare as unknown as PvSiting);
    expect(pvDrawable(d)).toBe(false);
    expect(pvLayoutLayers(d)).toEqual([]);
    expect(pvLayoutLegend(d)).toEqual([]);
    expect(pvDrawn(null)).toEqual([]);
  });

  it("names each thing on hover in the page's own words", () => {
    const d = pvDrawn(pv);
    expect(pvLayoutTip(d, "pv-plots", { rank: 0 })).toBe("1st plot, built here: 132 kWp fitted for 125, USD 18,425");
    expect(pvLayoutTip(d, "pv-layout", { rank: 1, role: "enclosure" })).toMatch(/^2nd plot, fallback if the 1st fails its field check: fence of \d[\d,]* m round \d[\d,]* m²$/);
    expect(pvLayoutTip(d, "pv-layout", { rank: 2, role: "pv_table" })).toBe("3rd plot, second fallback: panel table");
    expect(pvLayoutTip(d, "pv-lines", { rank: 0 })).toBe("1st plot, built here: LV, 420 m to the centre of the load");
    expect(pvLayoutTip(d, "plots", { rank: 0 })).toBeNull();
  });

  it("opens the map on the three plots and their lines", () => {
    const b = pvBounds(pvDrawn(pv))!;
    expect(b[0]).toBeLessThan(b[2]);
    expect(b[1]).toBeLessThan(b[3]);
    // the centre of the load is inside the view
    expect(LOAD[0]).toBeGreaterThanOrEqual(b[0]);
    expect(LOAD[1]).toBeLessThanOrEqual(b[3]);
    expect(pvBounds([])).toBeNull();
  });
});

// The job places whole tables of 40 panels, 22 kWp, narrower only on
// narrow land, so a 7.6 kWp system draws a 22 kWp table
const table = (modules: number, kwp: number) => ({
  type: "Feature",
  geometry: { type: "Polygon", coordinates: [[[0, 0], [0.0002, 0], [0.0002, 0.00004], [0, 0.00004], [0, 0]]] },
  properties: { role: "pv_table", module_count: modules, power_kwp: kwp, columns: modules / 2, portrait_rows: 2 },
});
const withTables = (fitted: number, target: number, tables: ReturnType<typeof table>[]) => {
  const c = structuredClone(layout.candidates[0]) as unknown as Record<string, unknown> & { layout: { features: unknown[] } };
  c.fitted_kwp = fitted;
  c.target_kwp = target;
  c.layout = { ...c.layout, features: [...c.layout.features.filter((f) => (f as { properties: { role: string } }).properties.role !== "pv_table"), ...tables] };
  return { ...pv, candidates: [c as never] } as PvSiting;
};

describe("whole tables", () => {
  it("names the tables a plot holds from the stored layout", () => {
    const one = withTables(22, 7.641, [table(40, 22)]);
    expect(tablesOf(one.candidates![0])).toEqual({ tables: 1, panels: 40, kwp: 22 });
    // a narrow plot's table is narrower
    expect(tablesOf(withTables(11, 7.641, [table(20, 11)]).candidates![0])).toEqual({ tables: 1, panels: 20, kwp: 11 });
    expect(tablesOf(pv.candidates![0])).toEqual({ tables: 6, panels: 40, kwp: 22 });
    // a table without its panel counts names nothing
    expect(tablesOf(withTables(22, 7.641, [{ ...table(40, 22), properties: { role: "pv_table" } } as never]).candidates![0])).toBeNull();
  });

  it("says in the plot's Panels cell why it draws well over the system, and nothing within table rounding", () => {
    expect(wholeTables(withTables(22, 7.641, [table(40, 22)]).candidates![0])).toEqual({
      cell: "one whole table of 40",
      why: "Panels go in whole tables, none part-filled. This plot's one table holds 40 panels (22 kWp), so it draws 22 kWp for a 7.6 kWp system. The run sizes and costs its panels at 7.6 kWp; the plot's fence and site works are priced for the tables drawn.",
    });
    // a narrow plot: one table of 20
    const narrow = wholeTables(withTables(11, 7.641, [table(20, 11)]).candidates![0]);
    expect(narrow?.cell).toBe("one whole table of 20");
    expect(narrow?.why).toMatch(/^Panels go in whole tables, none part-filled\. This plot's one table holds 20 panels \(11 kWp\), so it draws 11 kWp/);
    // two tables, well over: "2 whole tables"
    expect(wholeTables(withTables(44, 30, [table(40, 22), table(40, 22)]).candidates![0])).toEqual({
      cell: "2 whole tables of 40",
      why: "Panels go in whole tables, none part-filled. This plot's 2 tables hold up to 40 panels (22 kWp) each, so it draws 44 kWp for a 30 kWp system. The run sizes and costs its panels at 30 kWp; the plot's fence and site works are priced for the tables drawn.",
    });
    expect(wholeTables(withTables(132, 125, Array.from({ length: 6 }, () => table(40, 22))).candidates![0])).toBeNull();
    expect(wholeTables(undefined)).toBeNull();
  });

  it("names a table's panels and kWp on hover", () => {
    const d = pvDrawn(withTables(22, 7.641, [table(40, 22)]));
    expect(pvLayoutTip(d, "pv-layout", { rank: 0, role: "pv_table", module_count: 40, power_kwp: 22 })).toBe(
      "1st plot, built here: panel table of 40 panels, 22 kWp",
    );
  });
});

const metres = (a: number[], b: number[]) =>
  Math.hypot((b[0] - a[0]) * Math.cos((a[1] * Math.PI) / 180) * 111_320, (b[1] - a[1]) * 110_574);

describe("each panel at close zoom", () => {
  it("reads the run's module from the layout's own parameters, tagged as they are", () => {
    expect(moduleOf(pv.candidates![0])).toEqual({ width_m: 1.134, length_m: 2.278, kwp: 0.55, gap_m: 0.02, placeholder: true });
    const bare = { ...pv.candidates![0], layout_provenance: undefined } as never;
    expect(moduleOf(bare)).toEqual({ width_m: null, length_m: null, kwp: null, gap_m: 0, placeholder: false });
  });

  it("cuts every table into its stored columns and rows, each panel the module's size on the ground", () => {
    const d = pvDrawn(pv);
    const panels = pvPanels(d);
    // three plots of six tables of 2 x 20
    expect(panels).toHaveLength(3 * 6 * 40);
    const first = panels.filter((f) => f.properties?.rank === 0 && f.properties?.table === 1);
    expect(first).toHaveLength(40);
    expect(first.map((f) => f.properties?.row)).toEqual([...Array(20).fill(1), ...Array(20).fill(2)]);
    const ring = (first[0].geometry as GeoJSON.Polygon).coordinates[0];
    // 1134 mm along the row; up the slope 2278 mm shortened by the table's tilt, as stored
    expect(metres(ring[0], ring[1])).toBeCloseTo(1.134, 2);
    const t = d[0].layout.find((f) => f.properties?.role === "pv_table")!;
    expect(metres(ring[0], ring[3])).toBeCloseTo((Number(t.properties?.depth_m) * 2.278) / (2 * 2.278 + 0.02), 2);
    // the 40 panels and their gaps fill the table: the last one ends at the table's far corner
    const tr = (t.geometry as GeoJSON.Polygon).coordinates[0];
    const last = (first[39].geometry as GeoJSON.Polygon).coordinates[0];
    expect(metres(last[2], tr[2])).toBeLessThan(0.01);
    expect(first[0].properties).toMatchObject({ role: "pv_panel", rank: 0, table: 1, tables: 6, kwp: 0.55 });
  });

  it("draws the panels from where one is a few pixels wide, between the tables and the lines", () => {
    const d = pvDrawn(pv);
    const panels = pvPanels(d);
    const z = panelsZoom(d, panels)!;
    // 4 px for 1134 mm at 23.1 degrees south, MapLibre's 512-pixel tiles: about zoom 18
    const mpp = (40_075_016.686 * Math.cos((23.06 * Math.PI) / 180)) / (512 * 2 ** z);
    expect(1.134 / mpp).toBeCloseTo(PANEL_PX, 1);
    expect(z).toBeGreaterThan(17.8);
    expect(z).toBeLessThan(18.1);
    const off = pvLayoutLayers(d, panels, false);
    expect(off.map((l) => l.id)).toEqual(["pv-plots", "pv-layout", "pv-panels", "pv-lines", "pv-ranks"]);
    expect(off[2].props.visible).toBe(false);
    expect(pvLayoutLayers(d, panels, true)[2].props.visible).toBe(true);
    // no panels passed, the layers as before
    expect(pvLayoutLayers(d).map((l) => l.id)).toEqual(["pv-plots", "pv-layout", "pv-lines", "pv-ranks"]);
    expect(panelsZoom(d, [])).toBeNull();
  });

  it("names a panel's table, size and rating on hover, and its placeholder tag", () => {
    const d = pvDrawn(pv);
    expect(pvLayoutTip(d, "pv-panels", { rank: 0, role: "pv_panel", table: 3, tables: 6, kwp: 0.55 })).toBe(
      "1st plot, built here: a panel of table 3 of 6, 1134 mm by 2278 mm, 550 Wp (the run's module, a placeholder: D)",
    );
    // a layout that names no module: equal shares, and the rating from its table's power
    const bare = { ...pv, candidates: pv.candidates!.map((c) => ({ ...c, layout_provenance: undefined })) } as PvSiting;
    const db = pvDrawn(bare);
    const panels = pvPanels(db);
    expect(panels).toHaveLength(720);
    expect(panels[0].properties?.kwp).toBeCloseTo(0.55, 6);
    expect(pvLayoutTip(db, "pv-panels", panels[0].properties ?? undefined)).toBe("1st plot, built here: a panel of table 1 of 6, 550 Wp");
  });

  it("cuts a narrowed table into its own columns, and nothing from a table it cannot read", () => {
    const m = moduleOf(pv.candidates![0]);
    // A narrow plot: one table of 2 x 10 (11.68 m by 4.45 m at the equator)
    const narrow = {
      type: "Feature" as const,
      geometry: { type: "Polygon" as const, coordinates: [[[0, 0], [0.00010492, 0], [0.00010492, 0.0000402], [0, 0.0000402], [0, 0]]] },
      properties: { role: "pv_table", columns: 10, portrait_rows: 2, width_m: 11.68, depth_m: 4.446 },
    };
    expect(tablePanels(narrow, m)).toHaveLength(20);
    // no columns or rows, a ring that is not a box, or a width the outline does not have
    expect(tablePanels({ ...narrow, properties: { role: "pv_table" } }, m)).toEqual([]);
    const skew = structuredClone(narrow);
    skew.geometry.coordinates[0][2] = [0.0002, 0.0001];
    expect(tablePanels(skew, m)).toEqual([]);
    expect(tablePanels({ ...narrow, properties: { ...narrow.properties, width_m: 30 } }, m)).toEqual([]);
  });
});
