// The national map of the relative wealth index: the ramp, the frame, the title, and the figure on
// the page.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { RwiMapFigure } from "./components/RwiMapFigure";
import { RWI_SPAN, frameOf, rwiColour, rwiMapTitle, type RwiMapResponse } from "./rwiMap";

const CREDIT =
  "Relative Wealth Index: Data for Good at Meta; Chi, Fang, Chatterjee and Blumenstock (2022), PNAS 119(3), e2113658119. CC BY-NC 4.0. Modified by GISEle-L (aggregated and used as a demand input). Non-commercial use only.";
const LINKS = { data: "https://data.humdata.org/dataset/relative-wealth-index", licence: "https://creativecommons.org/licenses/by-nc/4.0/legalcode" };

const map: RwiMapResponse = {
  status: "computed",
  iso3: "MOZ",
  reference_version: "ranks/1;test",
  count: 4,
  left_out: 4085,
  lon: [30.24, 40.82, 36.78, 32.6],
  lat: [-26.86, -10.55, -13.67, -25.9],
  rwi: [-1.2, -0.4, -0.2, 1.8],
  range: { min: -1.2, max: 1.8 },
  source: "DRE Atlas settlements, 2025-06-10; each dot at its settlement's own point, to about 1 km",
  credit: CREDIT,
  credit_links: LINKS,
};

describe("D6's national wealth map", () => {
  it("colours the index on the wealth layer's ramp, clamped to its span", () => {
    expect(RWI_SPAN).toEqual([-1.5, 1.5]);
    expect(rwiColour(-1.5)).toBe("rgb(68,1,84)");
    expect(rwiColour(1.5)).toBe("rgb(253,231,37)");
    expect(rwiColour(-9)).toBe(rwiColour(-1.5));
    expect(rwiColour(9)).toBe(rwiColour(1.5));
    expect(rwiColour(0)).toBe("rgb(33,145,140)");
  });

  it("fits the country inside the box, a degree of longitude shortened at its latitude", () => {
    const f = frameOf(map.lon!, map.lat!, 420, 360)!;
    // Mozambique is taller than wide: the height fills the box and the width follows
    expect(f.height).toBe(360);
    expect(f.width).toBeLessThan(260);
    expect(f.x(30.24)).toBeCloseTo(6);
    expect(f.y(-10.55)).toBeCloseTo(6);
    expect(f.y(-26.86)).toBeCloseTo(354);
    expect(frameOf([], [], 420, 360)).toBeNull();
  });

  it("shows the map on the page with its title, key and source, and no second credit", () => {
    expect(rwiMapTitle(52425, "Mozambique")).toBe("Relative wealth across Mozambique: 52,425 atlas settlements, poorer in purple, wealthier in yellow");
    const html = renderToStaticMarkup(<RwiMapFigure map={map} centre={{ lon: 36.78, lat: -13.67 }} country="Mozambique" />);
    expect(html).toContain('data-testid="rwi-map"');
    expect(html).toContain("Relative wealth across Mozambique: 4 atlas settlements");
    expect(html).toContain("<canvas");
    expect(html).toContain("this site ringed");
    expect(html).toContain("-1.5 poorer");
    expect(html).toContain("1.5 wealthier");
    expect(html).toContain("Source: the settlement atlas, 2025-06-10; each dot at its settlement&#x27;s own point, to about 1 km; 4,085 settlements without an index are not drawn.");
    // the page's one credit is the rank block's licence line: the map adds no second one, and
    // carries no older wording
    expect(html).not.toContain("Data for Good at Meta");
    expect(html).not.toContain("CIESIN");
    // without a site, no ring is promised
    const bare = renderToStaticMarkup(<RwiMapFigure map={map} centre={null} country="Mozambique" />);
    expect(bare).not.toContain("this site");
  });
});
