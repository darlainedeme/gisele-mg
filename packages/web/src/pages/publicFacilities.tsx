import { useState, type ReactNode } from "react";
import { ScatterplotLayer, TextLayer } from "@deck.gl/layers";
import { LineChart } from "../charts/kit";
import { TagChip, fmt } from "../components/Num";
import { Drawer } from "../components/Drawer";
import { facilityMapLayers, publicFacilityName, type FacilityMarker } from "./publicFacilityMap";
import type { FacilityLoad } from "../types";

const NAMES: Record<string, string> = {
  school: "School", health: "Health facility", admin: "Administration",
  religious: "Place of worship", market: "Market", water: "Water point",
};
// markets take the public facilities' purple, told from health by a dark outline: vermillion is
// productive use's alone
const COLORS: Record<string, [number, number, number]> = {
  school: [0, 158, 115], health: [204, 121, 167], admin: [230, 159, 0],
  religious: [110, 110, 110], market: [204, 121, 167], water: [0, 114, 178],
};
const OUTLINED = new Set(["market"]);
const OUTLINE: [number, number, number] = [25, 25, 25];
export const facilityColor = (kind: string): [number, number, number] => COLORS[kind] ?? COLORS.admin;
export const facilityOutline = (kind: string): { color: [number, number, number]; width: number } =>
  OUTLINED.has(kind) ? { color: OUTLINE, width: 2 } : { color: [255, 255, 255], width: 1 };
export const facilityKind = (r: FacilityLoad): string => r.facility_class || NAMES[r.kind] || r.kind;
export const facilityLabel = (r: FacilityLoad): string => `${r.label} (${facilityKind(r)})`;
const profileLabel = (r: FacilityLoad): string => r.profile.startsWith("REopt:")
  ? `${r.profile.endsWith("8_7") ? "09:00 to 17:00" : r.profile.endsWith("16_7") ? "06:00 to 22:00" : "24-hour"} daily schedule (REopt)`
  : `${r.kind === "school" ? "School" : "Health facility"} daily profile (RAMP)`;
const reopt = (r: FacilityLoad): boolean => r.profile.startsWith("REopt:");
/** The timing's source without REopt's internal schedule name (FlatLoad_8_7), which
 * `profileLabel` gives in plain words. */
const timingSource = (r: FacilityLoad): string =>
  reopt(r) ? r.profile_source.replace(` ${r.profile.slice("REopt:".length)}`, "") : r.profile_source;

/** A load that one of the tab's facility markers (Demand's map of public facilities) already
 * names: the marker's own facility point, or a marker of the same kind within 25 m of the
 * load's point, the demand step's own distance for a point beside a facility's footprint. */
export function namedByMarker(r: FacilityLoad, markers: FacilityMarker[]): boolean {
  if (r.lon === null || r.lat === null) return false;
  const kind = publicFacilityName(r.kind);
  const cos = Math.cos((r.lat * Math.PI) / 180);
  return markers.some((m) => {
    if (r.id === `facility:${m.id}`) return true;
    if (m.kind !== kind) return false;
    const dx = (m.position[0] - r.lon!) * 111320 * cos;
    const dy = (m.position[1] - r.lat!) * 110574;
    return Math.hypot(dx, dy) <= 25;
  });
}

/** Each load's point in its kind's colour, and its name where no marker names it. Beside the
 * markers, the point is drawn wider, so it rings the facility's marker. */
export function facilityLayers(rows: FacilityLoad[], markers: FacilityMarker[] = []) {
  const located = rows.filter((r) => r.lon !== null && r.lat !== null);
  return [
    new ScatterplotLayer<FacilityLoad>({
      id: "public-facility-loads", data: located, pickable: true,
      getPosition: (r) => [r.lon!, r.lat!], getRadius: markers.length ? 10 : 6, radiusUnits: "pixels",
      getFillColor: (r) => facilityColor(r.kind),
      stroked: true, getLineColor: (r) => facilityOutline(r.kind).color,
      getLineWidth: (r) => facilityOutline(r.kind).width, lineWidthUnits: "pixels", lineWidthMinPixels: 1,
    }),
    new TextLayer<FacilityLoad>({
      id: "public-facility-labels", data: located.filter((r) => !namedByMarker(r, markers)), pickable: true,
      getPosition: (r) => [r.lon!, r.lat!], getText: facilityLabel,
      getSize: 12, getPixelOffset: [markers.length ? 13 : 9, 0], getTextAnchor: "start",
      getColor: [25, 25, 25], background: true, getBackgroundColor: [255, 255, 255, 225],
      // the markers' type, so the map reads as one, and every character a facility's name has
      fontFamily: "sans-serif", fontWeight: 600, characterSet: "auto", backgroundPadding: [3, 2],
    }),
  ];
}

/** Public and critical loads' one map: the public facilities marked and named as Demand draws
 * them, and, where every public facility's load is on (block3.all_public_facilities, off by
 * default), each load beneath them in its kind's colour. With the switch off the map is the
 * markers' alone. */
export function publicTabLayers(markers: FacilityMarker[], loads: FacilityLoad[] = []) {
  return [...(loads.length ? facilityLayers(loads, markers) : []), ...facilityMapLayers(markers)];
}

export function facilityTooltip(r: FacilityLoad): string {
  return `${facilityLabel(r)}\n${fmt(r.kwh_day, 3)} kWh/day\n${r.source}\nTiming: ${profileLabel(r)}\n${r.energy_basis}`;
}

/** The drawer's sources: the timing by the plain name the card uses, then its source. */
export function FacilitySources({ row }: { row: FacilityLoad }) {
  return <>
    <p>Facility: {row.source}.</p>
    <p>Timing: <a href={row.profile_url} target="_blank" rel="noreferrer">{profileLabel(row)}</a>, from {timingSource(row)}{reopt(row) && " (screening estimate)"}.</p>
    <p>Energy: {row.energy_basis}{row.energy_source && <> <a href={row.energy_source} target="_blank" rel="noreferrer">Energy source</a>.</>}</p>
    <p>{row.note}</p>
  </>;
}

export function PublicFacilityLegend({ rows }: { rows: FacilityLoad[] }) {
  return <div data-testid="facility-load-key"><b>Daily load by kind</b>{[...new Set(rows.map((r) => r.kind))].map((kind) => {
    const ring = facilityOutline(kind);
    return <div className="item" key={kind}><i className="swatch dot" data-kind={kind} style={{
      background: `rgb(${facilityColor(kind)})`,
      ...(OUTLINED.has(kind) ? { boxShadow: `0 0 0 ${ring.width}px rgb(${ring.color})` } : {}),
    }} />{NAMES[kind] ?? kind}</div>;
  })}</div>;
}

export function PublicFacilityProfiles({ rows, aggregate }: { rows: FacilityLoad[]; aggregate?: ReactNode }) {
  const [selected, setSelected] = useState(rows[0]?.id ?? "");
  const [sources, setSources] = useState(false);
  const row = rows.find((r) => r.id === selected) ?? rows[0];
  if (!row) return null;
  const missing = rows.filter((r) => r.lon === null || r.lat === null).length;
  return <div data-testid="facility-profiles">
    <p>{rows.length} public facilities carry a load. {rows.length - missing} are labelled on the map.
      {missing > 0 && ` ${missing} have no location yet.`}</p>
    <label>Facility <select value={selected === "all" ? "all" : row.id} onChange={(e) => setSelected(e.target.value)}>
      {aggregate && <option value="all">All facilities by kind</option>}
      {rows.map((r) => <option key={r.id} value={r.id}>{facilityLabel(r)}</option>)}
    </select></label>
    {selected === "all" && aggregate ? aggregate : <>
    <LineChart title={`${row.label}: ${fmt(row.kwh_day, 3)} kWh per day`}
      x={Array.from({ length: 24 }, (_, h) => `${String(h).padStart(2, "0")}:00`)}
      series={[{ label: row.label, values: row.daily_kw, color: "--oi-purple" }]}
      unit="kW" height={120} digits={3} />
    <p className="note">Timing: <a href={row.profile_url} title={timingSource(row)} target="_blank" rel="noreferrer">{profileLabel(row)}</a>{reopt(row) && " (screening estimate)"}.
      {row.place_tag === "user" && <>{" "}Place: user pin <TagChip tag="user" />.</>}
      {" "}Energy: {row.energy_source ? <a href={row.energy_source} title={row.energy_basis} target="_blank" rel="noreferrer">published basis with assumptions</a> : row.tag === "user" ? "user input" : <span title={row.energy_basis}>Not yet sourced</span>} <TagChip tag={row.tag} />.
      {" "}<button className="link" onClick={() => setSources(true)}>Sources and assumptions</button></p>
    {sources && <Drawer title={`${row.label}: sources and assumptions`} onClose={() => setSources(false)}>
      <FacilitySources row={row} />
    </Drawer>}
    </>}
  </div>;
}
