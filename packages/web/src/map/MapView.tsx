import { setLayersSlot, useLayerGroups } from "./onMap";
import { createDrawing } from "./drawing";
import { clearKey, fitPadding } from "./fitPadding";
import type { TwinFeature } from "../twinEdits";
// The map in the centre of every page (walkthrough, the frame). MapLibre draws
// the keyless basemap and the national PMTiles layers; deck.gl draws the run's
// layers (buildings, lines, sections) on top. The map never waits for a job.

import { useEffect, useRef, useState, type ReactNode } from "react";
import maplibregl, {
  type ExpressionSpecification,
  type LngLatBoundsLike,
  type Map as MLMap,
  type StyleSpecification,
} from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { MapboxOverlay } from "@deck.gl/mapbox";
import { registerTourMap } from "../tour/bridge";
import type { Layer, PickingInfo } from "@deck.gl/core";
import { GeoJsonLayer, ScatterplotLayer } from "@deck.gl/layers";
import { Protocol } from "pmtiles";
import { apiHost, apiUrl } from "../api";
import { tooltipStyle } from "./tooltip";
import type { TileLayer } from "../types";
import type { RasterSpec } from "../runLayers";
import { RASTER_WAITS_MS } from "./rasterTiles";
import { classProtocol, classUrl } from "./classTiles";
import type { Notice, RasterState } from "../mapNotice";
import { PLANNED_STATUSES, plannedTileLayers } from "../plannedGrid";
import { useFrame } from "../frame";

/** The map's key: the page's layer toggles, grouped by theme, then the legend, in one box on the
 * map that the reader can collapse. It opens folded on every page: a click opens it, and it folds
 * again when the reader moves to another page or sub-page. Each sub-page switches on the layers it
 * talks about itself. */
function MapKey({ legend, scope }: { legend?: ReactNode; scope?: string }) {
  const [open, setOpen] = useState(false);
  const groups = useLayerGroups();
  // folded again on every move to another page or sub-page: the route on screen, since a
  // sub-page's tab changes the address without a hashchange (history.replaceState)
  useEffect(() => setOpen(false), [scope]);
  // a key with no legend and no layers draws nothing, as the map drew no legend before (the
  // slot then mounts once a page puts its first layer group on the map)
  if (!legend && groups === 0) return null;
  return (
    <div className={`maplegend mapkey${open ? "" : " shut"}`} data-testid="map-key">
      <button className="keyhead" aria-expanded={open} onClick={() => setOpen((o) => !o)} title={open ? "hide the layers and the legend" : "show the layers and the legend"} data-testid="legend-toggle">
        {groups > 0 ? "Layers and legend" : "Legend"}
        <span aria-hidden="true">{open ? " ▾" : " ▸"}</span>
      </button>
      <div className="keybody" hidden={!open}>
        <div className="maplayers" ref={setLayersSlot} />
        {legend}
      </div>
    </div>
  );
}

export type DrawMode = "none" | "polygon" | "point" | "linestring" | "select";
type LonLat = [number, number];
/** Where a search hit sends the map: its point and zoom (a place 14, an address 16,
 * coordinates 15); a new key flies again to the same place. */
export interface FlyTo {
  lon: number;
  lat: number;
  zoom: number;
  key: string;
  // fit these bounds instead, [west, south, east, north] (Home's saved studies)
  bounds?: [number, number, number, number];
  // the closest a bounds fit may come: 12 by default, a town's scale; PV layout's plots ask for a
  // plot's
  maxZoom?: number;
  // fit the bounds beside the map's key when it is open, not under it
  besideKey?: boolean;
}

const FALLBACK_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [
    {
      id: "background",
      type: "background",
      paint: { "background-color": "#eef0ea" },
    },
  ],
};

// the countries with data first, then the continent
const START: Record<string, LngLatBoundsLike> = {
  MOZ: [30.2, -26.9, 40.9, -10.4],
  default: [-18, -35, 52, 38],
};

let protocolAdded = false;
let pmtilesProtocol: Protocol | null = null;

async function loadStyle(
  url: string,
  onError?: (msg: string) => void,
): Promise<StyleSpecification> {
  const ctl = new AbortController();
  const timer = window.setTimeout(() => ctl.abort(), 5000);
  const host = new URL(url, window.location.href).host;
  try {
    const res = await fetch(url, { signal: ctl.signal });
    if (!res.ok) throw new Error(`answered ${res.status}`);
    return (await res.json()) as StyleSpecification;
  } catch (e) {
    // no network to the basemap: the study still works, on a plain background
    const why =
      e instanceof DOMException && e.name === "AbortError"
        ? "no answer in 5 s"
        : String(e);
    // said plainly: only the background is missing, the study's own layers still draw; where it
    // failed goes to the console for whoever reports it
    console.warn(`basemap style from ${host}: ${why}`);
    onError?.("The map's background did not load, so a plain one is shown. The study's own layers still draw.");
    return FALLBACK_STYLE;
  } finally {
    window.clearTimeout(timer);
  }
}

export function bboxOf(
  g: GeoJSON.Geometry,
): [number, number, number, number] | null {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") {
      const [x, y] = c as number[];
      x0 = Math.min(x0, x);
      y0 = Math.min(y0, y);
      x1 = Math.max(x1, x);
      y1 = Math.max(y1, y);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  if (g.type === "GeometryCollection")
    g.geometries.forEach((x) => walk(bboxOf(x)));
  else walk((g as GeoJSON.Polygon).coordinates);
  return Number.isFinite(x0) ? [x0, y0, x1, y1] : null;
}

interface Props {
  styleUrl: string | null;
  country: string | null;
  layers: Layer[];
  tiles: (Omit<TileLayer, "kind"> & { kind: TileLayer["kind"] | "planned" })[];
  showTiles: boolean;
  // the run's own raster layers the open sub-page switches on, by id
  rasters?: RasterSpec[];
  // what the map says where the open sub-page's own layer is not on it, and the reader's Try
  // again; how each raster that failed is doing; the zoom, as it settles
  notice?: Notice | null;
  onAgain?: () => void;
  onRasters?: (states: Record<string, RasterState>) => void;
  onZoom?: (zoom: number) => void;
  // counted up at each Try again: every raster that failed is read once more
  again?: number;
  fitTo: GeoJSON.Geometry | null;
  flyTo?: FlyTo | null;
  drawMode: DrawMode;
  editableFeatures?: TwinFeature[];
  onShape?: (id: string, geometry: GeoJSON.Geometry) => void;
  onDrawn?: (polygon: GeoJSON.Polygon) => void;
  onPoint?: (p: LonLat) => void;
  tooltip?: (info: PickingInfo) => string | null;
  legend?: ReactNode;
  // the page and sub-page on screen, so the map's key folds again when it changes
  scope?: string;
  // the tariff and lens the map is drawn at, bottom left
  drawnAt?: ReactNode;
  busy?: string | null;
  hint?: string | null;
  satellite: { available: boolean; reason: string; tilejson?: string } | null;
  onError?: (msg: string) => void; // a map request failed: shown, never a spinner
  // the view after each move, west, south, east, north and the zoom (the DRE Atlas
  // outlines in view)
  onView?: (bbox: [number, number, number, number], zoom: number) => void;
  // the pointer left the map (onto the legend or off it): deck.gl tells no layer
  onLeave?: () => void;
  // a page's own canvas over the map and its buttons in the map's bar; the map's own Centre, Map
  // and Satellite buttons step aside while it shows
  scene?: ReactNode;
  sceneBar?: ReactNode;
  // a page's own card over the map, bottom left (a study's card from its dot on Home)
  card?: ReactNode;
}


/** The lowest layer drawn over the ground: the run's rasters (`run-`) and the national layers
 * (`tiles-`) both go in under the national lines, so whichever is lowest is where the satellite
 * imagery must sit beneath. */
function lowestOverGround(map: maplibregl.Map): string | undefined {
  return map.getStyle().layers?.find((l) => l.id.startsWith("run-") || l.id.startsWith("tiles-"))?.id;
}

/** Keeps the satellite imagery under the run's rasters and the national layers, whichever was
 * added first: a raster added after the imagery goes in above it, and the imagery added after a
 * raster goes in below it, so a raster the key shows as on is never hidden by Satellite. */
function keepSatelliteUnder(map: maplibregl.Map): void {
  if (!map.getLayer("satellite")) return;
  const layers = map.getStyle().layers ?? [];
  const sat = layers.findIndex((l) => l.id === "satellite");
  const low = lowestOverGround(map);
  const at = layers.findIndex((l) => l.id === low);
  if (low && at >= 0 && at < sat) map.moveLayer("satellite", low);
}
export function MapView(props: Props) {
  const box = useRef<HTMLDivElement>(null);
  const mapRef = useRef<MLMap | null>(null);
  const overlay = useRef<MapboxOverlay | null>(null);
  const layersDrawn = useRef(false);
  const [ready, setReady] = useState(false);
  // the run's rasters: the address each is drawn from, how often each archive was read again
  // after a failure, and the count that reads one again
  const rasterAt = useRef(new Map<string, string>());
  const rasterTries = useRef(new Map<string, number>());
  const rasterState = useRef<Record<string, RasterState>>({});
  const [rasterRetry, setRasterRetry] = useState(0);
  const drawing = useRef<ReturnType<typeof createDrawing> | null>(null);
  const [satellite, setSatellite] = useState(false);
  // frame v4: the map is the canvas; its sources fold into one button, and the basemap's own
  // credit, which its licence requires, stays in sight
  const v4 = useFrame() === "v4";
  const [sources, setSources] = useState(false);
  const [baseCredit, setBaseCredit] = useState("");
  const [satCredit, setSatCredit] = useState("");
  const cb = useRef(props);
  cb.current = props;

  // the map, once
  useEffect(() => {
    if (!box.current || !props.styleUrl) return;
    if (!protocolAdded) {
      pmtilesProtocol = new Protocol();
      maplibregl.addProtocol("pmtiles", pmtilesProtocol.tile);
      maplibregl.addProtocol("classes", classProtocol(pmtilesProtocol));
      protocolAdded = true;
    }
    let disposed = false;
    let map: MLMap | null = null;
    let unregisterTourMap: (() => void) | undefined;
    const observer = new ResizeObserver(() => map?.resize());
    // the map's foot (its credit and its scale) keeps its room: the side column of buttons, hint
    // and legend ends above it, so a long legend scrolls rather than covering the credit (at 390
    // The grid's legend lay over the attribution)
    const footObserver = new ResizeObserver(() => {
      const el = box.current;
      const corners = el ? [...el.querySelectorAll<HTMLElement>(".maplibregl-ctrl-bottom-left, .maplibregl-ctrl-bottom-right")] : [];
      const h = Math.max(0, ...corners.map((c) => c.getBoundingClientRect().height));
      el?.parentElement?.style.setProperty("--map-foot", `${Math.ceil(h)}px`);
    });
    void loadStyle(apiUrl(props.styleUrl), cb.current.onError).then((style) => {
      if (disposed || !box.current) return;
      map = new maplibregl.Map({
        container: box.current,
        style,
        bounds: START[props.country ?? "default"] ?? START.default,
        // the team access key on the requests to the tool's own API: the basemap through
        // /api/basemap, its sprites and glyphs, and the site's layers
        attributionControl: false,
        maxPitch: 0,
        dragRotate: false,
      });
      map.touchZoomRotate.disableRotation();
      map.addControl(
        new maplibregl.NavigationControl({ showCompass: false }),
        "top-right",
      );
      map.addControl(
        new maplibregl.ScaleControl({ unit: "metric" }),
        "bottom-right",
      );
      map.addControl(
        new maplibregl.AttributionControl({
          compact: true,
          // the predicted lines credited by their authors as the lexicon's publisher column writes
          // them, not by a spelling of the dataset (no raw name)
          customAttribution:
            "Overture Maps Foundation, © OpenStreetMap contributors, Arderne et al. (2020)",
        }),
      );
      const deck = new MapboxOverlay({
        interleaved: false,
        layers: [],
        onAfterRender: () => {
          if (!layersDrawn.current && cb.current.layers.every((layer) => layer.isLoaded)) {
            layersDrawn.current = true;
            window.dispatchEvent(new Event("gisele:map-settled"));
          }
        },
        getTooltip: (info: PickingInfo) => {
          const text = cb.current.tooltip?.(info);
          const el = box.current;
          return text
            ? { text, style: tooltipStyle(info.x, info.y, el?.clientWidth ?? 0, el?.clientHeight ?? 0) }
            : null;
        },
      });
      map.addControl(deck);
      overlay.current = deck;
      mapRef.current = map;
      const tourMap = box.current.parentElement;
      if (tourMap) unregisterTourMap = registerTourMap(tourMap, () => Boolean(map?.loaded() && !map.isMoving() && layersDrawn.current));
      map.on("idle", () => window.dispatchEvent(new Event("gisele:map-settled")));
      observer.observe(box.current);
      for (const c of box.current.querySelectorAll(".maplibregl-ctrl-bottom-left, .maplibregl-ctrl-bottom-right")) footObserver.observe(c);
      map.on("load", () => {
        // the basemap's own sources, before any of the run's are added; a source's
        // attribution arrives with its TileJSON, so it is read again as sources load
        const base = Object.keys(map?.getStyle().sources ?? {});
        const credit = () => {
          const credits = base
            .map((id) => (map?.getSource(id) as { attribution?: string } | undefined)?.attribution)
            .filter((a): a is string => Boolean(a));
          setBaseCredit([...new Set(credits)].join(" "));
        };
        credit();
        map?.on("sourcedata", credit);
        setReady(true);
      });
      // where the camera settled, on the map's element, for the scripted checks
      const el = box.current;
      const m = map;
      m.on("moveend", () => {
        const c = m.getCenter();
        el.dataset.center = `${c.lng.toFixed(5)},${c.lat.toFixed(5)}`;
        el.dataset.zoom = m.getZoom().toFixed(2);
      });
      // tiles, glyphs, sprites and PMTiles that fail name their host once each
      const told = new Set<string>();
      map.on("error", (ev: { error?: Error & { url?: string } }) => {
        const url = ev.error?.url;
        const host = url ? new URL(url, window.location.href).host : apiHost;
        if (told.has(host)) return;
        told.add(host);
        cb.current.onError?.(
          `Map data from ${host} did not load (${ev.error?.message ?? "error"}).`,
        );
      });
    });
    return () => {
      disposed = true;
      unregisterTourMap?.();
      observer.disconnect();
      footObserver.disconnect();
      // Terra Draw's adapter removes its own layers from the map, so it stops before the map goes
      drawing.current?.stop();
      drawing.current = null;
      map?.remove();
      mapRef.current = null;
      overlay.current = null;
      setReady(false);
    };
    // the style and start view are read once
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [props.styleUrl]);

  // the run's raster layers: a PMTiles raster source and layer each, added under the national lines
  // and removed when the sub-page no longer shows them
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const wanted = new Map((props.rasters ?? []).map((r) => [`run-${r.id}`, r]));
    for (const layer of map.getStyle().layers ?? []) {
      if (layer.id.startsWith("run-") && !wanted.has(layer.id)) map.removeLayer(layer.id);
    }
    for (const id of Object.keys(map.getStyle().sources ?? {})) {
      if (id.startsWith("run-") && !wanted.has(id)) map.removeSource(id);
    }
    // a raster whose archive is another one (another run's, one drawn again, or one read again
    // after a failure) goes out, and comes back below from its own
    const address = (r: RasterSpec) => {
      const n = rasterTries.current.get(apiUrl(r.url)) ?? 0;
      const url = apiUrl(n ? `${r.url}${r.url.includes("?") ? "&" : "?"}try=${n}` : r.url);
      return r.keep?.length ? classUrl(url, r.keep) : `pmtiles://${url}`;
    };
    for (const [id, r] of wanted) {
      if (!map.getSource(id) || rasterAt.current.get(id) === address(r)) continue;
      if (map.getLayer(id)) map.removeLayer(id);
      map.removeSource(id);
    }
    const under = (map.getStyle().layers ?? []).find((l) => l.id.startsWith("tiles-"))?.id;
    for (const [id, r] of wanted) {
      if (map.getSource(id)) {
        if (map.getLayer(id)) map.setPaintProperty(id, "raster-opacity", r.opacity);
        continue;
      }
      const from = address(r);
      rasterAt.current.set(id, from);
      map.addSource(id, {
        type: "raster",
        url: from,
        tileSize: 256,
        ...(r.minzoom !== undefined ? { minzoom: r.minzoom } : {}),
        ...(r.maxzoom !== undefined ? { maxzoom: r.maxzoom } : {}),
        ...(r.bounds ? { bounds: r.bounds } : {}),
        ...(r.attribution ? { attribution: r.attribution } : {}),
      });
      map.addLayer(
        { id, type: "raster", source: id, paint: { "raster-opacity": r.opacity, ...(r.resampling ? { "raster-resampling": r.resampling } : {}) } },
        under,
      );
    }
    keepSatelliteUnder(map);
    if (box.current) box.current.dataset.runRasters = [...wanted.keys()].map((k) => k.slice(4)).join(",");
  }, [ready, props.rasters, rasterRetry]);

  // a run's raster that fails to load is read again after a wait, from a fresh copy of its archive:
  // the reader keeps an archive's failed first read, and the map keeps its source, so one miss left
  // the raster off until the page was loaded again
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const timers = new Map<string, number>();
    const say = (id: string, state: RasterState | null) => {
      const name = id.slice(4);
      if ((rasterState.current[name] ?? null) === state) return;
      const { [name]: _was, ...rest } = rasterState.current;
      rasterState.current = state ? { ...rest, [name]: state } : rest;
      cb.current.onRasters?.(rasterState.current);
    };
    // a tile of it drawn: whatever failed before, it is on the map now
    const drew = (ev: { sourceId?: string; tile?: unknown; isSourceLoaded?: boolean }) => {
      if (ev.sourceId?.startsWith("run-") && ev.tile) say(ev.sourceId, null);
    };
    const failed = (ev: { sourceId?: string }) => {
      const id = ev.sourceId;
      if (!id?.startsWith("run-") || timers.has(id)) return;
      const spec = cb.current.rasters?.find((r) => `run-${r.id}` === id);
      if (!spec) return;
      const key = apiUrl(spec.url);
      const n = rasterTries.current.get(key) ?? 0;
      if (n >= RASTER_WAITS_MS.length) return say(id, "failed");
      say(id, "retrying");
      timers.set(
        id,
        window.setTimeout(() => {
          timers.delete(id);
          rasterTries.current.set(key, n + 1);
          setRasterRetry((x) => x + 1);
        }, RASTER_WAITS_MS[n]),
      );
    };
    map.on("error", failed);
    map.on("sourcedata", drew);
    return () => {
      map.off("error", failed);
      map.off("sourcedata", drew);
      timers.forEach((t) => window.clearTimeout(t));
    };
  }, [ready]);

  // Try again: each raster given up on is read once more, from a fresh copy
  useEffect(() => {
    if (!props.again) return;
    for (const r of cb.current.rasters ?? []) {
      if (!rasterState.current[r.id]) continue;
      const key = apiUrl(r.url);
      rasterTries.current.set(key, (rasterTries.current.get(key) ?? 0) + 1);
    }
    rasterState.current = {};
    cb.current.onRasters?.({});
    setRasterRetry((x) => x + 1);
  }, [props.again]);

  // national layers as PMTiles
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    for (const t of props.tiles) {
      const id = `tiles-${t.id}`;
      if (!map.getSource(id)) {
        const url = apiUrl(t.url);
        map.addSource(id, {
          type: "vector",
          url: `pmtiles://${url}`,
          attribution: t.attribution,
        });
        if (t.kind === "planned") {
          for (const layer of plannedTileLayers(id, t.layer)) map.addLayer(layer);
        } else {
          const lines: ExpressionSpecification = [
            "match",
            ["geometry-type"],
            ["LineString", "MultiLineString"],
            true,
            false,
          ];
          const colour: ExpressionSpecification = [
            "match",
            ["get", "voltage_class"],
            "HV",
            "#c0392b",
            "MV",
            "#e67e22",
            "LV",
            "#b7950b",
            "#7f8c8d",
          ];
          const width: ExpressionSpecification = [
            "interpolate",
            ["linear"],
            ["zoom"],
            4,
            0.7,
            10,
            1.6,
            14,
            2.6,
          ];
          map.addLayer({
            id: `${id}-modelled`,
            type: "line",
            source: id,
            "source-layer": t.layer,
            filter: ["all", lines, ["==", ["get", "source"], "gridfinder"]],
            paint: {
              "line-color": "#e67e22",
              "line-width": width,
              "line-opacity": 0.7,
              "line-dasharray": [2, 2],
            },
          });
          map.addLayer({
            id: `${id}-lines`,
            type: "line",
            source: id,
            "source-layer": t.layer,
            filter: ["all", lines, ["!=", ["get", "source"], "gridfinder"]],
            paint: {
              "line-color": colour,
              "line-width": width,
              "line-opacity": 0.9,
            },
          });
          map.addLayer({
            id: `${id}-points`,
            type: "circle",
            source: id,
            "source-layer": t.layer,
            minzoom: 8,
            filter: ["==", ["geometry-type"], "Point"],
            paint: {
              "circle-radius": 4,
              "circle-color": "#fff",
              "circle-stroke-color": "#c0392b",
              "circle-stroke-width": 2,
            },
          });
        }
        if (t.kind === "planned") {
          map.addLayer({
            id: `${id}-points`, type: "circle", source: id, "source-layer": t.layer,
            minzoom: 8, filter: ["==", ["get", "feature"], "substation"],
            paint: { "circle-radius": 4, "circle-color": "#fff", "circle-stroke-color": "#c0392b", "circle-stroke-width": 2 },
          });
        }
      }
      for (const suffix of t.kind === "planned" ? [...PLANNED_STATUSES, "points"] : ["modelled", "lines", "points"]) {
        map.setLayoutProperty(
          `${id}-${suffix}`,
          "visibility",
          props.showTiles ? "visible" : "none",
        );
      }
    }
  }, [ready, props.tiles, props.showTiles]);

  // fit to the site when it changes
  const fitKey = props.fitTo ? JSON.stringify(bboxOf(props.fitTo)) : "";
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready || !props.fitTo) return;
    const b = bboxOf(props.fitTo);
    if (b) map.fitBounds(b, { padding: fitPadding(box.current), duration: 600, maxZoom: 17 });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, fitKey]);

  // the full-screen map: the map fills the window, Esc leaves
  const [full, setFull] = useState(false);
  useEffect(() => {
    document.body.classList.toggle("mapfull", full);
    mapRef.current?.resize();
    if (!full) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setFull(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [full]);

  // the view after each move, for a page that draws what is in view
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const tell = () => {
      const b = map.getBounds();
      cb.current.onView?.([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()], map.getZoom());
      cb.current.onZoom?.(map.getZoom());
    };
    map.on("moveend", tell);
    tell();
    return () => {
      map.off("moveend", tell);
    };
  }, [ready]);

  // fly to a search hit at once
  const flyKey = props.flyTo?.key ?? "";
  useEffect(() => {
    const map = mapRef.current;
    const f = props.flyTo;
    if (!map || !ready || !f) return;
    if (f.bounds) {
      const pad = fitPadding(box.current);
      // the key is the map's sibling in its wrapper, drawn over the map's left side
      const key = f.besideKey ? (box.current?.parentElement?.querySelector<HTMLElement>(".mapkey:not(.shut)") ?? null) : null;
      map.fitBounds(f.bounds, { padding: clearKey(pad, box.current, key), duration: 900, maxZoom: f.maxZoom ?? 12 });
    } else map.flyTo({ center: [f.lon, f.lat], zoom: f.zoom, duration: 900, essential: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, flyKey]);

  // Terra Draw owns unfinished shapes, vertex handles and shape dragging.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const instance = createDrawing(map, () => cb.current);
    drawing.current = instance;
    if (box.current) box.current.dataset.drawReady = "true";
    // the shape Terra Draw holds selected, which the browser tests wait on before dragging a
    // vertex: on a slow runner a drag pressed right after the selecting click missed it
    instance.draw.on("select", (id) => { if (box.current) box.current.dataset.selected = String(id); });
    instance.draw.on("deselect", () => { if (box.current) delete box.current.dataset.selected; });
    return () => {
      // the map's own teardown may have stopped it already, before removing the map
      if (drawing.current === instance) {
        instance.stop();
        drawing.current = null;
      }
      if (box.current) box.current.dataset.drawReady = "false";
    };
  }, [ready]);

  useEffect(() => {
    const draw = drawing.current?.draw;
    if (!draw) return;
    const mode = props.drawMode === "none" ? "static" : props.drawMode;
    draw.setMode(mode);
    // the mode Terra Draw is in once this effect has run, which the browser tests wait on:
    // `data-draw-mode` is the page's wish and lands a step before it
    if (box.current) box.current.dataset.terraMode = mode;
  }, [ready, props.drawMode]);

  useEffect(() => {
    drawing.current?.sync(props.editableFeatures ?? []);
  }, [ready, props.editableFeatures]);

  useEffect(() => {
    layersDrawn.current = false;
    overlay.current?.setProps({ layers: props.layers });
    if (box.current && overlay.current) box.current.dataset.editIds = props.layers
      .filter((layer) => layer.id.startsWith("twin-edit-"))
      .map((layer) => layer.id.slice("twin-edit-".length)).join(",");
  }, [ready, props.layers]);

  // the satellite basemap (MapTiler, plain imagery), through this domain's proxy; the
  // raster sits under the national layers and the run's layers, its attribution with it
  useEffect(() => {
    const map = mapRef.current;
    const url = props.satellite?.tilejson;
    if (!map || !ready || !url) return;
    if (!satellite) {
      if (map.getLayer("satellite"))
        map.setLayoutProperty("satellite", "visibility", "none");
      return;
    }
    if (map.getLayer("satellite")) {
      map.setLayoutProperty("satellite", "visibility", "visible");
      return;
    }
    let cancelled = false;
    void fetch(apiUrl(url))
      .then(async (res) => {
        if (!res.ok) throw new Error(`answered ${res.status}`);
        return (await res.json()) as {
          tiles: string[];
          tileSize?: number;
          minzoom?: number;
          maxzoom?: number;
          attribution?: string;
        };
      })
      .then((tj) => {
        if (cancelled || map.getSource("satellite")) return;
        map.addSource("satellite", {
          type: "raster",
          tiles: tj.tiles,
          tileSize: tj.tileSize ?? 512,
          minzoom: tj.minzoom ?? 0,
          maxzoom: tj.maxzoom ?? 20,
          attribution: tj.attribution,
        });
        setSatCredit(tj.attribution ?? "");
        map.addLayer(
          { id: "satellite", type: "raster", source: "satellite" },
          lowestOverGround(map),
        );
      })
      .catch((e) => {
        setSatellite(false);
        cb.current.onError?.(
          `The satellite imagery did not load (${String(e)}).`,
        );
      });
    return () => {
      cancelled = true;
    };
  }, [ready, satellite, props.satellite?.tilejson]);

  return (
    <div
      className={`mapwrap${full ? " full" : ""}${props.drawnAt ? " drawn" : ""}${props.scene ? " scene" : ""}${sources ? " sources-open" : ""}`}
      data-tour="map"
    >
      <div ref={box} className="map" data-draw-mode={props.drawMode} onMouseLeave={() => cb.current.onLeave?.()} />
      {props.scene && <div className="mapscene">{props.scene}</div>}
      {props.drawnAt && <div className="mapdrawn">{props.drawnAt}</div>}
      {props.card && <div className="mapcard">{props.card}</div>}
      {/* the map's buttons, its hint and its legend in one column, so a narrow map (the
          600 px panel of interface v3) never draws one over another */}
      <div className="mapside">
        <div className="mapbar">
          {props.scene && props.sceneBar}
          <button
            hidden={Boolean(props.scene)}
            title="centre the map on the site"
            disabled={!props.fitTo}
            onClick={() => {
              const map = mapRef.current;
              const b = props.fitTo ? bboxOf(props.fitTo) : null;
              if (map && b) map.fitBounds(b, { padding: fitPadding(box.current), duration: 600, maxZoom: 17 });
            }}
          >
            {v4 ? "Back to the site" : "Centre"}
          </button>
          <button
            className={full ? "active" : ""}
            title={full ? "leave full screen (Esc)" : "full-screen map; the top bar shows when the pointer reaches the top edge"}
            onClick={() => setFull(!full)}
          >
            {full ? "Exit full screen" : "Full screen"}
          </button>
          <button
            hidden={Boolean(props.scene)}
            className={satellite ? "" : "active"}
            title="OpenFreeMap vector basemap, no key"
            onClick={() => setSatellite(false)}
          >
            Map
          </button>
          <button
            hidden={Boolean(props.scene)}
            className={satellite ? "active" : ""}
            disabled={!props.satellite?.available}
            title={
              props.satellite?.available
                ? "MapTiler satellite imagery, through this site"
                : `Satellite imagery: ${props.satellite?.reason ?? "not configured"}`
            }
            onClick={() => setSatellite(true)}
          >
            Satellite
          </button>
          {v4 && (
            <button
              className={sources ? "active" : ""}
              aria-expanded={sources}
              title="every source the map draws from, with its licence"
              onClick={() => setSources((o) => !o)}
            >
              Sources
            </button>
          )}
        </div>
        {props.hint && <div className="maphint">{props.hint}</div>}
        {props.notice && !props.scene && (
          <div className="mapnotice" role="status" data-testid="map-notice" data-kind={props.notice.kind}>
            {props.notice.kind === "waiting" && <i className="dot running" aria-hidden="true" />}
            <span>{props.notice.text}</span>
            {props.notice.again && (
              <button className="link" onClick={() => props.onAgain?.()}>
                Try again
              </button>
            )}
          </div>
        )}
        <MapKey legend={props.legend} scope={props.scope} />
      </div>
      {v4 && (satellite ? satCredit : baseCredit) && (
        // the basemap's credit as its source writes it (links included), always in sight
        <div className="mapcredit" dangerouslySetInnerHTML={{ __html: satellite ? satCredit : baseCredit }} />
      )}
      {props.busy && (
        <div className="busy">
          <i className="dot running" /> {props.busy}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ shared layers

export function siteLayer(
  geometry: GeoJSON.Geometry | null,
  id = "site",
): Layer[] {
  if (!geometry) return [];
  return [
    new GeoJsonLayer({
      id,
      data: { type: "Feature", geometry, properties: {} } as GeoJSON.Feature,
      stroked: true,
      filled: true,
      // the polygon in the brand orange (Okabe-Ito #E69F00, UX v2 s9)
      getFillColor: [230, 159, 0, 22],
      getLineColor: [230, 159, 0, 240],
      getLineWidth: 2,
      lineWidthUnits: "pixels",
    }),
  ];
}

export function circlePreview(center: LonLat | null, radiusM: number): Layer[] {
  if (!center) return [];
  return [
    new ScatterplotLayer<LonLat>({
      id: "point-radius",
      data: [center],
      getPosition: (d) => d,
      getRadius: radiusM,
      radiusUnits: "meters",
      stroked: true,
      getFillColor: [15, 110, 140, 25],
      getLineColor: [15, 110, 140, 230],
      lineWidthUnits: "pixels",
      getLineWidth: 2,
    }),
    new ScatterplotLayer<LonLat>({
      id: "point-centre",
      data: [center],
      getPosition: (d) => d,
      getRadius: 5,
      radiusUnits: "pixels",
      getFillColor: [15, 110, 140, 255],
    }),
  ];
}
