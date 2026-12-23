import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

const polygon: GeoJSON.Polygon = { type: "Polygon", coordinates: [[[0, 0], [0.001, 0], [0, 0.001], [0, 0]]] };
const line: GeoJSON.LineString = { type: "LineString", coordinates: [[0, 0], [0.001, 0.001]] };
let stored = new Map<string, string>();
let rows: Record<string, unknown>[] = [];
let refuse = false;
const requests: { method: string; path: string; body: Record<string, unknown> }[] = [];

beforeEach(() => {
  vi.resetModules();
  stored = new Map([["gisele.who", "field team"]]);
  rows = [];
  refuse = false;
  requests.length = 0;
  vi.stubGlobal("localStorage", { getItem: (k: string) => stored.get(k) ?? null, setItem: (k: string, v: string) => stored.set(k, v) });
  vi.stubGlobal("window", { setTimeout, clearTimeout, location: { origin: "http://gisele.test", href: "http://gisele.test/" }, prompt: vi.fn(() => "survey team") });
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url, "http://gisele.test").pathname;
    const method = init?.method ?? "GET";
    const body = JSON.parse(String(init?.body ?? "{}"));
    requests.push({ method, path, body });
    let answer: unknown;
    if (method === "GET") answer = { features: rows };
    else if (refuse) return new Response(JSON.stringify({ detail: [{ loc: ["body", "geometry"], msg: "reaches more than 1 km outside the site polygon" }] }), { status: 422 });
    else if (path.endsWith("/rerun")) answer = { run_id: "r_new" };
    else if (method === "POST") { const feature = { ...body, id: "f1", created: "2026-10-28T12:00:00Z" }; rows = [feature]; answer = { feature }; }
    else if (method === "PATCH") { rows = [{ ...rows[0], ...body }]; answer = { feature: rows[0] }; }
    else { rows = []; answer = { deleted: "f1" }; }
    return new Response(JSON.stringify(answer), { status: 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

describe("9.3.1, edits round trip", () => {
  for (const [kind, geometry, properties] of [
    ["building_added", polygon, { class: "residential", subtype: "house", households: 1 }],
    ["building_removed", polygon, { building_id: "b1" }],
    ["road", line, { road_class: "residential" }],
    ["land_class", polygon, { land_class: "no_go_grid" }],
    ["pv_area", polygon, {}],
  ] as const) it(`${kind}: POST, vertex PATCH, list and DELETE under the stored label`, async () => {
    const { TwinEdits, EditRows } = await import("./twinEdits");
    const edits = new TwinEdits("s1", () => undefined);
    await edits.load();
    await edits.save("draft", { kind, geometry, properties });
    expect(requests.filter((r) => r.method === "POST")).toEqual([{ method: "POST", path: "/api/sites/s1/features", body: { kind, geometry, properties, who: "field team" } }]);
    const html = renderToStaticMarkup(<EditRows edits={edits} />);
    expect(html).toContain(kind.replaceAll("_", " "));
    expect(html).toContain("field team");
    expect(html).toContain(new Date("2026-10-28T12:00:00Z").toLocaleString());
    const moved = structuredClone(geometry);
    if (moved.type === "Polygon") moved.coordinates[0][1][0] += 0.0001;
    else moved.coordinates[1][0] += 0.0001;
    await edits.save("f1", { kind, geometry: moved, properties });
    expect(requests.filter((r) => r.method === "PATCH")).toEqual([{ method: "PATCH", path: "/api/sites/s1/features/f1", body: { geometry: moved, properties, who: "field team" } }]);
    await edits.remove("f1");
    expect(edits.features).toEqual([]);
    expect(requests.filter((r) => r.method === "DELETE")).toHaveLength(1);
    expect(vi.mocked(fetch).mock.calls.every(([u]) => !String(u).includes("?who=") || String(u).includes("who=field+team"))).toBe(true);
    expect(window.prompt).not.toHaveBeenCalled();
  });

  it("keeps refused geometry unsaved and shows the API's field and message", async () => {
    const { TwinEdits, EditRows } = await import("./twinEdits");
    const edits = new TwinEdits("s1", () => undefined);
    refuse = true;
    await edits.save("draft", { kind: "pv_area", geometry: polygon, properties: {} });
    expect(edits.drafts.draft.geometry).toEqual(polygon);
    expect(edits.error).toContain("geometry: reaches more than 1 km");
    expect(renderToStaticMarkup(<EditRows edits={edits} />)).toContain("unsaved");
    refuse = false;
    await edits.save("draft", edits.drafts.draft);
    expect(Object.keys(edits.drafts)).toHaveLength(0);
    expect(edits.features).toHaveLength(1);
  });

  it("asks once on the first write and shares Field plan's key across sites", async () => {
    stored.clear();
    const { TwinEdits } = await import("./twinEdits");
    const edits = new TwinEdits("s1", () => undefined);
    await edits.load();
    expect(window.prompt).not.toHaveBeenCalled();
    await edits.save("a", { kind: "pv_area", geometry: polygon, properties: {} });
    await new TwinEdits("s2", () => undefined).save("b", { kind: "pv_area", geometry: polygon, properties: {} });
    expect(window.prompt).toHaveBeenCalledTimes(1);
    expect(window.prompt).toHaveBeenCalledWith("How should we label your edits? (at most 64 characters)");
    expect(stored.get("gisele.who")).toBe("survey team");
  });

  it("discards a refused vertex change without deleting the saved feature", async () => {
    const { TwinEdits } = await import("./twinEdits");
    const edits = new TwinEdits("s1", () => undefined);
    await edits.save("draft", { kind: "pv_area", geometry: polygon, properties: {} });
    const moved = structuredClone(polygon);
    moved.coordinates[0][1][0] += 0.0001;
    refuse = true;
    await edits.save("f1", { kind: "pv_area", geometry: moved, properties: {} });
    expect(edits.shapes[0].geometry).toEqual(moved);
    edits.discard("f1");
    expect(edits.features).toHaveLength(1);
    expect(edits.shapes[0].geometry).toEqual(polygon);
    expect(edits.drafts).toEqual({});
    expect(requests.filter((r) => r.method === "DELETE")).toEqual([]);
  });

  it("does not write when the label is cancelled or exceeds 64 characters", async () => {
    stored.clear();
    const { TwinEdits } = await import("./twinEdits");
    for (const label of [null, " ", "x".repeat(65)]) {
      vi.mocked(window.prompt).mockReturnValue(label);
      const edits = new TwinEdits("s1", () => undefined);
      await edits.save("a", { kind: "pv_area", geometry: polygon, properties: {} });
      expect(edits.drafts.a).toBeDefined();
    }
    expect(requests).toEqual([]);
  });
});

describe("9.3.2, run with my edits", () => {
  it("holds the edits for the top bar's one run under the label, never fresh; an empty list gives a reason", async () => {
    const { TwinEdits, twinChange } = await import("./twinEdits");
    const edits = new TwinEdits("s1", () => undefined);
    expect(twinChange(edits)).toBeNull();
    expect(edits.runReason).toContain("Add an edit");
    await edits.save("draft", { kind: "pv_area", geometry: polygon, properties: {} });
    const c = twinChange(edits)!;
    expect(c.who).toBe("field team");
    expect(c.keys).toEqual(["run.features"]);
    // what POST /edits/rerun did to the run's parameters (derived_params, no field return)
    expect(c.apply({})).toEqual({ fresh: false, field_of: null });
    expect(c.label).toBe("Your 1 edit to the twin");
  });
});

describe("the review's fixes", () => {
  it("keeps each refused shape's own message when another shape saves after it", async () => {
    const { TwinEdits, EditRows } = await import("./twinEdits");
    const edits = new TwinEdits("s1", () => undefined);
    refuse = true;
    await edits.save("a", { kind: "pv_area", geometry: polygon, properties: {} });
    refuse = false;
    await edits.save("b", { kind: "road", geometry: line, properties: { road_class: "track" } });
    expect(edits.error).toBe("");
    expect(Object.keys(edits.drafts)).toEqual(["a"]);
    expect(edits.errors.a).toContain("geometry: reaches more than 1 km");
    expect(edits.errors.b).toBeUndefined();
    const html = renderToStaticMarkup(<EditRows edits={edits} />);
    expect(html).toContain('data-testid="draft-error"');
    expect(html).toContain("geometry: reaches more than 1 km");
    edits.discard("a");
    expect(edits.errors).toEqual({});
  });

  it("asks again for a stored label the edits API would refuse (over 64 characters)", async () => {
    stored.set("gisele.who", "x".repeat(65));
    const { TwinEdits } = await import("./twinEdits");
    const edits = new TwinEdits("s1", () => undefined);
    await edits.save("a", { kind: "pv_area", geometry: polygon, properties: {} });
    expect(window.prompt).toHaveBeenCalledTimes(1);
    expect(requests.find((r) => r.method === "POST")?.body.who).toBe("survey team");
    expect(stored.get("gisele.who")).toBe("survey team");
  });
});
