import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { PageMap, PageProps } from "../App";
import { deliverGeometry } from "../map/drawing";

const hooks = vi.hoisted(() => ({ index: 0, overrides: new Map<number, unknown>(), setters: [] as ReturnType<typeof vi.fn>[] }));
vi.mock("react", async () => {
  const actual = await vi.importActual<typeof import("react")>("react");
  return { ...actual,
    useState: (initial: unknown) => {
      const i = hooks.index++;
      const set = vi.fn(); hooks.setters[i] = set;
      return [hooks.overrides.has(i) ? hooks.overrides.get(i) : typeof initial === "function" ? initial() : initial, set];
    },
    useMemo: (f: () => unknown) => f(),
    useRef: (current: unknown) => ({ current }),
    useEffect: (f: () => unknown) => f(),
    // a context's value as given, for the hooks that read one (narrativeExtra.tsx)
    useContext: (c: { _currentValue: unknown }) => c._currentValue,
  };
});
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [], circlePreview: () => [] }));
import { SitePage } from "./Site";
import { ResourcePage } from "./Resource";
import { ProductiveV2Page } from "./ProductiveV2";

beforeEach(() => {
  hooks.index = 0; hooks.overrides.clear(); hooks.setters.length = 0;
  vi.stubGlobal("window", { addEventListener: vi.fn(), removeEventListener: vi.fn() });
});

afterEach(() => vi.unstubAllGlobals());

function props() {
  const setMap = vi.fn();
  const createSite = vi.fn();
  const rerun = vi.fn();
  const stage = vi.fn();
  const p = { study: { runId: "r_drawing", site: null, blocks: {}, blockRun: {}, layers: {}, status: null, createSite, rerun, stage, pending: [] }, config: {}, setMap, go: vi.fn(), tab: "", bundle: "central" } as unknown as PageProps;
  return { p, setMap, createSite, rerun, stage };
}

describe("the existing drawing pages keep their callers' GeoJSON", () => {
  it("Site hands Terra Draw's Polygon to createSite without changing coordinates, with the study's name", () => {
    const { p, setMap, createSite } = props();
    hooks.overrides.set(0, "draw");
    // the second state is the study's name, required
    hooks.overrides.set(1, "Drawn site");
    SitePage(p);
    const map = setMap.mock.calls.at(-1)![0] as PageMap;
    expect(map.drawMode).toBe("polygon");
    const geometry: GeoJSON.Polygon = { type: "Polygon", coordinates: [[[35, -15], [35.001, -15], [35, -15.001], [35, -15]]] };
    deliverGeometry(map, geometry);
    expect(createSite).toHaveBeenCalledWith({ mode: "draw", geometry, name: "Drawn site", as_of_year: null });
  });
  it("Site holds a Polygon drawn without a name: no study starts until it is named", () => {
    const { p, setMap, createSite } = props();
    hooks.overrides.set(0, "draw");
    SitePage(p);
    const map = setMap.mock.calls.at(-1)![0] as PageMap;
    const geometry: GeoJSON.Polygon = { type: "Polygon", coordinates: [[[35, -15], [35.001, -15], [35, -15.001], [35, -15]]] };
    deliverGeometry(map, geometry);
    expect(createSite).not.toHaveBeenCalled();
    // the held site keeps the outline as drawn (the fifth state: tool, name, typed, suggested, held)
    expect(hooks.setters[4]).toHaveBeenCalledWith({ req: { mode: "draw", geometry, name: null, as_of_year: null } });
  });
  it("Resource hands Terra Draw's Point to the root_point move, held for the run", () => {
    const { p, setMap, stage } = props();
    hooks.overrides.set(0, true);
    // the move is drawn only on the sub-page that shows the plots
    ResourcePage({ ...p, tab: "power-house-and-plots" });
    const map = setMap.mock.calls.at(-1)![0] as PageMap;
    expect(map.drawMode).toBe("point");
    const geometry: GeoJSON.Point = { type: "Point", coordinates: [35, -15] };
    deliverGeometry(map, geometry);
    const held = stage.mock.calls.at(-1)![0] as { id: string; apply: () => unknown };
    expect(held.id).toBe("resource.power_house");
    expect(held.apply()).toEqual({ root_point: geometry.coordinates, plot_rank: null });
  });
  it("Productive hands Terra Draw's Point to a pin with the same lon and lat", () => {
    const { p, setMap } = props();
    hooks.overrides.set(3, true);
    ProductiveV2Page({ ...p, sub: 1 });
    const map = setMap.mock.calls.at(-1)![0] as PageMap;
    expect(map.drawMode).toBe("point");
    const geometry: GeoJSON.Point = { type: "Point", coordinates: [35, -15] };
    deliverGeometry(map, geometry);
    expect(hooks.setters[1]).toHaveBeenCalledWith([expect.objectContaining({ lon: geometry.coordinates[0], lat: geometry.coordinates[1], kind: "hammer_mill" })]);
  });
});
