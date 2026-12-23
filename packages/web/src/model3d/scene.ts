// The 3D village view's fixed rules: the camera and its four views, the two building colours, the
// ground's colours from the Network page's own design reading, the two line colours, the greys of
// the base and the terrain's decoder. The view (Village3D.tsx) draws with these and nothing else,
// so the tests here are the look's rules.

import type { DemandBuilding, FC } from "../types";
import { OI, type RGB } from "../pages/legends";
import { customersOf, designOf, indexHomes, reachKind } from "../pages/homesteads";

/** What GET /api/runs/{run_id}/model3d answers (gisele.api.model3d). */
export interface Model3DHeights {
  available: boolean;
  note: string | null;
  ids: string[];
  height_m: number[];
  measured: boolean[];
  counts: { total: number; measured: number; fallback: number };
  tags: { measured: string; fallback: string };
  rule: Record<string, { value: number; unit: string | null; basis: string }>;
  dataset: { id: string; version: string; epoch: string };
}

export interface Model3DTerrain {
  available: boolean;
  note: string;
  exaggeration: number;
  image?: string;
  bounds?: [number, number, number, number];
  min_m?: number | null;
  max_m?: number | null;
  dataset?: { id: string; version: string };
}

export interface Model3D {
  heights: Model3DHeights;
  terrain: Model3DTerrain;
  poles?: { available: boolean; note: string | null; label?: string; count?: number; points?: [number, number, string][] };
  plant?: { available: boolean; note: string | null; field?: GeoJSON.Polygon; rows?: GeoJSON.LineString[]; boxes?: {kind: string; polygon: GeoJSON.Polygon; height_m: number}[] };
  labels?: { available: boolean; note: string | null; items?: ModelLabel[] };
  markers?: { available: boolean; items?: {id: string; lon: number; lat: number}[] };
  donut?: { available: boolean; note: string | null; year?: number; slices?: {name: string; kwh: number; source: string; tag: string}[]; load_kwh?: number };
}

// ------------------------------------------------------------------ camera

/** Close to true isometric's 54.7 degrees; fixed. */
export const PITCH = 55;
/** The four views the turn buttons step through, opening on the first. */
export const BEARINGS = [45, 135, 225, 315] as const;
export const TURN_MS = 300;

/** A bearing as a compass reads it, 0 to 359 (deck holds it in (-180, 180]). */
export function compass(bearing: number): number {
  return ((Math.round(bearing) % 360) + 360) % 360;
}

/** The bearing one quarter turn left (-1) or right (+1). */
export function turn(bearing: number, dir: 1 | -1): number {
  return compass(bearing + 90 * dir);
}

/** No free rotate or tilt by mouse, touch or keyboard; pan and zoom stay. */
export const CONTROLLER = {
  dragPan: true,
  scrollZoom: true,
  doubleClickZoom: true,
  touchZoom: true,
  dragRotate: false,
  touchRotate: false,
  keyboard: { rotateSpeedX: 0, rotateSpeedY: 0 },
} as const;

// ------------------------------------------------------------------ buildings

/** One white for every building, a pale grey roof for one drawn at the storey convention. */
export const BUILDING: RGB = [250, 250, 248];
export const FALLBACK_ROOF: RGB = [214, 214, 210];

export interface Height {
  m: number;
  measured: boolean;
}

/** A building's height by its id; a building the answer does not name is drawn at one
 * storey (the rule's fallback), so the view never draws a footprint flat. */
export function heightsById(h: Model3DHeights | null): (id: string) => Height {
  const by = new Map<string, Height>();
  h?.ids.forEach((id, i) => by.set(id, { m: h.height_m[i], measured: h.measured[i] }));
  const storey = h?.rule.storey_m?.value ?? 3;
  return (id) => by.get(id) ?? { m: storey, measured: false };
}

export function heightText(h: Height, heights: Model3DHeights | null): string {
  if (h.measured) {
    const d = heights?.dataset;
    return `Height ${h.m.toFixed(1)} m, measured: Open Buildings 2.5D Temporal ${d?.epoch.slice(0, 4) ?? ""} (${heights?.tags.measured ?? "proxy"})`;
  }
  return `Height ${h.m.toFixed(1)} m, drawn at 3 m a storey: no measured height (${heights?.tags.fallback ?? "default"})`;
}

// ------------------------------------------------------------------ the ground

export type Ground = "connected" | "not_connected" | "productive" | "public" | "other";

export const GROUND: Record<Ground, { label: string; fill: RGB }> = {
  connected: { label: "a connected household", fill: OI.blue },
  not_connected: { label: "a household not connected", fill: [186, 186, 180] },
  productive: { label: "a productive user", fill: OI.orange },
  public: { label: "a public facility", fill: OI.purple },
  other: { label: "a building that is no customer", fill: [226, 226, 222] },
};

export const GROUND_ORDER: Ground[] = ["connected", "not_connected", "productive", "public", "other"];

type Props = Record<string, unknown>;

/** Each building's ground colour from the same reading of the design the Network page
 * makes: a productive user (block 4's load sits on it) or a public facility first, then a
 * household connected (a drop, or another building of a connected homestead) or not. */
export function groundOf(
  layers: Record<string, FC | undefined>,
  rows: DemandBuilding[],
  block4: unknown,
): (p: Props) => Ground {
  const homes = indexHomes(layers["block2/buildings"]);
  const design = designOf(layers["block7/drops"], layers["block7/unreachable"], layers["block7/not_connected"], rows);
  const c = customersOf(rows, block4);
  return (p) => {
    const id = String(p.id);
    if (c.productive.has(id)) return "productive";
    if (c.institutions.has(id) || String(p.class) === "public") return "public";
    const k = reachKind(p, homes, design);
    if (k === "connected" || k === "member_connected") return "connected";
    if (k === "not_taking_up" || k === "beyond") return "not_connected";
    return "other";
  };
}

/** The ground patch grows each footprint by this much, as a stroke of twice the width. */
export const PATCH_M = 2;

// ------------------------------------------------------------------ lines

/** The MV line in one colour, every LV line (feeders and drops) in another. */
export const MV: RGB = OI.ink;
export const LV: RGB = OI.blue;

// ------------------------------------------------------------------ the base and the ground

/** The base map in greys only: land, water, roads, the rest. */
export const BASE: Record<string, RGB> = {
  land: [236, 236, 233],
  green: [228, 228, 224],
  water: [214, 216, 217],
  road: [250, 250, 249],
  minor: [244, 244, 242],
};
export const BACKGROUND: RGB = [240, 240, 237];

export function isGrey(c: RGB, tol = 4): boolean {
  return Math.max(...c) - Math.min(...c) <= tol;
}

/** The Terrarium decoder with the view's exaggeration in it, measured from the ground's lowest
 * point so the scene sits at the camera's height, not hundreds of metres above it: height =
 * (R*256 + G + B/256 - 32768 - base) * k. Only the relief is drawn, and only it is exaggerated. */
export function terrainDecoder(k: number, base = 0): { rScaler: number; gScaler: number; bScaler: number; offset: number } {
  return { rScaler: 256 * k, gScaler: k, bScaler: k / 256, offset: -(32768 + base) * k };
}

export function terrainText(t: Model3DTerrain | null): string {
  if (!t) return "Terrain: loading";
  if (!t.available) return `Terrain: ${t.note}`;
  return `Terrain ×${t.exaggeration}, Copernicus GLO-30, ${t.note}`;
}

export interface ModelLabel { id: string; kind: string; name: string; icon: string; number: number; lon: number; lat: number; }
