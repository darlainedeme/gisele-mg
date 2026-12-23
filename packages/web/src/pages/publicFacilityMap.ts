import { ScatterplotLayer, TextLayer } from "@deck.gl/layers";
import type { CriticalFacility, FC } from "../types";
import { OI, type RGB } from "./legends";

const FACILITY_NAMES: Record<string, string> = {
  school: "School",
  health: "Health facility",
  admin: "Government office",
  religious: "Place of worship",
  market: "Market",
  water: "Water facility",
};

export const PUBLIC_FACILITY_COLOUR = OI.purple;
export const CRITICAL_FACILITY_COLOUR = OI.vermillion;

export function publicFacilityName(kind: unknown): string {
  return FACILITY_NAMES[String(kind)] ?? "Public facility";
}

export interface FacilityMarker {
  id: string;
  position: [number, number];
  name: string;
  kind: string;
  critical: boolean;
  footprint: boolean;
}

export function facilityMarkers(points: FC | undefined, critical: CriticalFacility[] = []): FacilityMarker[] {
  const priority = new Set(critical.filter((f) => f.share > 0).map((f) => f.id));
  return (points?.features ?? []).flatMap(({ geometry, properties: p }) => {
    if (geometry?.type !== "Point" || p.within_site === false) return [];
    const [lon, lat] = geometry.coordinates;
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) return [];
    const id = String(p.id ?? "");
    const kind = publicFacilityName(p.category);
    const name = typeof p.name === "string" ? p.name.trim() || kind : kind;
    return [{ id, position: [lon, lat], name, kind, critical: priority.has(id), footprint: p.from !== "official list, no footprint" }];
  });
}

export function facilityMapLayers(data: FacilityMarker[]) {
  if (!data.length) return [];
  const colour = (d: FacilityMarker): RGB => d.critical ? CRITICAL_FACILITY_COLOUR : PUBLIC_FACILITY_COLOUR;
  return [
    new ScatterplotLayer<FacilityMarker>({
      id: "demand-public-facilities",
      data,
      getPosition: (d) => d.position,
      getFillColor: colour,
      getRadius: 6,
      radiusUnits: "pixels",
      stroked: true,
      getLineColor: [255, 255, 255],
      getLineWidth: 1.5,
      lineWidthUnits: "pixels",
      pickable: true,
    }),
    new TextLayer<FacilityMarker>({
      id: "demand-public-facility-labels",
      data,
      getPosition: (d) => d.position,
      getText: (d) => d.name,
      getSize: 12,
      getColor: OI.ink,
      fontFamily: "sans-serif",
      fontWeight: 600,
      characterSet: "auto",
      maxWidth: 12,
      background: true,
      getBackgroundColor: [255, 255, 255, 235],
      backgroundPadding: [3, 2],
      // Alternate sides and vertical offsets so nearby landmarks have room for their labels.
      getTextAnchor: (_d, { index }) => index % 2 === 0 ? "end" : "start",
      getAlignmentBaseline: (_d, { index }) => index % 4 < 2 ? "bottom" : "top",
      getPixelOffset: (_d, { index }) => [index % 2 === 0 ? -10 : 10, index % 4 < 2 ? -5 : 5],
    }),
  ];
}

export function facilityMapTip(f: FacilityMarker): string {
  return [
    f.name === f.kind ? f.name : `${f.name} · ${f.kind}`,
    f.critical ? "Includes critical services" : null,
    f.footprint ? null : "Building outline unavailable",
  ].filter(Boolean).join("\n");
}
