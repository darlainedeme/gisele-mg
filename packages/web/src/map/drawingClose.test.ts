import { describe, expect, it, vi } from "vitest";

// Terra Draw's own default closes a shape on a click within 40 px; the tool before it closed only
// within 10 px of the first point, and a 10 m house at zoom 18 is narrower than 40 px.
const made: { name: string; options: Record<string, unknown> }[] = [];
vi.mock("terra-draw", () => {
  const mode = (name: string) => class { constructor(options: Record<string, unknown> = {}) { made.push({ name, options }); } };
  return {
    TerraDraw: class { on() {} start() {} stop() {} },
    TerraDrawPolygonMode: mode("polygon"),
    TerraDrawPointMode: mode("point"),
    TerraDrawLineStringMode: mode("linestring"),
    TerraDrawSelectMode: mode("select"),
  };
});
vi.mock("terra-draw-maplibre-gl-adapter", () => ({ TerraDrawMapLibreGLAdapter: class {} }));

describe("closing a drawn shape", () => {
  it("closes polygons and lines within 10 px, as before Terra Draw", async () => {
    const { createDrawing, CLOSE_PX } = await import("./drawing");
    const map = { on: vi.fn(), off: vi.fn(), getCanvas: vi.fn() };
    createDrawing(map as never, () => ({}));
    expect(CLOSE_PX).toBe(10);
    expect(made.find((m) => m.name === "polygon")?.options.pointerDistance).toBe(10);
    expect(made.find((m) => m.name === "linestring")?.options.pointerDistance).toBe(10);
  });
});
