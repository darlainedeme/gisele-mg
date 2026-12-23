// Every line is straight and says so; each part says whether it was estimated or entered, and each
// printed length is the bill's line for it (the tie's billed length, the penstock's and the
// conveyance's metres, the spur's entered track). The conveyance and the penstock share the
// straight line from the intake to the powerhouse, split in the proportion of their billed lengths:
// where they run is not designed. A scheme the run holds is drawn solid; one beside the run (a
// confirmed scheme that loses to no hydro, or one the run could not hold) is drawn dashed and says
// so in the legend and the panel.

import { PathStyleExtension } from "@deck.gl/extensions";
import { GeoJsonLayer } from "@deck.gl/layers";
import type { Layer } from "@deck.gl/core";
import type { Rec } from "./common";
import { reachesOf } from "./hydroReaches";
import { hydroOf, shownScheme } from "./hydroSizing";
import { OI, hex, type RGB } from "./legends";

export type PartKey = "intake" | "conveyance" | "penstock" | "powerhouse" | "tie" | "access";

export interface SchemePart {
  key: PartKey;
  /** the part in reader words */
  name: string;
  kind: "point" | "line";
  coords: [number, number][];
  /** the length printed, metres: the bill's line where the bill has one; null for a point */
  length_m: number | null;
  source: "estimated" | "entered";
  /** what the length is and where it comes from */
  note: string;
}

export interface SchemeDrawing {
  reach_id: number;
  /** true when the run holds the scheme (its sizing); false when it is drawn beside the run */
  held: boolean;
  parts: SchemePart[];
  /** why a part is not drawn (the access road with no mapped road near), in words */
  missing: string[];
  /** a confirmed scheme across the border: the note and the consent it needs; null otherwise */
  border_note: string | null;
}

const recs = (v: unknown): Rec[] => (Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Rec[]) : []);

function lonLat(p: unknown): [number, number] | null {
  const r = p as Rec | null;
  return r && typeof r.lon === "number" && typeof r.lat === "number" ? [r.lon, r.lat] : null;
}

/** A bill line's quantity in metres (the track is billed in km), 0 when the bill has none. */
export function billedM(bill: Rec | null, item: string): number {
  const line = recs(bill?.lines).find((l) => l.item === item);
  const q = typeof line?.quantity === "number" ? line.quantity : 0;
  return line?.unit === "km" ? q * 1000 : q;
}

const STRAIGHT = "drawn as a straight line, schematic, not a routed design";
/** What a scheme the run does not hold is, in the legend and the panel. */
export const BESIDE = "beside the run, not in the design";

/** Whether the run holds the shown scheme: the run's own record, the pass that holds it, or
 * the reach the run sizes. A scheme that only beats no hydro unconfirmed, one the run could not
 * hold, or a confirmed one that loses is beside the run. */
export function schemeHeld(r: Rec, shown: Rec): boolean {
  if (r.run && r.run === shown) return true;
  if (r.status === "held") return true;
  return r.run_sizing !== null && r.run_sizing !== undefined && Number(shown.reach_id) === Number(r.run_sizing);
}

/** The shown scheme's parts, or null when no scheme has a computed bill and both ends located. */
export function schemeDrawing(b6: unknown, b5: unknown): SchemeDrawing | null {
  const r = hydroOf(b6);
  const shown = r ? shownScheme(r) : null;
  // a scheme with a computed bill: the run's record or a computed candidate
  if (!shown || !shown.bill) return null;
  const id = Number(shown.reach_id);
  const s5 = recs(reachesOf(b5)?.schemes).find((s) => Number(s.reach_id) === id);
  const intake = lonLat(s5?.intake);
  const house = lonLat(s5?.powerhouse);
  if (!s5 || !intake || !house) return null;
  const bill = (shown.bill ?? null) as Rec | null;
  const entered = bill?.layout === "supplied";
  const layout = entered ? "entered: the user's supplied layout" : "estimated: the reach's own stretch, the all-pressure-pipe scenario";
  const canal = billedM(bill, "canal");
  const headrace = billedM(bill, "headrace");
  const pipe = billedM(bill, "penstock");
  const conveyance = canal + headrace;
  const parts: SchemePart[] = [
    {
      key: "intake",
      name: "intake",
      kind: "point",
      coords: [intake],
      length_m: null,
      source: "estimated",
      note: "estimated: the top of the reach's fall, read on the elevation model",
    },
  ];
  // the forebay, where the conveyance hands over to the penstock, on the straight line between
  // the intake and the powerhouse in the proportion of their billed lengths
  const f = conveyance + pipe > 0 ? conveyance / (conveyance + pipe) : 0;
  const forebay: [number, number] = [intake[0] + f * (house[0] - intake[0]), intake[1] + f * (house[1] - intake[1])];
  if (conveyance > 0) {
    const what = canal > 0 && headrace > 0 ? "canal and gravity headrace" : canal > 0 ? "canal" : "gravity headrace";
    parts.push({
      key: "conveyance",
      name: what,
      kind: "line",
      coords: [intake, forebay],
      length_m: conveyance,
      source: entered ? "entered" : "estimated",
      note: `the bill's ${what}, ${layout}; ${STRAIGHT}`,
    });
  }
  if (pipe > 0) {
    parts.push({
      key: "penstock",
      name: "penstock",
      kind: "line",
      coords: [conveyance > 0 ? forebay : intake, house],
      length_m: pipe,
      source: entered ? "entered" : "estimated",
      note: `the bill's penstock, ${layout}; ${STRAIGHT}`,
    });
  }
  parts.push({
    key: "powerhouse",
    name: "powerhouse",
    kind: "point",
    coords: [house],
    length_m: null,
    source: "estimated",
    note: "estimated: the foot of the reach's fall, read on the elevation model",
  });
  const tie = (shown.tie_line ?? null) as Rec | null;
  const bus = lonLat(tie?.bus);
  if (tie && bus && typeof tie.length_m === "number" && tie.length_m > 0) {
    parts.push({
      key: "tie",
      name: `${String(tie.kind ?? "")} tie line to the mini-grid power house`.trim(),
      kind: "line",
      coords: [lonLat(tie.powerhouse) ?? house, bus],
      length_m: tie.length_m,
      source: "estimated",
      note: `estimated: the tie's billed length, the straight distance between its ends; ${STRAIGHT}`,
    });
  }
  const missing: string[] = [];
  const road = (s5.access_road ?? null) as Rec | null;
  const roadEnd = lonLat(road);
  const spur = bill?.access === "spur";
  if (roadEnd && typeof road?.distance_m === "number") {
    parts.push(
      spur
        ? {
            key: "access",
            name: "access road, a new spur",
            kind: "line",
            coords: [house, roadEnd],
            length_m: billedM(bill, "track"),
            source: "entered",
            note: `entered: the new spur's length the user gave, the bill's track; drawn toward the nearest mapped road, ${Math.round(road.distance_m)} m away in a straight line; ${STRAIGHT}`,
          }
        : {
            key: "access",
            name: "access road to the nearest mapped road",
            kind: "line",
            coords: [house, roadEnd],
            length_m: road.distance_m,
            source: "estimated",
            note: `estimated: the straight distance to the nearest mapped road; ${String(bill?.access_label ?? "the access is not priced as new track")}, so the bill prices no track; ${STRAIGHT}`,
          },
    );
  } else {
    const why = String(s5.access_road_note ?? "no access road is drawn");
    const track = billedM(bill, "track");
    // a billed new spur keeps its entered length apart from a map end nobody knows: the bill prices
    // it, the map does not draw it
    missing.push(
      spur && track > 0
        ? `the new spur's entered length, ${Math.round(track)} m, is billed, but its end on the map is not known: ${why}`
        : why,
    );
  }
  const border = typeof s5.border_note === "string" ? s5.border_note : null;
  return { reach_id: id, held: schemeHeld(r as Rec, shown), parts, missing, border_note: border };
}

/** The drawing as GeoJSON for the map: one feature a part, its name, length and source. */
export function schemeFeatures(d: SchemeDrawing | null): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: (d?.parts ?? []).map((p) => ({
      type: "Feature",
      properties: {
        part: p.name,
        key: p.key,
        ...(p.length_m !== null ? { length_m: Math.round(p.length_m) } : {}),
        source: p.source,
        ...(p.kind === "line" ? { drawn: "a straight line, schematic" } : {}),
      },
      geometry: p.kind === "point" ? { type: "Point", coordinates: p.coords[0] } : { type: "LineString", coordinates: p.coords },
    })),
  };
}

/** Each part's colour on the map: the mini-grid power house keeps its ink. */
export const PART_COLORS: Record<PartKey, RGB> = {
  intake: OI.sky,
  conveyance: OI.green,
  penstock: OI.blue,
  powerhouse: OI.purple,
  tie: OI.vermillion,
  access: OI.grey,
};

type Feature = GeoJSON.Feature<GeoJSON.Geometry, { key: PartKey }>;

/** The dash a scheme beside the run is drawn with, in line widths: dash, gap. */
export const DASH: [number, number] = [3, 2];

/** The drawing's map layer: lines first, the two points on top. A scheme the run holds is
 * solid; one beside the run has dashed lines and hollow points. */
export function schemeLayers(d: SchemeDrawing | null): Layer[] {
  if (!d || d.parts.length === 0) return [];
  const solid = d.held;
  return [
    new GeoJsonLayer({
      id: "hydro-scheme",
      data: schemeFeatures(d),
      stroked: true,
      filled: true,
      pointType: "circle",
      getPointRadius: 6,
      pointRadiusUnits: "pixels",
      getFillColor: (f: Feature) => [...PART_COLORS[f.properties.key], solid ? 235 : 40] as [number, number, number, number],
      getLineColor: (f: Feature) =>
        (f.geometry.type === "Point" && solid ? [255, 253, 249, 255] : [...PART_COLORS[f.properties.key], 235]) as [number, number, number, number],
      getLineWidth: (f: Feature) => (f.geometry.type === "Point" ? (solid ? 1.5 : 2.5) : 4),
      lineWidthUnits: "pixels",
      pickable: true,
      ...(solid ? {} : { extensions: [new PathStyleExtension({ dash: true })], getDashArray: DASH, dashJustified: true }),
    }),
  ];
}

/** The legend's entries for the drawn parts: each line says it is straight. */
// the legend's short names, so the map stays visible on a phone
const SHORT: Partial<Record<PartKey, string>> = { intake: "hydro intake", powerhouse: "hydro powerhouse", access: "access road" };

export function schemeLegend(d: SchemeDrawing | null): [string, string, "line" | "dash" | "dot"][] {
  const parts = (d?.parts ?? []).map((x): [string, string, "line" | "dash" | "dot"] => [
    `${SHORT[x.key] ?? x.name.replace(" to the mini-grid power house", "")}${x.kind === "line" ? ", straight" : ""} (${x.source})`,
    hex(PART_COLORS[x.key]),
    x.kind === "line" ? (d?.held ? "line" : "dash") : "dot",
  ]);
  // a scheme beside the run says so before its parts, in the dash it is drawn with
  return d && !d.held && parts.length > 0 ? [[`hydro scheme, dashed: ${BESIDE}`, hex(OI.grey), "dash"], ...parts] : parts;
}

/** The drawing's extent, [west, south, east, north], for the map to fit. */
export function schemeBounds(d: SchemeDrawing | null): [number, number, number, number] | null {
  const pts = (d?.parts ?? []).flatMap((x) => x.coords);
  if (pts.length === 0) return null;
  const xs = pts.map((p) => p[0]);
  const ys = pts.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}
