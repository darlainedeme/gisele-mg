// A run's raster layers on the map: the background pass draws each band the run
// reads into a PMTiles archive with a legend, and lists them at GET /api/runs/{id}/map-layers. A
// page draws one as a deck.gl layer through usePageMap, like any other layer, so the shared map
// needs no change: each 256 px tile is read from the archive by HTTP range and laid on its square.
// Nothing here computes: a tile is a drawing of the source's own band.

import { TileLayer } from "@deck.gl/geo-layers";
import { BitmapLayer } from "@deck.gl/layers";
import { FetchSource, PMTiles } from "pmtiles";
import { apiUrl } from "../api";
import { archiveUrl, type RunLayer, type RunLayerManifest } from "../runLayers";

/** The nearest town: the nearest settlement of the atlas's town size to the site's
 * edge, with the straight line from the edge to it; no line where the town is inside the site.
 * The manifest carries it beside its layers. */
export interface NearestTown {
  name: string;
  people: number;
  distance_km: number;
  line: GeoJSON.LineString | null;
  rule?: string;
  source?: string;
}

/** The manifest as the Results map reads it: its layers (`runLayers`) and the nearest town. */
export type MapLayers = RunLayerManifest & { nearest_town?: NearestTown | null };
export type MapLayer = RunLayer;

/** The waits before a raster that failed to load is read again, then no more (a read that failed
 * once left its raster off the map until the page was loaded again). */
export const RASTER_WAITS_MS = [2000, 5000, 15_000];

const ARCHIVES = new Map<string, PMTiles>();

/** The archive at an API path, opened once per page load. */
function archive(path: string): PMTiles {
  let pm = ARCHIVES.get(path);
  if (!pm) {
    pm = new PMTiles(new FetchSource(apiUrl(path)));
    ARCHIVES.set(path, pm);
  }
  return pm;
}

/** A tile of the archive, read again from the start where a read fails: an archive keeps the
 * failure of its first read for as long as it is open, so a failed one is opened anew. */
async function tileOf(path: string, x: number, y: number, z: number, signal?: AbortSignal): Promise<ArrayBuffer | null> {
  for (let i = 0; ; i++) {
    const pm = archive(path);
    try {
      const r = await pm.getZxy(z, x, y, signal);
      return r?.data && !signal?.aborted ? r.data : null;
    } catch (e) {
      if (signal?.aborted) return null;
      if (ARCHIVES.get(path) === pm) ARCHIVES.delete(path);
      if (i >= RASTER_WAITS_MS.length) throw e;
      await new Promise<void>((done) => window.setTimeout(done, RASTER_WAITS_MS[i]));
    }
  }
}

/** A raster layer of the manifest as a deck.gl layer: its tiles from the archive, each image on
 * its own square, nothing drawn outside the band's bounds or below its first zoom. The Results
 * map draws every layer of the run in its own key, so it draws them itself; a sub-page's own
 * layers go through the map's rasters (App, `runLayers.rasterSpec`). */
export function rasterTileLayer(l: RunLayer, id = `raster-${l.id}`): TileLayer<ImageBitmap | null> | null {
  const url = archiveUrl(l);
  if (!url) return null;
  return new TileLayer<ImageBitmap | null>({
    id,
    tileSize: 256,
    minZoom: l.min_zoom ?? 0,
    maxZoom: l.max_zoom ?? 14,
    extent: l.bounds_wgs84,
    getTileData: async ({ index, signal }) => {
      const data = await tileOf(url, index.x, index.y, index.z, signal);
      return data ? createImageBitmap(new Blob([data])) : null;
    },
    renderSubLayers: (props) => {
      const image = props.data as ImageBitmap | null;
      if (!image) return null;
      const [[w, s], [e, n]] = props.tile.boundingBox;
      return new BitmapLayer({ id: props.id, image, bounds: [w, s, e, n], opacity: props.opacity, pickable: false });
    },
  });
}
