// Mini-grids near a site on the map and the pages: rings coloured by status, existing filled, under
// development half-filled, planned hollow, potential hollow and faint; every source in the legend
// with its date and tag; the sentence after the verdict, amber when a service area overlaps the
// site.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import {
  MINIGRID_CHIP,
  MINIGRID_STATUSES,
  minigridChip,
  minigridLayers,
  minigridsSupported,
  MinigridLegend,
  MinigridNotice,
  minigridLayerProps,
  ringStyle,
  withMinigridRows,
} from "./minigrids";

const fc = {
  type: "FeatureCollection",
  features: [
    { type: "Feature", geometry: { type: "Point", coordinates: [34.775, -23.06] }, properties: { id: "a", name: "Vila Nova", status: "existing", source: "s", source_date: "2026-10-20", tag: "measured" } },
    { type: "Feature", geometry: { type: "Point", coordinates: [34.73, -23.36] }, properties: { id: "b", name: "Mavume", status: "planned", source: "s", source_date: "2026-10-20", tag: "proxy" } },
  ],
};

describe("the mini-grid rings", () => {
  it("fill by status: existing full, under development half, planned and potential hollow", () => {
    expect(MINIGRID_STATUSES).toEqual(["existing", "under_development", "planned", "potential"]);
    const [e, u, p, q] = MINIGRID_STATUSES.map((s) => ringStyle(s));
    expect(e.filled && u.filled).toBe(true);
    expect(e.fillAlpha).toBeGreaterThan(u.fillAlpha);
    expect(u.fillAlpha).toBeGreaterThan(0);
    expect(p.filled || q.filled).toBe(false);
    expect(q.lineAlpha).toBeLessThan(p.lineAlpha); // potential is faint
  });

  it("draws stroked rings on the site map from the endpoint's layer", () => {
    const props = minigridLayerProps(fc);
    expect(props.id).toBe("minigrids");
    expect(props.stroked).toBe(true);
    expect(props.data).toHaveLength(2);
    const [existing, planned] = props.data;
    expect(props.getFillColor(existing)[3]).toBe(ringStyle("existing").fillAlpha);
    expect(props.getFillColor(planned)[3]).toBe(0);
    expect(props.getPosition(existing)).toEqual([34.775, -23.06]);
  });
});

describe("the mini-grids on the pages", () => {
  it("names every source with its date and tag in the legend", () => {
    const html = renderToStaticMarkup(
      <MinigridLegend
        sources={[
          { source: "kplc-existing-minigrids-2017", source_date: "2017", licence: "CC0-1.0", link: "x", tag: "measured", features: 22 },
          { source: "nreca-kosap-proposed-minigrids-2017", source_date: "2017", licence: "CC0-1.0", link: "y", tag: "proxy", features: 118 },
        ]}
      />,
    );
    for (const text of ["Existing mini-grid", "Under development", "Planned", "Potential site"])
      expect(html).toContain(text);
    expect(html).toContain("kplc-existing-minigrids-2017");
    expect(html).toContain("nreca-kosap-proposed-minigrids-2017");
    expect(html).toContain("2017");
    expect(html).toContain("measured");
    expect(html).toContain("proxy");
  });

  it("puts the sentence after the verdict, amber when a service area overlaps", () => {
    const sentence = "An existing mini-grid, Vila Nova (s, 2026-10-20), is 3.6 km from this site: check.";
    const near = renderToStaticMarkup(<MinigridNotice sentence={sentence} overlap={false} />);
    expect(near).toContain(sentence);
    expect(near).toContain('data-testid="minigrid-notice"');
    expect(near).not.toContain("warn");
    const over = renderToStaticMarkup(<MinigridNotice sentence={sentence} overlap={true} />);
    expect(over).toContain("warn");
    expect(renderToStaticMarkup(<MinigridNotice sentence={null} overlap={null} />)).toBe("");
  });

  it("puts the rows in place of block 1's two placeholders", () => {
    const row = (key: string) => ({ key, section: "3.1 Grid and plan", label: key, value: { value: null, status: "not_yet_computed" } });
    const sheet = [row("grid.mapped.edge_km"), row("grid.minigrid.existing_km"), row("grid.minigrid.planned_km")];
    const rows = [row("grid.minigrid.existing.edge_km"), row("grid.minigrid.count_within")];
    expect(withMinigridRows(sheet, rows).map((r) => r.key)).toEqual([
      "grid.mapped.edge_km",
      "grid.minigrid.existing.edge_km",
      "grid.minigrid.count_within",
    ]);
    expect(withMinigridRows(sheet, null)).toEqual(sheet);
  });
});

describe("the map's switch for the rings", () => {
  const mini = {
    available: true, note: null, near_km: 10, count_within: 1, overlap: null, sentence: null,
    rows: [], layer: fc, sources: [],
  };

  it("is named on the Context page's map layers", () => {
    expect(MINIGRID_CHIP).toBe("existing mini-grids");
  });

  it("draws no ring until it is switched on, then the endpoint's layer", () => {
    expect(minigridLayers(mini, false)).toEqual([]);
    const [layer] = minigridLayers(mini, true);
    expect(layer.id).toBe("minigrids");
    expect(layer.data).toHaveLength(2);
  });

  it("draws nothing for a country with no list, and says why on the disabled switch", () => {
    expect(minigridLayers(null, true)).toEqual([]);
    const off = minigridChip(null);
    expect(off.disabled).toBe(true);
    expect(off.title).toContain("Kenya");
    expect(minigridChip(mini).disabled).toBe(false);
  });

  it("shows the switch only where the server serves mini-grids", () => {
    expect(minigridsSupported({ minigrids: true })).toBe(true);
    expect(minigridsSupported({})).toBe(false);
    expect(minigridsSupported({ minigrids: false })).toBe(false);
  });
});
