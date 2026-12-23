// E8: the scheme drawn on Supply's map. Each printed length is the bill's line for it, each
// part says estimated or entered, and every line is straight.
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import fixture from "../fixtures/hydro-sizing.json";
import type { Rec } from "./common";
import { Legend } from "./maps";
import { BESIDE, DASH, billedM, schemeBounds, schemeDrawing, schemeFeatures, schemeHeld, schemeLayers, schemeLegend } from "./schemeDrawing";

const ROAD = { lon: 35.015, lat: -15.01, distance_m: 612.4 };

/** Block 5's scheme for the fixture's reach: its two ends and its nearest mapped road. */
function b5(access_road: Rec | null = ROAD, note: string | null = null): Rec {
  return {
    hydro_reaches: {
      schemes: [
        {
          reach_id: 11300001,
          intake: { lon: 35.0, lat: -15.0, z: 130.0 },
          powerhouse: { lon: 35.004, lat: -15.0, z: 100.0 },
          access_road,
          access_road_note: note,
        },
      ],
    },
  };
}

const clone = <T>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
const remote = () => clone((fixture as Record<string, Rec>).remote);
// the record the panel shows: the run's where the run holds the scheme, else the candidate
const candidate = (b6: Rec): Rec => ((b6.hydro as Rec).run as Rec | undefined) ?? ((b6.hydro as Rec).candidates as Rec[])[0];
const part = (d: ReturnType<typeof schemeDrawing>, key: string) => d?.parts.find((p) => p.key === key);

function withLines(b6: Rec, set: Record<string, number>, access?: string): Rec {
  const c = candidate(b6);
  const bill = c.bill as Rec;
  for (const l of bill.lines as Rec[]) if (String(l.item) in set) l.quantity = set[String(l.item)];
  if (access) bill.access = access;
  return b6;
}

describe("the scheme drawn", () => {
  it("prints each length as the bill's line, the tie's as its billed length", () => {
    const b6 = remote();
    const d = schemeDrawing(b6, b5());
    const c = candidate(b6);
    expect(d?.reach_id).toBe(11300001);
    expect(part(d, "penstock")?.length_m).toBe(billedM(c.bill as Rec, "penstock"));
    expect(part(d, "penstock")?.length_m).toBe(300);
    expect(part(d, "tie")?.length_m).toBe((c.tie_line as Rec).length_m);
    expect(part(d, "tie")?.length_m).toBe(400);
    // no canal or headrace in this bill, so no conveyance is drawn
    expect(part(d, "conveyance")).toBeUndefined();
    // the access is covered: the road's straight distance, estimated, with no track billed
    expect(billedM(c.bill as Rec, "track")).toBe(0);
    expect(part(d, "access")).toMatchObject({ length_m: 612.4, source: "estimated" });
    expect(part(d, "access")?.note).toMatch(/so the bill prices no track/);
  });

  it("splits the line from the intake to the powerhouse in the proportion of the billed conveyance and penstock", () => {
    const b6 = withLines(remote(), { canal: 120, headrace: 80, penstock: 300 });
    const d = schemeDrawing(b6, b5());
    expect(part(d, "conveyance")).toMatchObject({ name: "canal and gravity headrace", length_m: 200, source: "entered" });
    expect(part(d, "penstock")?.length_m).toBe(300);
    const [a, forebay] = part(d, "conveyance")?.coords ?? [];
    const [f2, house] = part(d, "penstock")?.coords ?? [];
    expect(forebay).toEqual(f2);
    // the forebay sits 200 / 500 of the way from the intake to the powerhouse
    expect(forebay[0]).toBeCloseTo(a[0] + 0.4 * (house[0] - a[0]), 9);
    expect(forebay[1]).toBeCloseTo(a[1] + 0.4 * (house[1] - a[1]), 9);
  });

  it("draws an entered spur at the track's billed length, toward the nearest road", () => {
    const b6 = withLines(remote(), { track: 0.25 }, "spur");
    const d = schemeDrawing(b6, b5());
    expect(part(d, "access")).toMatchObject({ name: "access road, a new spur", length_m: 250, source: "entered" });
    expect(part(d, "access")?.note).toMatch(/612 m away in a straight line/);
    expect(part(d, "access")?.coords[1]).toEqual([ROAD.lon, ROAD.lat]);
  });

  it("labels the all-pressure-pipe scenario's pipe estimated and a supplied layout's entered", () => {
    const layout = clone((fixture as Record<string, Rec>).layout);
    expect(part(schemeDrawing(layout, b5()), "penstock")?.source).toBe("estimated");
    expect(part(schemeDrawing(remote(), b5()), "penstock")?.source).toBe("entered");
    // the intake and the powerhouse are always the elevation model's
    for (const d of [schemeDrawing(layout, b5()), schemeDrawing(remote(), b5())]) {
      expect(part(d, "intake")?.source).toBe("estimated");
      expect(part(d, "powerhouse")?.source).toBe("estimated");
    }
  });

  it("draws every line straight, two points each, and says so", () => {
    const d = schemeDrawing(withLines(remote(), { canal: 50 }), b5());
    const lines = d?.parts.filter((p) => p.kind === "line") ?? [];
    expect(lines.map((p) => p.key)).toEqual(["conveyance", "penstock", "tie", "access"]);
    for (const p of lines) expect(p.coords).toHaveLength(2);
    const fc = schemeFeatures(d);
    for (const f of fc.features.filter((x) => x.geometry.type === "LineString")) {
      expect((f.properties as Rec).drawn).toBe("a straight line, schematic");
    }
    for (const [label, , kind] of schemeLegend(d)) if (kind === "line") expect(label).toMatch(/, straight \((estimated|entered)\)$/);
  });

  it("says why no access road is drawn, and draws nothing without a computed scheme located", () => {
    const d = schemeDrawing(remote(), b5(null, "no mapped road within 5 km of the powerhouse"));
    expect(part(d, "access")).toBeUndefined();
    expect(d?.missing).toEqual(["no mapped road within 5 km of the powerhouse"]);
    expect(schemeDrawing(remote(), {})).toBeNull();
    expect(schemeDrawing((fixture as Record<string, Rec>).gate, b5())).toBeNull();
    expect(schemeDrawing({}, b5())).toBeNull();
  });

  it("fits the map to every part, and names each part shortly in the legend", () => {
    const d = schemeDrawing(withLines(remote(), { canal: 50 }), b5());
    const pts = d?.parts.flatMap((p) => p.coords) ?? [];
    const bb = schemeBounds(d);
    expect(bb).not.toBeNull();
    const [w, s, e, n] = bb ?? [0, 0, 0, 0];
    for (const [x, y] of pts) {
      expect(x).toBeGreaterThanOrEqual(w);
      expect(x).toBeLessThanOrEqual(e);
      expect(y).toBeGreaterThanOrEqual(s);
      expect(y).toBeLessThanOrEqual(n);
    }
    expect(Math.min(...pts.map((p) => p[0]))).toBe(w);
    expect(Math.max(...pts.map((p) => p[1]))).toBe(n);
    expect(schemeBounds(null)).toBeNull();
    // one short line each, so the legend leaves the map visible on a phone
    for (const [label] of schemeLegend(d)) expect(label.length).toBeLessThanOrEqual(42);
  });
});

// A scheme the run does not hold is drawn beside the run, dashed, and says so in the legend and the
// panel; the run's own scheme stays solid
describe("a scheme the run holds, and one beside the run", () => {
  const props = (d: ReturnType<typeof schemeDrawing>) => schemeLayers(d)[0].props as Rec;

  it("draws the run's own scheme solid, with no word of beside", () => {
    for (const k of ["remote", "run"]) {
      const d = schemeDrawing(clone((fixture as Record<string, Rec>)[k]), b5());
      expect(d?.held).toBe(true);
      const legend = schemeLegend(d);
      expect(legend.map(([, , kind]) => kind)).not.toContain("dash");
      expect(legend.some(([label]) => label.includes(BESIDE))).toBe(false);
      expect((props(d).extensions as unknown[] | undefined) ?? []).toHaveLength(0);
      expect(props(d).getDashArray).toBeUndefined();
    }
  });

  it("draws a confirmed scheme the run does not hold dashed, its points hollow, and says so", () => {
    for (const k of ["layout", "subtotal"]) {
      const d = schemeDrawing(clone((fixture as Record<string, Rec>)[k]), b5());
      expect(d, k).not.toBeNull();
      expect(d?.held).toBe(false);
      const legend = schemeLegend(d);
      // the first entry says what the dash means, then each part: lines dashed, points dots
      expect(legend[0]).toEqual([`hydro scheme, dashed: ${BESIDE}`, expect.any(String), "dash"]);
      const kinds = Object.fromEntries(d!.parts.map((p, i) => [p.key, legend[i + 1][2]]));
      for (const p of d!.parts) expect(kinds[p.key]).toBe(p.kind === "line" ? "dash" : "dot");
      expect((props(d).extensions as unknown[]).length).toBe(1);
      expect(props(d).getDashArray).toEqual(DASH);
      // hollow points: the fill nearly clear, the ring in the part's colour
      const fill = props(d).getFillColor as (f: unknown) => number[];
      expect(fill({ properties: { key: "intake" }, geometry: { type: "Point" } })[3]).toBe(40);
    }
  });

  it("counts as held the run's own record, the pass that holds it and the reach the run sizes, nothing else", () => {
    const shown = { reach_id: 7 };
    expect(schemeHeld({ run: shown }, shown)).toBe(true);
    expect(schemeHeld({ status: "held" }, shown)).toBe(true);
    expect(schemeHeld({ run_sizing: 7 }, shown)).toBe(true);
    expect(schemeHeld({ run_sizing: 8 }, shown)).toBe(false);
    expect(schemeHeld({ run_sizing_beside: 7 }, shown)).toBe(false);
    expect(schemeHeld({ chosen: 7 }, shown)).toBe(false);
    expect(schemeHeld({ run_sizing: null }, shown)).toBe(false);
  });
});

describe("the map's legend", () => {
  it("draws a dashed swatch for a scheme beside the run, a solid one for a line", () => {
    const html = renderToStaticMarkup(
      createElement(Legend, {
        title: "Supply",
        items: [
          ["penstock, straight (estimated)", "#0072b2", "dash"],
          ["tie line, straight (estimated)", "#d55e00", "line"],
        ],
      }),
    );
    expect(html).toContain('class="swatch dash" style="background:repeating-linear-gradient(90deg, #0072b2 0 4px, transparent 4px 7px)"');
    expect(html).toContain('class="swatch line" style="background:#d55e00"');
  });
});

describe("the spur's own description", () => {
  it("says the new spur is drawn straight and schematic, not only the legend", () => {
    const shown = (fixture.remote.hydro as Rec).run as Rec;
    const b6 = { ...fixture.remote, hydro: { ...(fixture.remote.hydro as Rec), run: { ...shown, bill: { ...(shown.bill as Rec), access: "spur", lines: [{ item: "track", quantity: 0.25, unit: "km" }] } } } };
    const b5 = {
      hydro_reaches: {
        schemes: [{ reach_id: 11300001, intake: { lon: 35.0, lat: -15.0 }, powerhouse: { lon: 35.004, lat: -15.0 }, access_road: { lon: 35.004, lat: -15.006, distance_m: 663.4 } }],
      },
    };
    const d = schemeDrawing(b6, b5);
    const spur = d?.parts.find((p) => p.key === "access");
    expect(spur?.name).toBe("access road, a new spur");
    expect(spur?.note).toContain("drawn as a straight line, schematic, not a routed design");
    // every line part says so in its own words
    for (const p of d?.parts ?? []) if (p.kind === "line") expect([p.key, p.note.includes("schematic")]).toEqual([p.key, true]);
  });
});

describe("coverage and the border on the drawing", () => {
  const INCOMPLETE = "mapped road coverage near this power house is incomplete";

  it("keeps a billed new spur's entered length apart from a map end nobody knows", () => {
    const d = schemeDrawing(withLines(remote(), { track: 0.25 }, "spur"), b5(null, INCOMPLETE));
    // nothing drawn toward a road nobody read
    expect(part(d, "access")).toBeUndefined();
    expect(d?.missing).toEqual([`the new spur's entered length, 250 m, is billed, but its end on the map is not known: ${INCOMPLETE}`]);
    // no spur billed: the reason alone, as before
    expect(schemeDrawing(remote(), b5(null, INCOMPLETE))?.missing).toEqual([INCOMPLETE]);
  });

  it("carries a confirmed scheme's border note and consent, and none inside the country", () => {
    const across = b5();
    const note =
      "its intake or powerhouse lies across the border, outside Mozambique: a scheme across the border needs the neighbouring country's consent, which the tool does not model";
    ((across.hydro_reaches as Rec).schemes as Rec[])[0].border_note = note;
    expect(schemeDrawing(remote(), across)?.border_note).toBe(note);
    expect(schemeDrawing(remote(), b5())?.border_note).toBeNull();
  });
});
