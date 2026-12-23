// What the map says where a sub-page's own layer is not on it (a visible
// message when a raster fails or is not stored yet, never a blank map). Words alone: the map
// draws them (`MapView`), the page works out which apply (`App`).

import type { LayersState } from "./runLayersPoll";
import type { RunLayer } from "./runLayers";

/** The sub-pages that open with one of the run's layers on, and what a reader calls it. */
export const LAYER_PAGES: Record<string, string> = {
  "context/terrain": "ground height map",
  "context/land-cover": "land cover map",
  "context/trees-and-crops": "tree cover and cropland map",
  "context/people": "population map",
  "context/night-lights": "night lights map",
  "context/wealth": "wealth map",
  "resource/sun": "sun map",
  "resource/wind": "wind map",
  "resource/biomass": "crop and cattle map",
};

/** How a raster the map draws is doing: read again after a failure, or given up on. */
export type RasterState = "retrying" | "failed";

export interface Notice {
  kind: "waiting" | "none" | "lost" | "zoom";
  text: string;
  /** whether a reader can ask again */
  again?: boolean;
}

/** The map's message on a sub-page, or null where its layer is drawn or it has none. */
export function mapNotice(o: {
  scope: string;
  /** whether a run is open */
  run: boolean;
  state: LayersState;
  /** the layers the sub-page shows now, and those it opens with */
  shown: RunLayer[];
  opens: RunLayer[];
  rasters: Record<string, RasterState>;
  zoom: number | null;
}): Notice | null {
  const what = LAYER_PAGES[o.scope];
  const failed = o.shown.filter((l) => o.rasters[l.id]);
  if (failed.length) {
    const names = failed.map((l) => l.title).join(" and ");
    return failed.some((l) => o.rasters[l.id] === "failed")
      ? { kind: "lost", text: `${names} did not load.`, again: true }
      : { kind: "waiting", text: `${names} did not load. Trying again.` };
  }
  if (!what || !o.run) return null;
  if (o.state === "asking") return { kind: "waiting", text: `Loading the ${what}.` };
  if (o.state === "working")
    return { kind: "waiting", text: `The ${what} is being drawn for this run. It appears here by itself.` };
  if (o.state === "lost") return { kind: "lost", text: `The ${what} did not load.`, again: true };
  if (o.state === "none") return { kind: "none", text: `No ${what} is stored for this run.` };
  if (!o.opens.length) return { kind: "none", text: `The ${what} could not be drawn for this run.` };
  // drawn, but the map is further out than every layer shown is drawn at (a 256 px tile's zoom is
  // the map's plus one)
  const rasters = o.shown.filter((l) => l.kind === "raster");
  if (o.zoom !== null && rasters.length && rasters.length === o.shown.length && rasters.every((l) => (o.zoom as number) + 1 < Math.floor(l.min_zoom ?? 0)))
    return { kind: "zoom", text: `Zoom in to see the ${what}.` };
  return null;
}
