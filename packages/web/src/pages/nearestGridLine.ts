import { bboxOf } from "../map/MapView";
import type { FC } from "../types";

type XY = [number, number];
type Segment = [XY, XY];
type Bounds = [number, number, number, number];

const cross = (a: XY, b: XY): number => a[0] * b[1] - a[1] * b[0];
const delta = (a: XY, b: XY): XY => [a[0] - b[0], a[1] - b[1]];

function projectOn(p: XY, [a, b]: Segment): XY {
  const [dx, dy] = delta(b, a);
  const d = dx * dx + dy * dy;
  if (d === 0) return a;
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / d));
  return [a[0] + t * dx, a[1] + t * dy];
}

function intersection([a, b]: Segment, [c, d]: Segment): XY | null {
  const ab = delta(b, a);
  const cd = delta(d, c);
  const span = cross(ab, cd);
  if (!span) return null;
  const ac = delta(c, a);
  const t = cross(ac, cd) / span;
  const u = cross(ac, ab) / span;
  return t >= 0 && t <= 1 && u >= 0 && u <= 1 ? [a[0] + t * ab[0], a[1] + t * ab[1]] : null;
}

const segments = (path: XY[]): Segment[] => path.slice(1).map((p, i) => [path[i], p]);

function inRing([x, y]: XY, ring: Segment[]): boolean {
  let inside = false;
  for (const [[ax, ay], [bx, by]] of ring) {
    if ((ay > y) !== (by > y) && x < ax + (bx - ax) * (y - ay) / (by - ay)) inside = !inside;
  }
  return inside;
}

function lines(g: GeoJSON.Geometry): GeoJSON.Position[][] {
  if (g.type === "LineString") return [g.coordinates];
  if (g.type === "MultiLineString") return g.coordinates;
  if (g.type === "GeometryCollection") return g.geometries.flatMap(lines);
  return [];
}

export interface GridLineMeasure {
  ends: Segment;
  distanceKm: number;
  bounds: Bounds;
  line: string;
}

/** The straight gap from the site to the closest line in the run's nearby grid layer. Work in a
 * local projection so north-south and east-west gaps are comparable at the site's latitude. */
export function nearestGridLine(site: GeoJSON.Geometry | null, ...layers: (FC | undefined)[]): GridLineMeasure | null {
  if (!site || (site.type !== "Polygon" && site.type !== "MultiPolygon")) return null;
  const siteBounds = bboxOf(site);
  if (!siteBounds) return null;
  const lonScale = Math.cos((siteBounds[1] + siteBounds[3]) * Math.PI / 360);
  const project = ([lon, lat]: GeoJSON.Position): XY => [lon * lonScale, lat];
  const unproject = ([x, y]: XY): XY => [x / lonScale, y];
  const polygons = (site.type === "Polygon" ? [site.coordinates] : site.coordinates).map((p) =>
    p.map((ring) => segments(ring.map(project))),
  );
  const boundaries = polygons.flat(2);
  let nearest: { a: XY; b: XY; distance: number; path: GeoJSON.Position[]; properties: FC["features"][number]["properties"] } | undefined;
  for (const feature of layers.flatMap((l) => l?.features ?? [])) {
    if (!feature.geometry) continue;
    for (const path of lines(feature.geometry)) {
      if (path.length < 2) continue;
      const update = (a: XY, b: XY) => {
        const distance = Math.hypot(...delta(a, b));
        if (!nearest || distance < nearest.distance) nearest = { a, b, distance, path, properties: feature.properties };
      };
      const points = path.map(project);
      const start = points[0];
      if (polygons.some(([outer, ...holes]) => outer && inRing(start, outer) && !holes.some((h) => inRing(start, h)))) {
        update(start, start);
      } else {
        for (const line of segments(points)) {
          for (const edge of boundaries) {
            const hit = intersection(edge, line);
            if (hit) update(hit, hit);
            else {
              for (const p of edge) update(p, projectOn(p, line));
              for (const p of line) update(projectOn(p, edge), p);
            }
          }
        }
      }
      if (nearest?.distance === 0) break;
    }
    if (nearest?.distance === 0) break;
  }
  if (!nearest) return null;
  const [w, s, e, n] = bboxOf({ type: "LineString", coordinates: nearest.path }) ?? siteBounds;
  const { source, status } = nearest.properties;
  const line = status === "planned" ? "planned grid line"
    : status === "under_construction" ? "grid line under construction"
    : status === "under_study" ? "grid line under study"
    : source === "gridfinder" ? "predicted grid line" : "mapped grid line";
  return {
    ends: [unproject(nearest.a), unproject(nearest.b)],
    distanceKm: nearest.distance * (6371.0088 * Math.PI / 180),
    bounds: [Math.min(w, siteBounds[0]), Math.min(s, siteBounds[1]), Math.max(e, siteBounds[2]), Math.max(n, siteBounds[3])],
    line,
  };
}
