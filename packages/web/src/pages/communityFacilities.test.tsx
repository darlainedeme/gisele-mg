import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import body from "../fixtures/community-facilities.json";
import { NearestOutside, distanceWords, nearestRows, ratioOf, sourceWords } from "./communityFacilities";
import { PublicPerPerson } from "./Community";
import type { Value } from "../types";

vi.mock("../api", () => ({ api: {} }));

const town = body.town as unknown as Record<string, unknown>;
const village = body.village as unknown as Record<string, unknown>;

describe("people per facility and the nearest outside", () => {
  it("reads each kind's count and people per facility as the run gives them", () => {
    expect(ratioOf(town, "school")).toEqual({ count: 8, perFacility: 1500 });
    expect(ratioOf(town, "clinic")).toEqual({ count: 0, perFacility: null });
    expect(ratioOf(null, "health")).toEqual({ count: null, perFacility: null });
  });

  it("names the nearest of each kind outside the outline, its distance and its source in a reader's words", () => {
    const rows = nearestRows(town)!;
    expect(rows.map((r) => r.label)).toEqual(["School", "Secondary school or higher", "Health unit", "Clinic or health centre", "Hospital"]);
    expect(rows[0].text).toBe("120 m outside, Escola Secundaria Exemplo");
    expect(rows[4].text).toBe("340 m outside, Hospital Rural Exemplo");
    // the route's own words for an empty kind, in the paragraph under the four found
    expect(rows[3].text).toBe("No clinic found within 1 km of the outline.");
    expect(rows.map((r) => r.found)).toEqual([true, true, true, false, true]);
    const html = renderToStaticMarkup(<NearestOutside answer={town} />);
    expect(html.match(/class="row"/g)).toHaveLength(4);
    expect(html).toContain('<span data-testid="nearest-none">No clinic found within 1 km of the outline. </span>');
    // a dataset's code never reaches the page
    expect(rows[0].hover).toMatch(/^Source: Schools \(Mozambique's national list\)/);
    expect(rows.map((r) => `${r.text} ${r.hover ?? ""}`).join(" ")).not.toMatch(/ingd-schools|@20|overture-/);
    expect(distanceWords(0.091)).toBe("91 m");
    expect(distanceWords(12.34)).toBe("12 km");
    expect(sourceWords({ dataset: "overture-places", name: "Overture places" })).toBe("Places (shops, schools, clinics)");
  });

  it("says plainly when the run saved no facility around the outline", () => {
    const rows = nearestRows(village)!;
    expect(rows.map((r) => r.text)).toEqual([
      "No school found within 1 km of the outline.",
      "No secondary, technical or higher school found within 1 km of the outline.",
      "No health facility found within 1 km of the outline.",
      "No clinic found within 1 km of the outline.",
      "No hospital found within 1 km of the outline.",
    ]);
    // one paragraph of the route's sentences, with no label repeating each one
    const html = renderToStaticMarkup(<NearestOutside answer={village} />);
    expect(html).not.toContain('class="kv"');
    expect(html).toContain(`<span data-testid="nearest-none">${rows.map((r) => r.text).join(" ")} </span>`);
    expect(html).toContain("The run keeps facilities only near the outline, so a farther one may still be the one people use.");
    const old = { outside: { status: "available", nearest: {}, nearest_larger: {} } };
    expect(nearestRows(old)!.every((r) => r.text === "none mapped around the site")).toBe(true);
    // with no sentence of the route's own, each kind keeps its label
    expect(renderToStaticMarkup(<NearestOutside answer={old} />).match(/class="row"/g)).toHaveLength(5);
    expect(nearestRows(null)).toBeNull();
  });

  it("puts the run's ratios in the tiles, the twin's summary where the run gives none", () => {
    const persons = { value: 1900, tag: "proxy" } as unknown as Value;
    const html = renderToStaticMarkup(<PublicPerPerson bySubtype={{ "public/school": 1 }} persons={persons} onAround={() => undefined} answer={village} />);
    expect(html).toContain('data-testid="nearest-outside"');
    expect(html).not.toContain("clinic or health centre");
    const town6 = renderToStaticMarkup(<PublicPerPerson bySubtype={{}} persons={persons} onAround={() => undefined} answer={town} />);
    expect(town6).toContain("none of the health units is a clinic or health centre");
    const before = renderToStaticMarkup(<PublicPerPerson bySubtype={{ "public/school": 1 }} persons={persons} onAround={() => undefined} />);
    expect(before).not.toContain('data-testid="nearest-outside"');
  });
});
