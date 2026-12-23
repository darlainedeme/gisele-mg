// Summary now hands the map the study's outline, the layer every other page draws first, with a
// hint saying what it is.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { PageProps } from "../App";
import type { Study } from "../study";

const drawn: { layers: { id: string }[]; hint: string | null }[] = [];
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p, REPORT_WAIT_MS: 1 }));
vi.mock("../map/MapView", () => ({ siteLayer: (g: unknown, id = "site") => (g ? [{ id }] : []) }));
vi.mock("./maps", () => ({
  usePageMap: (_set: unknown, layers: { id: string }[], hint: string | null) => drawn.push({ layers, hint }),
  Legend: () => null,
}));
const { SummaryPage } = await import("./Summary");

const studyOf = (site: unknown): Study =>
  ({
    runId: "r",
    lens: "planner",
    lenses: ["planner", "investor"],
    blocks: {},
    swapped: false,
    blockRun: {},
    site,
    status: { run: { status: "done" }, blocks: [] },
    lensView: () => ({ blocks: {}, unswapped: {}, swapped: false }),
  }) as unknown as Study;
const render = (s: Study) => renderToStaticMarkup(<SummaryPage {...({ study: s, bundle: "central", setMap: vi.fn() } as unknown as PageProps)} />);

describe("Summary's map", () => {
  it("draws the study's outline, with a hint saying what it is", () => {
    drawn.length = 0;
    render(studyOf({ geometry: { type: "Polygon", coordinates: [[[0, 0], [1, 0], [1, 1], [0, 0]]] } }));
    expect(drawn.at(-1)?.layers.map((l) => l.id)).toEqual(["site"]);
    expect(drawn.at(-1)?.hint).toBe("The study's outline: the area every figure on this page covers.");
  });

  it("draws nothing, and says nothing, before the site has loaded", () => {
    drawn.length = 0;
    render(studyOf(null));
    expect(drawn.at(-1)).toEqual({ layers: [], hint: null });
  });
});
