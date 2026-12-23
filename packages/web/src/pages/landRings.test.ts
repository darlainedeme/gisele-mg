// Land cover's places to look and its Sankey's flows

import { describe, expect, it, vi } from "vitest";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { ofRun } from "../fixtures/example";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { LandChangeView, landEveryPlace, landFlows, landUseSeries, landWheres, type LandChange, type LandUse } from "./landChange";

const lu: LandUse = {
  available: true,
  note: null,
  years: [2017, 2024],
  polygon: { "2017": { rangeland: 0.9, "built area": 0.1 }, "2024": { rangeland: 0.85, "built area": 0.15 } },
  ring: { "2017": { rangeland: 1 }, "2024": { rangeland: 1 } },
  rings: {
    "0 to 2 km": { "2017": { rangeland: 1 }, "2024": { rangeland: 0.98, trees: 0.02 } },
    "2 to 5 km": { "2017": { trees: 0.5, rangeland: 0.5 }, "2024": { trees: 0.4, rangeland: 0.6 } },
  },
  transitions: {
    first_year: 2017,
    last_year: 2024,
    polygon: [{ from: "rangeland", to: "rangeland", area_ha: 100 }, { from: "rangeland", to: "built area", area_ha: 0.2 }],
    rings: { "2 to 5 km": [{ from: "trees", to: "rangeland", area_ha: 30 }] },
  },
  dataset: { id: "io", version: "v02" },
  attribution: "",
};

describe("land cover around the site", () => {
  it("offers the outline and each stored ring, the 2 km ring alone for older runs", () => {
    expect(landWheres(lu).map((w) => w.label)).toEqual(["Inside the outline", "0 to 2 km", "2 to 5 km"]);
    expect(landWheres({ ...lu, rings: undefined }).map((w) => w.key)).toEqual(["polygon", "ring"]);
  });

  it("reads each place's yearly shares and its flows", () => {
    expect(landUseSeries(lu, "2 to 5 km").map((x) => x.label)).toEqual(["trees", "rangeland"]);
    expect(landUseSeries(lu, "polygon").find((x) => x.label === "built area")?.points.map((p) => p.value)).toEqual([0.1, 0.15]);
    expect(landFlows(lu, "polygon")).toEqual([
      { from: "rangeland", to: "rangeland", value: 100 },
      { from: "rangeland", to: "built area", value: 0.2 },
    ]);
    expect(landFlows(lu, "2 to 5 km")).toEqual([{ from: "trees", to: "rangeland", value: 30 }]);
    expect(landFlows(lu, "5 to 10 km")).toEqual([]);
  });
});

describe("every distance in one view", () => {
  it("gives each place its first and last year, outline first, with the classes worth a bar", () => {
    const v = landEveryPlace(lu);
    expect(v?.first).toBe(2017);
    expect(v?.last).toBe(2024);
    expect(v?.rows.map((r) => r.label)).toEqual(["Inside the outline", "0 to 2 km", "2 to 5 km"]);
    // in the palette's order, each reaching half a per cent somewhere
    expect(v?.classes).toEqual(["trees", "built area", "rangeland"]);
    expect(v?.rows[2].last).toEqual({ trees: 0.4, rangeland: 0.6 });
    expect(landEveryPlace({ ...lu, available: false })).toBeNull();
  });

  it("draws every ring in one chart, keeps the Sankey and its choice of place", () => {
    const body = ofRun<LandChange>("/land-change");
    const html = renderToStaticMarkup(createElement(LandChangeView, { body, part: "use" }));
    expect(html).toContain('data-testid="land-every-place"');
    expect(html).toContain("Land use at every distance, 2017 and 2024");
    for (const place of ["Inside the outline", "0 to 2 km", "2 to 5 km", "5 to 10 km"]) expect(html).toContain(place);
    expect(html).toContain('data-testid="land-where"');
    expect(html).toContain('data-testid="land-sankey"');
    // an older run, its outline and the 2 km ring alone, keeps the yearly lines
    const older = { ...body, land_use: { ...body.land_use, rings: undefined, transitions: undefined } } as LandChange;
    expect(renderToStaticMarkup(createElement(LandChangeView, { body: older, part: "use" }))).not.toContain("land-every-place");
  });
});
