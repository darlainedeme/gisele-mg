// Demand, Baseline: the households the study counts, written with their thousands, and what the
// count leaves out where any households are already served

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

// narrativeValues reaches the API module, which reads the window's address: no request is made here
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null }));

import { fill, rowsFor } from "../narrative";
import { narrativeValues } from "../narrativeValues";
import { Tile } from "../components/ui";
import type { Study } from "../study";

const study = (served: number | null) =>
  ({
    blocks: {
      block3: {
        ...(served === null ? {} : { already_served: { value: served, unit: "buildings", status: "computed" } }),
        bundles: { central: { households_residential: { value: 1195 }, by_year: [] } },
      },
    },
  }) as unknown as Study;

describe("Baseline's opening sentence", () => {
  const [row] = rowsFor("demand", "baseline");
  const first = (s: string) => s.split(". ")[0];

  it("says these are the households the study counts, with their thousands", () => {
    expect(first(fill(row.shows, narrativeValues(study(0), "demand", "baseline", "central")))).toBe(
      "The study counts 1,195 households from the site's buildings.",
    );
  });

  it("says the count leaves out households already served, where any are", () => {
    expect(first(fill(row.shows, narrativeValues(study(12), "demand", "baseline", "central")))).toBe(
      "The study counts 1,195 households from the site's buildings, leaving out those already served.",
    );
  });

  it("names no households on the site as all there are", () => {
    expect(fill(row.shows, narrativeValues(study(0), "demand", "baseline", "central"))).not.toContain("live on the site");
  });
});

describe("a count with its thousands", () => {
  it("draws 1,195 in the tile and its band where asked, and 1195 elsewhere", () => {
    const v = { value: 1195, unit: null, tag: "default", status: "computed", sources: [], band: { p10: 1180, p50: 1195, p90: 1210 }, note: null } as never;
    const html = renderToStaticMarkup(<Tile label="Households (residential)" v={v} digits={0} grouped />);
    expect(html).toContain('<span class="num">1,195</span>');
    expect(html).toContain("1,180 to 1,210");
    expect(renderToStaticMarkup(<Tile label="x" v={v} digits={0} />)).toContain('<span class="num">1195</span>');
  });
});
