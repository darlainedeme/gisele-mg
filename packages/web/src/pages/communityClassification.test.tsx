import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { PageProps } from "../App";
import type { Twin, Value } from "../types";
import { CommunityPage } from "./Community";

vi.mock("../api", () => ({ api: {} }));

function saved<T extends number | string>(value: T, unit: string | null = null): Value<T> {
  return { value, unit, status: "computed", tag: "default", note: null, sources: [], band: null };
}

const noRoof: Value = { ...saved(""), value: null, status: "not_yet_computed", tag: null };

function renderByType(roof: Value, parameters: Twin["parameters"] = {}) {
  const twin: Twin = {
    site_id: "site",
    aoi_hash: "site",
    summary: {
      buildings: saved(1),
      households: saved(1),
      persons: saved(4),
      lit_share: saved(0),
      served_buildings: saved(0),
      sections: saved(1),
      roof_material: roof,
      by_class: { residential: 1 },
      by_subtype: { "residential/house": 1 },
    },
    audit: { "size:small": 1 },
    overrides_applied: 0,
    parameters,
  };
  const study = { runId: "run", blocks: { block2: twin }, layers: {} } as PageProps["study"];
  const config = {} as PageProps["config"];
  return renderToStaticMarkup(
    <CommunityPage study={study} config={config} bundle="central" go={() => undefined} setMap={() => undefined} tab="buildings-by-type" />,
  );
}

describe("Community, Buildings by type", () => {
  it("explains classification in the default part even without saved thresholds", () => {
    const html = renderByType(noRoof);
    expect(html).toContain(
      "A tag from Overture or OpenStreetMap always takes priority over size, shape and position. " +
        "When there is no tag, those rules decide the building&#x27;s type. Your edits are applied last. " +
        "The imagery classifier for roofs and buildings of uncertain type needs a satellite key.",
    );
    expect(html).not.toContain("Small footprints start at");
  });

  it("names the size, shape and position thresholds from the run", () => {
    const html = renderByType(noRoof, {
      size_min_m2: saved(16, "m2"),
      size_medium_m2: saved(125, "m2"),
      size_large_m2: saved(205, "m2"),
      strip_elongation: saved(3),
      roadside_m: { ...saved(32, "m"), note: "distance to a main road" },
    });
    const text = html.replace(/<[^>]*>/g, "");
    expect(text).toContain("Small footprints start at 16 m²");
    expect(text).toContain("Medium footprints start at 125 m²");
    expect(text).toContain("Large footprints start at 205 m²");
    expect(text).toMatch(/footprints at least 3.* times as long as they are wide/);
    expect(text).toMatch(/buildings within 32 m.* of a main road/);
    expect(html).not.toMatch(/size_min_m2|strip_elongation|roadside_m|\u2014/);
  });

  it("shows the stored roof material in By type", () => {
    const html = renderByType(saved("metal sheets"));
    expect(html.replace(/<[^>]*>/g, "")).toContain("Roof material: metal sheets");
    expect(html).not.toContain("not classified in this run");
  });

  it("gives one plain sentence when the run has no roof material", () => {
    const html = renderByType(noRoof);
    expect(html).toContain('<p class="note">Roof material: not classified in this run (the imagery classifier needs a satellite key).</p>');
    expect(html.match(/Roof material:/g)).toHaveLength(1);
  });
});
