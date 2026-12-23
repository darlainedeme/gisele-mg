// Map colours and legends shared by the pages, with the fixed meanings of UX v2 s9:
// HV and modelled MV in vermillion, mapped MV blue, substations purple, plants grey;
// residential sand, commercial blue, public purple, ancillary grey; lit buildings in
// the brand orange; the chance of connecting from sand (unlikely) to blue (likely).

import { ROUTE_CHIP, ROUTE_LEGEND_MAIN, ROUTE_LEGEND_OTHER } from "./gridRoute";
import type { ReactNode } from "react";

export type RGB = [number, number, number];

export const OI = {
  orange: [230, 159, 0] as RGB,
  blue: [0, 114, 178] as RGB,
  green: [0, 158, 115] as RGB,
  purple: [204, 121, 167] as RGB,
  vermillion: [213, 94, 0] as RGB,
  sky: [86, 180, 233] as RGB,
  yellow: [240, 228, 66] as RGB,
  grey: [153, 153, 153] as RGB,
  sand: [205, 176, 138] as RGB,
  ink: [42, 36, 32] as RGB,
};

// kept for the pages that colour a line by its class alone
export const VOLTAGE: Record<string, RGB> = {
  HV: OI.vermillion,
  MV: OI.blue,
  LV: OI.sky,
  unknown: OI.grey,
};

/** A grid feature's colour: substations purple, plants grey, HV vermillion, MV blue
 * when mapped in OSM and vermillion when gridfinder predicts it. */
export function gridColor(p: Record<string, unknown>): RGB {
  const feature = String(p.feature ?? "line");
  if (feature === "substation" || feature === "transformer") return OI.purple;
  if (feature === "plant") return OI.grey;
  const cls = String(p.voltage_class ?? "unknown");
  if (cls === "HV") return OI.vermillion;
  if (cls === "MV") return String(p.source ?? "") === "osm" ? OI.blue : OI.vermillion;
  if (cls === "LV") return OI.sky;
  return OI.grey;
}

export const CLASS: Record<string, RGB> = {
  residential: OI.sand,
  commercial: OI.blue,
  public: OI.purple,
  industrial: OI.sky,
  ancillary: [189, 178, 165],
  other: [120, 112, 104],
};

export const SUBTYPES: Record<string, string[]> = {
  residential: ["house", "compound"],
  commercial: ["shop", "workshop", "entertainment"],
  public: ["school", "health", "religious", "admin", "market"],
  industrial: ["mill", "industrial"],
  ancillary: ["tiny", "outbuilding", "agricultural", "service"],
  other: ["transportation", "military"],
};

export const PUBLIC_SUBTYPE: Record<string, RGB> = {
  school: OI.purple,
  health: OI.purple,
  religious: OI.purple,
  market: OI.purple,
  admin: OI.purple,
};

export const hex = (c: RGB) => `rgb(${c[0]},${c[1]},${c[2]})`;

/** The chance of connecting, 0 to 1, from sand to blue. */
export function ramp(t: number): RGB {
  const x = Math.min(Math.max(t, 0), 1);
  return [0, 1, 2].map((k) => Math.round(OI.sand[k] + (OI.blue[k] - OI.sand[k]) * x)) as RGB;
}

export function GridLegend({ national = false }: { national?: boolean }) {
  const line = (c: RGB, dashed = false) =>
    dashed
      ? { background: `repeating-linear-gradient(90deg, ${hex(c)} 0 4px, transparent 4px 7px)` }
      : { background: hex(c) };
  return (
    <div>
      <b>Grid</b>
      <div className="item">
        <i className="swatch line" style={line(OI.vermillion)} />
        HV line, mapped
      </div>
      <div className="item">
        <i className="swatch line" style={line(OI.blue)} />
        MV line, mapped
      </div>
      <div className="item">
        <i className="swatch line" style={line(OI.vermillion, true)} />
        MV line, predicted (an estimate)
      </div>
      <div className="item">
        <i className="swatch dot" style={{ background: hex(OI.purple) }} />
        substation
      </div>
      <div className="item">
        <i className="swatch line" style={line(OI.grey)} />
        voltage not tagged
      </div>
      {national && <div className="note">Lines from the national layer.</div>}
    </div>
  );
}

/** The MV route along the roads: yellow on a dark edge, the route to the mapped connection point
 * thick, the other targets' thin where the run holds them. */
export function RouteLegend({ others = false }: { others?: boolean }) {
  const swatch = (h: number) => ({ background: hex(OI.yellow), height: h, outline: `1.5px solid ${hex(OI.ink)}` });
  return (
    <div data-testid="route-legend">
      <b>{ROUTE_CHIP}</b>
      <div className="item">
        <i className="swatch line" style={swatch(4)} />
        {ROUTE_LEGEND_MAIN}
      </div>
      {others && (
        <div className="item">
          <i className="swatch line" style={swatch(2)} />
          {ROUTE_LEGEND_OTHER}
        </div>
      )}
    </div>
  );
}

export function ClassLegend({ counts, sections = false }: { counts: Record<string, number>; sections?: boolean }) {
  return (
    <div>
      <b>Buildings by class</b>
      {Object.entries(CLASS).map(([k, c]) => (
        <div className="item" key={k}>
          <i className="swatch" style={{ background: hex(c) }} />
          {k} {counts[k] !== undefined ? <span className="note">{counts[k]}</span> : null}
        </div>
      ))}
      <div className="item">
        <i className="swatch" style={{ background: "transparent", border: `2px solid ${hex(OI.orange)}` }} />
        lit at night
      </div>
      {/* the survey sections, named where they are drawn */}
      {sections && (
        <div className="item" data-testid="legend-sections">
          <i className="swatch" style={{ background: "transparent", border: `1.5px solid ${hex(OI.blue)}` }} />
          survey sections
        </div>
      )}
    </div>
  );
}

/** The chance of connecting, then what the page puts below it: on the Demand page the buildings
 * that are no household customer, by kind. */
export function ProbabilityLegend({ children }: { children?: ReactNode }) {
  return (
    <div>
      <b>Chance of connecting</b>
      <div
        className="stack"
        style={{ background: `linear-gradient(90deg, ${hex(ramp(0))}, ${hex(ramp(1))})`, height: 10 }}
      />
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span className="note">unlikely</span>
        <span className="note">likely</span>
      </div>
      {children}
      <div className="item">
        <i className="swatch" style={{ background: "transparent", border: `2px solid ${hex(OI.vermillion)}` }} />
        pinned as connected
      </div>
    </div>
  );
}

/** Served today's lit areas: one reading per area, the colours `servedAreas.ts` draws. */
export function ServedAreasLegend({ readings }: { readings: [string, RGB, string][] }) {
  return (
    <div data-testid="served-areas-legend">
      <b>Lit areas</b>
      {readings.map(([k, c, words]) => (
        <div className="item" key={k}>
          <i className="swatch" style={{ background: `rgba(${c[0]},${c[1]},${c[2]},0.35)`, border: `2px solid ${hex(c)}` }} />
          {words}
        </div>
      ))}
    </div>
  );
}

/** Built on the DRE Atlas: the settlements the outline contains and those it only touches. */
export function DreOutlineLegend() {
  const sw = (c: RGB, w: number) => ({ background: `rgba(${c[0]},${c[1]},${c[2]},0.12)`, border: `${w}px solid ${hex(c)}` });
  return (
    <div data-testid="dre-outline-legend">
      <b>Settlement atlas</b>
      <div className="item">
        <i className="swatch" style={sw([42, 36, 32], 2)} />
        contained: at least half of its buildings inside
      </div>
      <div className="item">
        <i className="swatch" style={sw(OI.grey, 1)} />
        touched: less than half inside
      </div>
    </div>
  );
}
