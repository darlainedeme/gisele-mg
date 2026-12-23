// The run's own map layers: every band the raster store holds for the run as PMTiles with a legend,
// and Wealth's 2.4 km cells as vectors, read from `/api/runs/{id}/map-layers`. Each layer names the
// sub-pages that switch it on and those that offer it off; a sub-page draws its own and the map key
// offers the rest. An API without the route, or a run without the part, gives none, and the pages
// draw as before.

import { fmt, fmtShare } from "./components/Num";
import { MAPSPAM_LICENCE } from "./content/licences";
import { RWI_STOPS, rwiHex } from "./rwiMap";

export interface RunLayerLegend {
  type: "ramp" | "classes";
  unit?: string | null;
  span?: string;
  note?: string;
  stops?: { value: number; colour: string }[];
  classes?: { value: number; label: string; colour: string }[];
}

export interface RunLayer {
  id: string;
  layer?: string;
  band?: string;
  projected?: boolean;
  title: string;
  theme: string;
  pages: { page: string; on: boolean }[];
  kind: string;
  url?: string;
  /** the archive's size, which changes when it is drawn again */
  bytes?: number;
  min_zoom?: number;
  max_zoom?: number;
  bounds_wgs84?: [number, number, number, number];
  legend?: RunLayerLegend;
  source?: { dataset?: { id?: string; version?: string } | null; attribution?: string | null; licence?: string | null };
  data?: GeoJSON.FeatureCollection;
  disk?: { radius_km: number };
  /** the colours of the archive drawn, the rest left clear: a page that shows some of a map's
   * classes (Trees and crops, of the land cover map) */
  keep?: string[];
}

export interface RunLayerManifest {
  version?: number;
  status?: string;
  layers: RunLayer[];
}

/** The sub-pages that offer a layer beyond the run's own list, display only: Risks' hazards map
 * offers the land cover map, off, so a reader can see the tree cover the network crosses. */
export const EXTRA_PAGES: Record<string, { page: string; on: boolean }[]> = {
  land_cover: [
    { page: "risks/hazards-on-the-map", on: false },
    // B1: Land cover's tree cover lost has its own sub-page, the land cover map shown on it
    { page: "context/trees-and-crops", on: true },
  ],
  // the Age pyramid drew the outline alone, so a newcomer saw nothing: it opens on the people map
  // People opens on
  population: [{ page: "context/age-and-sex", on: true }],
};

/** One layer as a sub-page offers it: on by default or offered off. */
export interface OfferedLayer {
  layer: RunLayer;
  on: boolean;
}

/** The band a layer read in several opens on, where it is not the last by name: Sun opens on
 * irradiation (GHI), drawn in cells of about 250 m, with PV output (PVOUT), whose cells are about
 * 1 km, offered in the key; one PV output cell fills the view at the page's zoom, so the map read
 * as one flat colour. */
export const OPENS_ON: Record<string, string> = { solar: "GHI" };

/** The land cover classes Trees and crops draws (ESA WorldCover's codes): tree cover, cropland,
 * mangroves. */
const TREES_AND_CROPS = new Set([10, 40, 95]);

/** Trees and crops' own map (it drew the land cover map whole, so the two pages looked
 * alike): the land cover map's tree cover and cropland, its other classes left clear. */
export function treesAndCrops(l: RunLayer): RunLayer {
  const classes = (l.legend?.classes ?? []).filter((c) => TREES_AND_CROPS.has(c.value));
  // no class to pick by: the whole map, under its own name
  if (!classes.length) return { ...l, title: `${l.title} (the same map as Land cover)` };
  return {
    ...l,
    id: "land_cover-trees-and-crops",
    title: "Tree cover and cropland, from the land cover map",
    legend: { ...(l.legend as RunLayerLegend), classes, note: "The land cover map's other classes are left clear." },
    keep: classes.map((c) => c.colour),
  };
}

/** Wealth's cells in the country map's own colours (rwiMap.ts), poorer in purple to wealthier in
 * yellow: the red to green the server sends is pale at the index's middle, where most places
 * are, and faded into the map. The index and its error are the server's, unchanged. */
export function wealthLook(l: RunLayer): RunLayer {
  return {
    ...l,
    legend: l.legend && { ...l.legend, stops: RWI_STOPS },
    data: l.data && {
      ...l.data,
      features: l.data.features.map((f) =>
        typeof f.properties?.rwi === "number" ? { ...f, properties: { ...f.properties, colour: rwiHex(f.properties.rwi) } } : f,
      ),
    },
  };
}

/** A layer as a sub-page draws it. */
function asDrawn(l: RunLayer, scope: string): RunLayer {
  if (l.layer === "wealth" && l.kind === "vector") return wealthLook(l);
  if (l.layer === "land_cover" && scope === "context/trees-and-crops") return treesAndCrops(l);
  return l;
}

/** The layers the sub-page `scope` ("context/terrain") offers, its own first. Of a layer read
 * in several bands (night lights by year, built-up land by epoch), only the last observed band
 * is on by default, or the band `OPENS_ON` names; the others are offered off, so the map never
 * stacks the years. */
export function layersFor(manifest: RunLayerManifest | null | undefined, scope: string): OfferedLayer[] {
  if (!manifest?.layers?.length) return [];
  const here = manifest.layers
    .map((l) => ({ layer: l, page: [...(l.pages ?? []), ...(EXTRA_PAGES[l.layer ?? ""] ?? [])].find((p) => p.page === scope) }))
    .filter((x): x is { layer: RunLayer; page: { page: string; on: boolean } } => Boolean(x.page));
  // the band each layer shows by default: its last observed one, a projected band only where
  // nothing else is observed
  const lead = new Map<string, RunLayer>();
  for (const { layer } of here) {
    const key = layer.layer ?? layer.id;
    const best = lead.get(key);
    const rank = (l: RunLayer) => [l.projected ? 0 : 1, String(l.band ?? "") === OPENS_ON[key] ? 1 : 0, String(l.band ?? "")] as const;
    if (!best) lead.set(key, layer);
    else {
      const [a, b] = [rank(layer), rank(best)];
      if (a[0] > b[0] || (a[0] === b[0] && (a[1] > b[1] || (a[1] === b[1] && a[2] > b[2])))) lead.set(key, layer);
    }
  }
  const offered = here.map(({ layer, page }) => ({ layer: asDrawn(layer, scope), on: page.on && lead.get(layer.layer ?? layer.id) === layer }));
  return [...offered.filter((o) => o.on), ...offered.filter((o) => !o.on)];
}

/** A raster layer as the map draws it: its tiles, zooms and bounds. */
export interface RasterSpec {
  id: string;
  url: string;
  opacity: number;
  /** "nearest" draws each cell as a block of one colour when the map is zoomed past the
   * archive's own zoom, rather than blurring neighbouring cells together */
  resampling?: "nearest" | "linear";
  minzoom?: number;
  maxzoom?: number;
  bounds?: [number, number, number, number];
  attribution?: string;
  /** the archive's colours drawn, the rest left clear */
  keep?: string[];
}

/** The resource layers whose cells are coarse beside the page's zoom and whose values vary little
 * around a site: drawn near opaque, each cell as a block, with their cell size and the key's
 * spread in words. */
export const RESOURCE_LAYERS = new Set(["solar", "wind"]);

/** Each resource band's cell, from its source's published grid: the Global Wind Atlas's 250 m
 * (`mirror/wind.py`), and the Global Solar Atlas's about 250 m for irradiation and about 1 km for
 * PV output, which the archives' deepest zooms (10 and 8) agree with. */
const CELLS: Record<string, string> = { wind: "250 m", "solar/GHI": "about 250 m", "solar/PVOUT": "about 1 km" };

/** What the key says under a resource layer's colours: its cell size, and how far apart the
 * key's two ends are, as the report's P04 caption words it. Null for any other layer. */
export function resourceWords(l: RunLayer): string | null {
  if (!RESOURCE_LAYERS.has(l.layer ?? "")) return null;
  const cell = CELLS[`${l.layer}/${l.band ?? ""}`] ?? CELLS[l.layer ?? ""];
  const parts: string[] = [];
  if (cell) parts.push(`Its cells are ${cell} across, so close up each one shows as a block of one colour.`);
  const stops = l.legend?.type === "ramp" ? (l.legend.stops ?? []) : [];
  const lo = stops[0]?.value;
  const hi = stops[stops.length - 1]?.value;
  if (stops.length >= 2 && lo > 0 && hi > lo) {
    const pct = (100 * (hi - lo)) / lo;
    parts.push(
      `Across the area drawn, the key's two ends are ${fmt(pct, 1)}% apart` +
        (pct < 10 ? ", so the colours stretch a small difference." : "."),
    );
  }
  return parts.length ? parts.join(" ") : null;
}

/** The archive's address, with its size as its version: a browser keeps an archive's bytes for
 * a day, and one drawn again under the same name is another file. */
export function archiveUrl(l: RunLayer): string | null {
  if (l.kind !== "raster" || !l.url) return null;
  return l.bytes ? `${l.url}?v=${l.bytes}` : l.url;
}

export function rasterSpec(l: RunLayer): RasterSpec | null {
  const url = archiveUrl(l);
  if (!url) return null;
  const resource = RESOURCE_LAYERS.has(l.layer ?? "");
  return {
    id: l.id,
    url,
    // hillshade under the rest, drawn faint; a band at three quarters, so the outline shows; a
    // resource band near opaque, so its colours read as the key's
    opacity: l.layer === "hillshade" ? 0.45 : resource ? 0.9 : 0.75,
    ...(resource ? { resampling: "nearest" as const } : {}),
    minzoom: l.min_zoom,
    maxzoom: l.max_zoom,
    bounds: l.bounds_wgs84,
    attribution: l.source?.attribution ?? undefined,
    ...(l.keep?.length ? { keep: l.keep } : {}),
  };
}

/** Spherical area of a feedstock cell, whose boundary follows meridians and parallels. */
function cellAreaHa(geometry: GeoJSON.Geometry | undefined): number | undefined {
  if (geometry?.type !== "Polygon") return undefined;
  const [ring] = geometry.coordinates;
  if (!ring || ring.length < 4) return undefined;
  const radians = Math.PI / 180;
  const earthRadiusM = 6371008.8;
  let sum = 0;
  for (let i = 1; i < ring.length; i++) {
    const [fromLon, fromLat] = ring[i - 1];
    const [toLon, toLat] = ring[i];
    sum += (toLon - fromLon) * radians * (Math.sin(fromLat * radians) + Math.sin(toLat * radians));
  }
  const hectares = (Math.abs(sum) * earthRadiusM ** 2) / (2 * 10_000);
  return Number.isFinite(hectares) ? hectares : undefined;
}

/** The biomass cell's hover. Undefined lets the page handle other layers. */
export function feedstockTooltip(layer: RunLayer | undefined, cell: GeoJSON.Feature | undefined): string | null | undefined {
  if (layer?.id !== "feedstock-cereals" && layer?.id !== "feedstock-cattle") return undefined;
  const value = cell?.properties?.value;
  if (typeof value !== "number" || !Number.isFinite(value)) return null;

  const cereals = layer.id === "feedstock-cereals";
  const cropUnit = value === 1 ? "tonne" : "tonnes";
  const amount = cereals
    ? `This cell records ${fmt(value, 2)} ${cropUnit} of cereal a year, as reported.`
    : `This cell has an estimated ${fmt(value, 2)} head of cattle.`;
  const area = cellAreaHa(cell?.geometry);
  const share = cell?.properties?.in_disk;
  const radius = layer.disk?.radius_km;
  const circle = typeof radius === "number" && Number.isFinite(radius) ? `the ${fmt(radius, 1)} km circle` : "the circle";
  return [
    amount,
    area !== undefined && `This cell covers ${fmt(area, 1)} hectares.`,
    typeof share === "number" && Number.isFinite(share) && `${fmtShare(share)} of this cell lies inside ${circle} the reading counts.`,
    cereals && MAPSPAM_LICENCE,
  ].filter(Boolean).join("\n");
}

/** Crops' cell's hover: what MapSPAM records in it, its largest crops first. */
export function cropTooltip(layer: RunLayer | undefined, cell: GeoJSON.Feature | undefined): string | null | undefined {
  if (layer?.layer !== "crops") return undefined;
  const t = cell?.properties?.t_yr;
  if (typeof t !== "number") return null;
  const top = (cell?.properties?.top_crops ?? []) as { crop: string; t_yr: number }[];
  return [
    `This cell, about 9 km across, records ${fmt(t, 0)} tonnes of crops a year.`,
    top.length ? `Largest: ${top.map((c) => `${c.crop} ${fmt(c.t_yr, 0)} t`).join(", ")}.` : "",
    MAPSPAM_LICENCE,
  ].filter(Boolean).join("\n");
}

const CROP_RAMP = ["#f7fcb9", "#addd8e", "#41ab5d", "#006837"];

/** The crops MapSPAM records around the site as a layer of Trees and crops, from the cells the
 * server already sends with the page's figures (`crops.layer`), offered off: a cell is about
 * 9 km across, so one can cover the whole view. */
export function cropLayer(crops: { layer?: GeoJSON.FeatureCollection; attribution?: string; licence?: string } | null | undefined): RunLayer | null {
  const cells = crops?.layer?.features ?? [];
  if (!cells.length) return null;
  const top = Math.max(...cells.map((f) => Number(f.properties?.t_yr) || 0));
  const colour = (t: number) => CROP_RAMP[Math.min(CROP_RAMP.length - 1, Math.floor((top > 0 ? t / top : 0) * CROP_RAMP.length))];
  return {
    id: "crops-mapspam",
    layer: "crops",
    title: "Crops grown (MapSPAM 2020), cells of about 9 km",
    theme: "land",
    kind: "vector",
    pages: [{ page: "context/trees-and-crops", on: false }],
    data: {
      type: "FeatureCollection",
      features: cells.map((f) => ({ ...f, properties: { ...f.properties, colour: colour(Number(f.properties?.t_yr) || 0) } })),
    },
    legend: {
      type: "ramp",
      unit: "t",
      span: "all crops in a cell, tonnes a year; one cell can cover the whole view",
      stops: CROP_RAMP.map((c, i) => ({ value: Math.round((top * i) / (CROP_RAMP.length - 1)), colour: c })),
    },
    source: { attribution: crops?.attribution, licence: crops?.licence },
  };
}

/** A hex colour as deck.gl's RGBA. */
export function rgba(hex: string | undefined, alpha = 150): [number, number, number, number] {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/i.exec(hex ?? "");
  return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16), alpha] : [153, 153, 153, alpha];
}
