// Around the site draws the way to the nearest town: the run's layers name the nearest settlement
// of the atlas's town size, its people, its distance from the site's edge and the line to it. This
// is the pure part, so it tests without a browser.

import { fmt, fmtGrouped } from "../components/Num";
import type { NearestTown } from "../map/rasterTiles";

export interface TownView {
  path: [number, number][];
  end: [number, number];
  label: string;
  caption: string;
  bounds: [number, number, number, number];
}

function extend(b: [number, number, number, number], [x, y]: number[]): void {
  b[0] = Math.min(b[0], x);
  b[1] = Math.min(b[1], y);
  b[2] = Math.max(b[2], x);
  b[3] = Math.max(b[3], y);
}

function walk(g: GeoJSON.Geometry | null | undefined, f: (p: number[]) => void): void {
  if (!g) return;
  if (g.type === "Point") f(g.coordinates);
  else if (g.type === "LineString" || g.type === "MultiPoint") g.coordinates.forEach(f);
  else if (g.type === "Polygon" || g.type === "MultiLineString") g.coordinates.forEach((r) => r.forEach(f));
  else if (g.type === "MultiPolygon") g.coordinates.forEach((p) => p.forEach((r) => r.forEach(f)));
  else if (g.type === "GeometryCollection") g.geometries.forEach((x) => walk(x, f));
}

/** The town's line, its label and caption, and a view that holds the site and the town; none
 * where the run names no town or the town is inside the site. */
export function townView(t: NearestTown | null | undefined, site: GeoJSON.Geometry | null | undefined): TownView | null {
  if (!t?.line || t.line.coordinates.length < 2 || !(t.distance_km > 0)) return null;
  const path = t.line.coordinates.map((c) => [c[0], c[1]] as [number, number]);
  const km = `${fmt(t.distance_km, t.distance_km < 10 ? 2 : 1)} km`;
  const bounds: [number, number, number, number] = [Infinity, Infinity, -Infinity, -Infinity];
  path.forEach((p) => extend(bounds, p));
  walk(site, (p) => extend(bounds, p));
  return {
    path,
    end: path[path.length - 1],
    label: `${km} to ${t.name}`,
    caption: `Dashed line: the nearest town, ${t.name} (${fmtGrouped(t.people)} people), ${km} from the site's edge.`,
    bounds,
  };
}
