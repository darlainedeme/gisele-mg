// The MV route along the roads on Context, The grid: its own layer on the map, with a switch, a
// colour and a legend line of its own, and the view that holds the whole route. Before, it was
// drawn with the grid near the site, in the colour of the straight line, and the tab opened framed
// on that straight line, so a route of a hundred kilometres ran off the map and read as missing.
// Pure, so the page and its tests share it.

import type { FC } from "../types";

type Rec = Record<string, unknown>;

/** The route the business model prices by default: to the mapped connection point. */
export const MAIN_ROUTE = "current";

/** The chip that switches the route on the map, and its legend's lines. */
export const ROUTE_CHIP = "MV route along the roads";
export const ROUTE_LEGEND_MAIN = "to the mapped connection point";
export const ROUTE_LEGEND_OTHER = "to the other targets in The MV route";

/** Whether a route feature is the main one. */
export function isMainRoute(p: Rec | null | undefined): boolean {
  return String(p?.key ?? "") === MAIN_ROUTE;
}

/** Whether the layer holds a route besides the main one, for the legend's second line. */
export function hasOtherRoutes(routes: FC | null | undefined): boolean {
  return Boolean(routes?.features.some((f) => !isMainRoute(f.properties as Rec)));
}

/** The view that holds the whole main route and the site, [west, south, east, north]; every
 * route when the layer has no main one; null when there is nothing to frame. */
export function routeBounds(routes: FC | null | undefined, site: GeoJSON.Geometry | null): [number, number, number, number] | null {
  const feats = routes?.features ?? [];
  if (!feats.length) return null;
  const main = feats.filter((f) => isMainRoute(f.properties as Rec));
  const xs: number[] = [];
  const ys: number[] = [];
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number" && typeof c[1] === "number") {
      xs.push(c[0]);
      ys.push(c[1]);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  for (const f of main.length ? main : feats) walk((f.geometry as { coordinates?: unknown } | null)?.coordinates);
  if (!xs.length) return null;
  if (site) walk((site as { coordinates?: unknown }).coordinates);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** What the tab says where the route is not on it yet, from the route step's row in the run:
 * still to come, failed with its reason, or nothing to say. */
export function routeWaitWords(
  run: { status?: string } | null | undefined,
  row: { status?: string; error?: string | null } | null | undefined,
  hasRoute: boolean,
): string | null {
  if (hasRoute || !run) return null;
  if (row?.status === "failed") {
    const why = row.error?.split("\n").slice(-1)[0]?.trim();
    return `The MV route along the roads was not computed in this run${why ? `: ${why}` : "."}`;
  }
  if (row?.status === "done" || row?.status === "cached") return null;
  if (run.status !== "running") return null;
  return "The MV route along the roads appears here and on the map once the power house is placed, early in the run. Until then the map shows the straight line to the nearest line.";
}
