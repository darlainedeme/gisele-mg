import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { PendingChange } from "../pending";
import type { Study } from "../study";
import type { FacilityLoad } from "../types";
import { FacilitySources, facilityColor, facilityLayers, facilityLabel, facilityOutline, facilityTooltip, namedByMarker, PublicFacilityLegend, PublicFacilityProfiles, publicTabLayers } from "./publicFacilities";
import { facilityMapLayers, facilityMarkers } from "./publicFacilityMap";
import type { FC } from "../types";

const row: FacilityLoad = {
  id: "health-1", kind: "health", label: "Community clinic", facility_class: "Health post",
  building_id: "b1", lon: 34, lat: -14, source: "Official health list",
  kwh_day: 1.9, daily_kw: Array(24).fill(1.9 / 24), peak_kw: 1.9 / 24,
  profile: "REopt:FlatLoad", profile_source: "REopt.jl v0.19.0, FlatLoad operating schedule (Apache-2.0)",
  profile_url: "https://github.com/NatLabRockies/REopt.jl", energy_basis: "WHO 2023, efficient equipment",
  energy_source: "https://www.who.int/publications/i/item/9789240066960", tag: "proxy",
  note: "Operating hours assumed, confirm with the facility.",
};

describe("public facility loads", () => {
  it("draws every located facility and labels it with name and type", () => {
    const other = { ...row, id: "water-1", kind: "water", label: "Water point", facility_class: null };
    const layers = facilityLayers([row, other, { ...row, id: "unlocated", lon: null }]);
    expect(layers.map((l) => l.id)).toEqual(["public-facility-loads", "public-facility-labels"]);
    expect(layers[0].props.data).toEqual([row, other]);
    expect(facilityLabel(row)).toBe("Community clinic (Health post)");
    expect(facilityTooltip(row)).toContain("1.9 kWh/day");
    expect(facilityTooltip(row)).toContain("Official health list");
  });

  it("shows stored timing and energy sources separately, with the proxy caveat", () => {
    const html = renderToStaticMarkup(<PublicFacilityProfiles rows={[row]} />);
    expect(html).toContain("Community clinic");
    expect(html).toContain("WHO 2023");
    expect(html).toContain("REopt.jl v0.19.0, operating schedule (Apache-2.0)");
    expect(html).toContain("screening estimate");
    expect(html).toContain('href="https://www.who.int/');
    expect(html).toContain("Sources and assumptions");
  });

  it("tags a pin's place user and its estimated energy default, with its basis", () => {
    const pin: FacilityLoad = {
      ...row, id: "pin-1", kind: "school", label: "Escola", facility_class: null,
      energy_basis: "Not yet sourced: existing facility energy and footprint multiplier retained.",
      energy_source: null, tag: "default", place_tag: "user",
    };
    const html = renderToStaticMarkup(<PublicFacilityProfiles rows={[pin]} />);
    expect(html).toContain("Place: user pin");
    expect(html).toContain('class="tag user"');
    expect(html).toContain("Not yet sourced");
    expect(html).toContain('class="tag default"');
    expect(html).toContain('title="Not yet sourced: existing facility energy');
    expect(html).not.toContain("user input");
    const own = renderToStaticMarkup(<PublicFacilityProfiles rows={[{ ...pin, tag: "user", energy_basis: "User input: survey" }]} />);
    expect(own).toContain("Energy: user input");
    expect(renderToStaticMarkup(<PublicFacilityProfiles rows={[row]} />)).not.toContain("Place: user pin");
  });

  it("names REopt's schedule plainly in the drawer and the tooltip, never by its code", () => {
    const office: FacilityLoad = {
      ...row, kind: "admin", facility_class: null, profile: "REopt:FlatLoad_8_7",
      profile_source: "REopt.jl v0.19.0, FlatLoad_8_7 operating schedule (Apache-2.0)",
    };
    const drawer = renderToStaticMarkup(<FacilitySources row={office} />);
    expect(drawer).toContain("09:00 to 17:00 daily schedule (REopt)");
    expect(drawer).toContain("REopt.jl v0.19.0, operating schedule (Apache-2.0)");
    expect(drawer).toContain("Operating hours assumed");
    expect(facilityTooltip(office)).toContain("Timing: 09:00 to 17:00 daily schedule (REopt)");
    for (const text of [drawer, facilityTooltip(office), renderToStaticMarkup(<PublicFacilityProfiles rows={[office]} />)]) {
      expect(text).not.toContain("FlatLoad");
    }
    const ramp = renderToStaticMarkup(<FacilitySources row={{ ...row, profile: "HF_T1", profile_source: "RAMP archetypes, Stevanato 2026" }} />);
    expect(ramp).toContain("Health facility daily profile (RAMP)");
    expect(ramp).toContain("RAMP archetypes, Stevanato 2026");
    expect(ramp).not.toContain("HF_T1");
  });

  it("adds nothing for old runs without the stored records", () => {
    expect(renderToStaticMarkup(<PublicFacilityProfiles rows={[]} />)).toBe("");
  });

  it("names the RAMP profile without calling its timing a screening estimate", () => {
    const html = renderToStaticMarkup(<PublicFacilityProfiles rows={[
      { ...row, profile: "HF_T1", profile_source: "RAMP archetypes, Stevanato 2026" },
    ]} />);
    expect(html).toContain("Health facility daily profile (RAMP)");
    expect(html).not.toContain("HF_T1");
    expect(html).not.toContain("screening estimate");
  });

  it("keeps the tab's switch on one line, in plain words, until a change is held", async () => {
    // Held.tsx reads the API's host from the window when it loads
    vi.stubGlobal("window", { location: { origin: "http://gisele.test", href: "http://gisele.test/" } });
    const { InPlaceOpts } = await import("../components/InPlaceOpts");
    vi.unstubAllGlobals();
    const study = (pending: PendingChange[]) =>
      ({ runId: "r1", lens: "cost_reflective", statusAll: null, pending, stage: () => undefined, unstage: () => undefined }) as unknown as Study;
    const ids = ["all-public-facilities"];
    const idle = renderToStaticMarkup(<InPlaceOpts study={study([])} ids={ids} compact />);
    expect(idle).toContain('class="inplace compact"');
    expect(idle).toContain("published facility schedules");
    expect(idle).not.toContain("RAMP");
    expect(idle).not.toContain('data-testid="optbar"');
    const on: PendingChange = {
      id: "options.all-public-facilities", label: "Every public facility: on", page: "demand",
      keys: ["block3.all_public_facilities"], value: true, apply: () => ({ assumptions: { "block3.all_public_facilities": true } }),
    };
    const held = renderToStaticMarkup(<InPlaceOpts study={study([on])} ids={ids} compact />);
    expect(held).toContain('data-testid="optbar"');
    expect(held).toContain("1 changed");
    // the full card, on the other pages, keeps its link to every option
    expect(renderToStaticMarkup(<InPlaceOpts study={study([])} ids={ids} onAll={() => undefined} />)).toContain("All of this study’s options");
  });

  it("draws no facility in productive use's vermillion: markets are the public purple, outlined", () => {
    const kinds = ["school", "health", "admin", "religious", "market", "water", "other"];
    for (const k of kinds) expect(facilityColor(k), k).not.toEqual([213, 94, 0]);
    expect(facilityColor("market")).toEqual(facilityColor("health"));
    expect(facilityOutline("market")).toEqual({ color: [25, 25, 25], width: 2 });
    for (const k of kinds.filter((x) => x !== "market")) expect(facilityOutline(k), k).toEqual({ color: [255, 255, 255], width: 1 });
    const layer = facilityLayers([{ ...row, id: "m1", kind: "market", label: "Market" }])[0];
    const props = layer.props as unknown as { getLineColor: (r: FacilityLoad) => number[]; getLineWidth: (r: FacilityLoad) => number };
    expect(props.getLineColor({ ...row, kind: "market" })).toEqual([25, 25, 25]);
    expect(props.getLineWidth({ ...row, kind: "market" })).toBe(2);
    const legend = renderToStaticMarkup(<PublicFacilityLegend rows={[row, { ...row, id: "m1", kind: "market", label: "Market" }]} />);
    expect(legend).toContain("Market");
    expect(legend).toMatch(/data-kind="market" style="background:rgb\(204,121,167\);box-shadow:0 0 0 2px rgb\(25,25,25\)"/);
    expect(legend).not.toContain("213,94,0");
  });

  it("draws one map on the tab: the facility markers with the switch off, and each load beneath them with it on", () => {
    const point = (id: string, category: string, lon: number, name?: string): FC["features"][number] => ({
      type: "Feature", geometry: { type: "Point", coordinates: [lon, -14] }, properties: { id, category, within_site: true, ...(name ? { name } : {}) },
    });
    const markers = facilityMarkers({ type: "FeatureCollection", features: [
      point("p1", "health", 34, "Community clinic"),
      point("p2", "school", 34.01),
    ] });
    // the switch off: no stored loads, so the tab's map is the markers' own, as Demand draws it
    const off = publicTabLayers(markers);
    expect(off.map((l) => l.id)).toEqual(facilityMapLayers(markers).map((l) => l.id));
    expect(off.map((l) => l.id)).toEqual(["demand-public-facilities", "demand-public-facility-labels"]);
    expect(publicTabLayers(markers, []).map((l) => l.id)).toEqual(off.map((l) => l.id));
    // the switch on: every load beneath the markers, in its kind's colour, and named once
    const loads: FacilityLoad[] = [
      { ...row, id: "facility:p1", lon: 34, lat: -14 }, // the clinic's own point
      { ...row, id: "b2", kind: "school", label: "School", lon: 34.0101, lat: -14 }, // about 11 m from the school's marker
      { ...row, id: "m1", kind: "market", label: "Central market", lon: 34.02, lat: -14 }, // no marker
      { ...row, id: "unlocated", lon: null, lat: null },
    ];
    const on = publicTabLayers(markers, loads);
    expect(on.map((l) => l.id)).toEqual(["public-facility-loads", "public-facility-labels", "demand-public-facilities", "demand-public-facility-labels"]);
    expect((on[0].props.data as FacilityLoad[]).map((r) => r.id)).toEqual(["facility:p1", "b2", "m1"]);
    expect((on[1].props.data as FacilityLoad[]).map((r) => r.id)).toEqual(["m1"]);
    expect(on[2].props.data).toEqual(off[0].props.data);
    expect(on[3].props.data).toEqual(off[1].props.data);
    // the market keeps the public purple, outlined, never productive use's vermillion
    const fill = on[0].props as unknown as { getFillColor: (r: FacilityLoad) => number[] };
    expect(fill.getFillColor(loads[2])).toEqual([204, 121, 167]);
    expect(facilityOutline("market")).toEqual({ color: [25, 25, 25], width: 2 });
  });

  it("names a load by a marker only on the marker's own point or one of its kind within 25 m", () => {
    const at = (lon: number, kind = "Health facility") => ({ id: "x", position: [lon, -14] as [number, number], name: "N", kind, critical: false, footprint: true });
    expect(namedByMarker({ ...row, id: "facility:x", lon: 40, lat: -14 }, [at(34)])).toBe(true);
    expect(namedByMarker({ ...row, lon: 34.0002, lat: -14 }, [at(34)])).toBe(true); // about 22 m
    expect(namedByMarker({ ...row, lon: 34.0004, lat: -14 }, [at(34)])).toBe(false); // about 43 m
    expect(namedByMarker({ ...row, lon: 34, lat: -14 }, [at(34, "School")])).toBe(false);
    expect(namedByMarker({ ...row, lon: null, lat: null }, [at(34)])).toBe(false);
  });
});
