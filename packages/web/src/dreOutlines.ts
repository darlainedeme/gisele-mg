// Built on the DRE Atlas, every polygon (Site: "List every atlas polygon the outline contains (a
// small table or map), with ids and key figures"). The run's `/dre` panel names the settlements the
// outline touches, with the share of each one's buildings inside; the atlas's outlines come from
// `/api/dre/settlements` over the site's box. This module is the pure part (which outlines to draw,
// their colours and words), so it tests without a browser.

import { fmt } from "./components/Num";
import type { RGB } from "./pages/legends";
import type { DrePanel } from "./types";

export type Overlap = NonNullable<DrePanel["overlaps"]>[number] & { atlas_population?: number | null };

// contained (at least half of its buildings inside, the route's "site" role) in the outline's
// own dark ink, a settlement it only touches in grey
export const CONTAINED: RGB = [42, 36, 32];
export const TOUCHED: RGB = [153, 153, 153];

/** The site's box, [west, south, east, north], padded a little so an outline on its edge is in. */
export function boxOf(geom: GeoJSON.Geometry | null | undefined, pad = 0.002): [number, number, number, number] | null {
  if (!geom) return null;
  const xs: number[] = [];
  const ys: number[] = [];
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number" && typeof c[1] === "number") {
      xs.push(c[0]);
      ys.push(c[1]);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  if (geom.type === "GeometryCollection") geom.geometries.forEach((g) => walk("coordinates" in g ? g.coordinates : []));
  else walk(geom.coordinates);
  if (!xs.length) return null;
  return [Math.min(...xs) - pad, Math.min(...ys) - pad, Math.max(...xs) + pad, Math.max(...ys) + pad];
}

/** The atlas outlines of the settlements the run's outline touches, each carrying its overlap
 * (role, share inside, counts), the contained ones last so they draw on top. */
export function outlinesOf(fc: GeoJSON.FeatureCollection | null | undefined, overlaps: Overlap[] | null | undefined): GeoJSON.Feature[] {
  if (!fc?.features?.length || !overlaps?.length) return [];
  const by = new Map(overlaps.map((o) => [o.dre_id, o]));
  const seen = new Set<string>();
  const out: GeoJSON.Feature[] = [];
  for (const f of fc.features) {
    const id = String(f.properties?.geohash ?? "");
    const o = by.get(id);
    if (!o || seen.has(id)) continue;
    seen.add(id);
    out.push({ ...f, properties: { ...f.properties, overlap: o } });
  }
  return out.sort((a, b) => Number(isContained(a)) - Number(isContained(b)));
}

const overlapOf = (f: GeoJSON.Feature): Overlap | undefined => (f.properties as { overlap?: Overlap } | null)?.overlap;
const isContained = (f: GeoJSON.Feature): boolean => overlapOf(f)?.role === "site";

export function outlineColor(f: GeoJSON.Feature): RGB {
  return isContained(f) ? CONTAINED : TOUCHED;
}

/** What the table and the hover say a settlement is to the outline. */
export function roleWords(o: Pick<Overlap, "role">): string {
  return o.role === "site" ? "contained" : "touched";
}

/** One settlement in the map's hover. */
export function outlineTip(f: GeoJSON.Feature): string | null {
  const o = overlapOf(f);
  if (!o) return null;
  const people = typeof o.atlas_population === "number" ? `, ${fmt(o.atlas_population, 0)} people` : "";
  const where =
    o.role === "site"
      ? `contained: ${fmt(o.inside_share * 100, 0)}% of its buildings inside the outline`
      : `touched: ${fmt(o.inside_share * 100, 0)}% of its buildings inside the outline`;
  return `${o.name} (settlement atlas record ${o.dre_id})\n${fmt(o.atlas_buildings, 0)} buildings in the atlas${people}\n${where}`;
}

/** How many of the settlements have an outline drawn, said only when some are missing (a site
 * too large for one read of the atlas). */
export function drawnWords(drawn: number, total: number): string | null {
  if (!total || drawn >= total) return null;
  return drawn ? `The map draws ${fmt(drawn, 0)} of the ${fmt(total, 0)} outlines; zoom in on the site for the rest.` : null;
}
