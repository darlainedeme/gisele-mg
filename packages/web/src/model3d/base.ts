// The grey base under the 3D view: the vector tiles behind the style the app's map already loads
// (OpenFreeMap through /api/basemap, no key), found from the style's vector source and its
// TileJSON. Without an answer the view draws on its plain background and says so, as the map does.

import { useEffect, useState } from "react";
import { apiUrl } from "../api";

interface Style {
  sources?: Record<string, { type?: string; url?: string; tiles?: string[] }>;
}

/** The first vector source's tile URL template, or null. */
export async function vectorTiles(styleUrl: string, get: typeof fetch = fetch): Promise<string | null> {
  const style = (await (await get(apiUrl(styleUrl))).json()) as Style;
  const src = Object.values(style.sources ?? {}).find((s) => s.type === "vector");
  if (!src) return null;
  if (src.tiles?.length) return src.tiles[0];
  if (!src.url) return null;
  const tilejson = (await (await get(src.url)).json()) as { tiles?: string[] };
  return tilejson.tiles?.[0] ?? null;
}

/** The map's own words when its basemap does not load (map/MapView.tsx loadStyle). */
export function basemapNote(styleUrl: string, why: string): string {
  const host = new URL(apiUrl(styleUrl), window.location.href).host;
  return `The basemap did not load from ${host} (${why}); a plain background is shown.`;
}

export function useBaseTiles(styleUrl: string | null): { tiles: string | null; note: string | null } {
  const [state, setState] = useState<{ tiles: string | null; note: string | null }>({ tiles: null, note: null });
  useEffect(() => {
    if (!styleUrl) return;
    let live = true;
    vectorTiles(styleUrl)
      .then((tiles) => live && setState({ tiles, note: tiles ? null : basemapNote(styleUrl, "no vector tiles in its style") }))
      .catch((e: unknown) => live && setState({ tiles: null, note: basemapNote(styleUrl, String(e)) }));
    return () => {
      live = false;
    };
  }, [styleUrl]);
  return state;
}
