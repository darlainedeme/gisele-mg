import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { CriticalLoads, SCREEN_OFF } from "./criticalLoads";
import { facilityMapLayers, facilityMapTip, facilityMarkers } from "./publicFacilityMap";
import type { CriticalRecord, FC, Value } from "../types";

const v = (value: number, unit: string): Value<number> => ({
  value,
  unit,
  tag: "default",
  status: "computed",
  sources: [],
  band: null,
  note: null,
});

const REC: CriticalRecord = {
  status: "computed",
  screen: "D_SCREEN_D35_PROPORTIONAL_OR_WHOLE_V1",
  rule: "C(t) = r P(t) for each facility on its own hourly shape",
  method: "the critical-loads method",
  sources: ["IRENA and SELCO Foundation 2025"],
  energy_basis: "IRENA's critical energy holds only where the total is IRENA's own",
  coverage: "00:00 to 24:00 is the screen's coverage, not clinical runtime",
  not_designated: "schools, water, administration and worship carry no critical subset",
  not_designated_facilities: 2,
  kwh_day: v(12.3456, "kWh/day"),
  share_of_public: v(0.4321, "share"),
  peak_kw: v(1.234, "kW"),
  facilities: [
    { id: "b0003", kind: "health", class: "Centro de Saúde Rural II", pinned: false, share: 0.6028,
      kwh_day: 10, critical_kwh_day: 6.028, basis: "proportional screen, IRENA's critical over total (D)", tag: "default" },
    { id: "b0001", kind: "health", class: null, pinned: true, share: 1, kwh_day: 2,
      critical_kwh_day: 2, basis: "placeholder (D): a health facility with no listed class", tag: "default" },
  ],
};

describe("the critical part of the public load", () => {
  it("says the screen is off when block 3 holds no record", () => {
    for (const rec of [undefined, null]) {
      const html = renderToStaticMarkup(<CriticalLoads rec={rec} />);
      expect(html).toContain(SCREEN_OFF.slice(0, 40));
      // the switch as the drawer names it, never its key
      expect(html).toContain("turn on Critical health loads (estimate) in the Assumptions drawer, under Demand");
      expect(html).not.toContain("block3.");
    }
  });

  it("shows each facility's class, share and basis, and the screen's basis", () => {
    const html = renderToStaticMarkup(<CriticalLoads rec={REC} />);
    expect(html).toContain("Centro de Saúde Rural II");
    expect(html).toContain("60%");
    expect(html).toContain("no listed class");
    expect(html).toContain("(pinned)");
    expect(html).toContain("placeholder (D)");
    expect(html).not.toContain("D_SCREEN_D35_PROPORTIONAL_OR_WHOLE_V1");
    expect(html).not.toContain("b0003");
    expect(html).toContain("Facility operating hours may differ.");
    expect(html).toContain("2 other public facilities carry");
    expect(html).toContain("the critical energy uses that total");
  });

  it("marks public facilities by name or kind and identifies any with estimated critical use", () => {
    const point = (id: string, category: string, extra: object = {}): FC["features"][number] => ({
      type: "Feature", geometry: { type: "Point", coordinates: [37, -15] }, properties: { id, category, ...extra },
    });
    const data: FC = { type: "FeatureCollection", features: [
      point("b0003", "health", { name: "Market Road Clinic" }),
      point("b0004", "school"),
      point("b0005", "market"),
      point("b0006", "health", { name: "Outside clinic", within_site: false }),
    ] };
    const markers = facilityMarkers(data, REC.facilities);
    expect(markers.map(({ name, critical }) => [name, critical])).toEqual([["Market Road Clinic", true], ["School", false], ["Market", false]]);
    expect(facilityMapTip(markers[0])).toContain("Includes critical services");
    expect(facilityMapLayers(markers).map((l) => l.id)).toEqual(["demand-public-facilities", "demand-public-facility-labels"]);
    expect(facilityMapLayers(facilityMarkers(undefined))).toEqual([]);
    expect(renderToStaticMarkup(<CriticalLoads rec={REC} facilities={markers} />)).toContain("Market Road Clinic");
  });
});
