import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { SiteCard, Value } from "../types";
import { CLASS, hex } from "./legends";
import { SiteCardGroups, countryValue, typeCounts } from "./siteCardGroups";

const v = <T,>(value: T): Value<T> => ({ value, unit: null, tag: "proxy", status: "computed" }) as unknown as Value<T>;

const card = {
  country: v("MOZ"),
  province: v("Inhambane"),
  district: v("Funhalouro"),
  settlement_class: v("semi-dense urban cluster"),
  stratum: v("urban cluster"),
} as unknown as SiteCard;

describe("Site card in groups", () => {
  it("names the country as a reader does, and keeps a code it does not know", () => {
    expect(countryValue(v("MOZ")).value).toBe("Mozambique");
    expect(countryValue(v("XYZ")).value).toBe("XYZ");
  });

  it("counts the buildings by type in the map's order, leaving out the types with none", () => {
    expect(typeCounts({ ancillary: 3, residential: 1921, industrial: 0, commercial: 3, public: 1 })).toEqual([
      ["residential", 1921],
      ["commercial", 3],
      ["public", 1],
      ["ancillary", 3],
    ]);
    expect(typeCounts(null)).toEqual([]);
  });

  it("groups where the site is in one row while the building counts are unavailable", () => {
    const before = renderToStaticMarkup(<SiteCardGroups card={card} byClass={null} />);
    expect(before).toContain("Funhalouro");
    expect(before).toContain("in Mozambique");
    expect(before).toContain("semi-dense urban cluster");
    // the census stratum is a match key, kept in Site details
    expect(before).not.toContain("census stratum");
    expect(before).not.toContain("site-card-types");
  });

  it("shows building types as a donut with their map colours, visible counts and shares, and the total", () => {
    const html = renderToStaticMarkup(
      <SiteCardGroups card={card} byClass={{ residential: 12000, commercial: 344, public: 1, industrial: 0 }} />,
    );
    expect(html).toContain('class="ck-svg ck-donut"');
    expect(html).toContain('<figcaption class="ck-title">Buildings by type</figcaption>');
    const legend = html.match(/<div class="ck-legend"[^>]*>(.*?)<\/div>/)?.[1];
    for (const [type, label] of [
      ["residential", "residential 12,000 (97.2%)"],
      ["commercial", "commercial 344 (2.8%)"],
      ["public", "public 1 (&lt;0.1%)"],
    ]) {
      expect(legend).toContain(`>${label}</span>`);
      expect(html).toContain(`style="fill:${hex(CLASS[type])}"`);
    }
    expect(html).not.toContain("industrial");
    expect(html).toMatch(/<text class="ck-total"[^>]*>12,345<\/text>/);
    expect(html).toContain("Types come from the app&#x27;s building classification.");
  });

  it("shows the count and full share when the site has a single building type", () => {
    const html = renderToStaticMarkup(<SiteCardGroups card={card} byClass={{ ancillary: 8 }} />);
    expect(html).toContain(">ancillary 8 (100%)</span>");
    expect(html).toMatch(/<text class="ck-total"[^>]*>8<\/text>/);
    const arc = html.match(/class="ck-mark" d="M([\d.,]+)A[\d,]+ 0 1 1 ([\d.,]+)/);
    expect(arc).not.toBeNull();
    expect(arc?.[1]).not.toBe(arc?.[2]);
  });
});
