// The guard on buildings: block 0 counts the polygon's buildings before the run, and the Site
// page's card shows the count after the area, on cards made since.

import { describe, expect, it } from "vitest";
import type { SiteCard, Value } from "../types";
import { cardRows } from "./siteCard";

const v = (value: unknown, extra: Record<string, unknown> = {}) =>
  ({ value, tag: "proxy", sources: [], note: null, unit: null, status: "computed", band: null, ...extra }) as unknown as Value<unknown>;

const card = (over: Record<string, unknown>) =>
  ({
    country: v("MOZ"),
    province: v("Nampula"),
    district: v("Ribaue"),
    district_code_library: v(null),
    settlement_class: v("rural cluster (village)"),
    stratum: v("rural"),
    dre_settlement: v(null),
    area_km2: v(78.44),
    buffer_m: v(200),
    as_of_year: v(2026),
    ...over,
  }) as unknown as SiteCard;

describe("the guard on buildings on the Site page", () => {
  it("shows the buildings counted before the run after the area", () => {
    const rows = cardRows(card({ buildings: v(8566, { unit: "buildings" }) }));
    const labels = rows.map(([label]) => label);
    expect(labels.indexOf("Buildings, counted before the run")).toBe(labels.indexOf("Area") + 1);
    const [, value, digits] = rows[labels.indexOf("Buildings, counted before the run")];
    expect(value.value).toBe(8566);
    expect(digits).toBe(0);
  });

  it("leaves the row out on a card saved before the count", () => {
    expect(cardRows(card({})).map(([label]) => label)).not.toContain("Buildings, counted before the run");
  });
});
