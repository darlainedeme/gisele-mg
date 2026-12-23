import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { twinLayers, TwinLegend, LAND_COLORS } from "./twinLayers";
import type { TwinFeature } from "../twinEdits";
import { OI } from "../pages/legends";

describe("9.3.2, the run's immutable edit snapshot", () => {
  it("draws every kind and all five land classes with stable palette colours", () => {
    const features = ["building_added", "building_removed", "road", "pv_area", ...Object.keys(LAND_COLORS).map(() => "land_class")].map((kind, n) => ({
      id: `f${n}`, kind, geometry: kind === "road" ? { type: "LineString", coordinates: [[0, 0], [1, 1]] } : { type: "Polygon", coordinates: [[[0, 0], [1, 0], [0, 1], [0, 0]]] },
      properties: kind === "land_class" ? { land_class: Object.keys(LAND_COLORS)[n - 4] } : {},
    })) as TwinFeature[];
    const original = JSON.stringify(features);
    const layers = twinLayers(features);
    expect(layers).toHaveLength(9);
    expect(layers.every((l) => l.id.startsWith("twin-edit-"))).toBe(true);
    expect(layers.find((l) => l.id === "twin-edit-f1")!.props).toMatchObject({ filled: true, getFillColor: [...OI.grey, 150] });
    expect(new Set(Object.values(LAND_COLORS).map(String)).size).toBe(5);
    const html = renderToStaticMarkup(<TwinLegend features={features} deleted />);
    for (const word of ["building added", "building removed", "road", "land class", "PV area", "user layer deleted"]) expect(html).toContain(word);
    expect(html.match(/land class/g)).toHaveLength(1);
    expect(JSON.stringify(features)).toBe(original);
    expect(twinLayers([])).toEqual([]);
  });
});

describe("the review's fixes", () => {
  const shape = (id: string, kind: string, land?: string): TwinFeature => ({
    id, kind, geometry: kind === "road" ? { type: "LineString", coordinates: [[0, 0], [1, 1]] } : { type: "Polygon", coordinates: [[[0, 0], [1, 0], [0, 1], [0, 0]]] },
    properties: land ? { land_class: land } : {},
  }) as TwinFeature;
  const all = [shape("b", "building_added"), shape("r", "building_removed"), shape("road", "road"), shape("pv", "pv_area"), ...Object.keys(LAND_COLORS).map((k) => shape(k, "land_class", k))];

  it("gives the nine kinds nine different colours", () => {
    const colours = twinLayers(all).map((l) => String((l.props as { getLineColor: number[] }).getLineColor.slice(0, 3)));
    expect(new Set(colours).size).toBe(9);
  });

  it("dashes an unsaved shape in its own colour, and fades a snapshot shape no longer live", () => {
    const [draft, faint, live] = twinLayers([shape("d", "land_class", "no_go_grid"), shape("old", "pv_area"), shape("now", "pv_area")], ["d"], ["old"]);
    const p = (l: typeof draft) => l.props as unknown as { getLineColor: number[]; getDashArray?: number[]; extensions?: unknown[] };
    expect(p(draft).getLineColor).toEqual([...OI.vermillion, 255]);
    expect(p(draft).getDashArray).toEqual([4, 3]);
    expect(p(draft).extensions).toHaveLength(1);
    expect(p(faint).getLineColor).toEqual([...OI.blue, 110]);
    expect(p(live).getLineColor).toEqual([...OI.blue, 255]);
    expect(p(live).extensions ?? []).toHaveLength(0);
    const html = renderToStaticMarkup(<TwinLegend features={all} unsaved faded />);
    expect(html).toContain("Dashed outline: unsaved");
    expect(html).toContain("Faint: in the open run, not in your live edits");
    expect(html).not.toContain("Red outline");
  });
});
