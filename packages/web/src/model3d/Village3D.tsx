// The 3D village view: its own deck.gl canvas, never MapLibre's, with a parallel (orthographic)
// camera at a fixed tilt that turns only in quarter turns, the ground from block 5's elevation
// model, OpenFreeMap's vector tiles in greys draped on it, every building white at its height
// standing on it, colour only on the ground under the buildings, and the network draped on the
// ground in two colours. The rules live in scene.ts.

import { useEffect, useMemo, useRef, type MutableRefObject } from "react";
import { fitPadding, type Padding } from "../map/fitPadding";
import {
  AmbientLight,
  Deck,
  DirectionalLight,
  LightingEffect,
  LinearInterpolator,
  MapView,
  WebMercatorViewport,
  type Layer,
  type MapViewState,
  type PickingInfo,
} from "@deck.gl/core";
import { GeoJsonLayer, PathLayer, PolygonLayer, ScatterplotLayer, SolidPolygonLayer } from "@deck.gl/layers";
import { MVTLayer, TerrainLayer } from "@deck.gl/geo-layers";
// deck.gl 9.4 ships the terrain extension as experimental, under its underscore name
import { _TerrainExtension as TerrainExtension } from "@deck.gl/extensions";
// the main-thread terrain parser: deck's default is the worker-only one, and the view loads no workers
import { TerrainLoader } from "@loaders.gl/terrain";
import { contentLayers } from "./layers";
import type { Model3D } from "./scene";
import { apiUrl } from "../api";
import { tooltipStyle } from "../map/tooltip";
import type { FC } from "../types";
import { homeCellColour, type HomeCell } from "./exportImage";
import {
  BACKGROUND,
  BASE,
  BUILDING,
  CONTROLLER,
  FALLBACK_ROOF,
  GROUND,
  LV,
  MV,
  PATCH_M,
  PITCH,
  TURN_MS,
  compass,
  heightText,
  heightsById,
  terrainDecoder,
  type Ground,
  type Model3DHeights,
  type Model3DTerrain,
} from "./scene";

type Props = Record<string, unknown>;
type RGBA = [number, number, number, number];
type Ring = [number, number][];

export interface Village3DProps {
  model?: Model3D | null;
  buildings: FC | undefined;
  mv: FC | undefined;
  feeders: FC | undefined;
  drops: FC | undefined;
  powerHouse: FC | undefined;
  ground: (p: Props) => Ground;
  heights: Model3DHeights | null;
  terrain: Model3DTerrain | null;
  bearing: number;
  fit: [number, number, number, number] | null;
  baseTiles: string | null;
  // Export: the homes as the demand step's 100 m squares, never a building coloured by customer.
  // With them, only the buildings `keep` passes are drawn, and no service drop.
  homes?: HomeCell[] | null;
  keep?: (p: Props) => boolean;
  // set to a function that draws the view once more and hands back a copy of its pixels
  capture?: MutableRefObject<(() => Promise<HTMLCanvasElement | null>) | null>;
  // Walk the line: the branch walked, drawn over the network, and the pole the view is moved to
  walk?: { path: [number, number][]; at: [number, number] | null } | null;
}

interface Footprint {
  id: string;
  polygon: Ring[];
  props: Props;
}

/** Each footprint's rings, a multipolygon split into its parts. */
export function footprints(fc: FC | undefined): Footprint[] {
  const out: Footprint[] = [];
  for (const f of fc?.features ?? []) {
    const props = (f.properties ?? {}) as Props;
    const id = String(props.id ?? "");
    const g = f.geometry as GeoJSON.Geometry | null;
    if (g?.type === "Polygon") out.push({ id, polygon: g.coordinates as Ring[], props });
    if (g?.type === "MultiPolygon") (g.coordinates as Ring[][]).forEach((polygon) => out.push({ id, polygon, props }));
  }
  return out;
}

const LIGHTS = new LightingEffect({
  ambient: new AmbientLight({ color: [255, 255, 255], intensity: 1.15 }),
  sun: new DirectionalLight({ color: [255, 255, 255], intensity: 1.1, direction: [-1, -3, -2] }),
});

// a soft, matte white: the reference's massing model, not a render
const MATERIAL = { ambient: 0.55, diffuse: 0.55, shininess: 6, specularColor: [30, 30, 30] as [number, number, number] };
// the ground barely shaded: enough to read a slope, never a dark facet beside a white house
const GROUND_MATERIAL = { ambient: 0.78, diffuse: 0.14, shininess: 0, specularColor: [0, 0, 0] as [number, number, number] };

const rgba = (c: [number, number, number], a = 255): RGBA => [c[0], c[1], c[2], a];

// the view's own sources, since MapLibre's attribution sits under it
export const ATTRIBUTION =
  "© OpenStreetMap contributors, OpenFreeMap · footprints: Overture Maps Foundation · heights: Google Open Buildings 2.5D Temporal · terrain: Copernicus DEM GLO-30 © DLR, Airbus, ESA";

function baseColour(p: Props): RGBA {
  const layer = String(p.layerName ?? "");
  const cls = String(p.class ?? "");
  if (layer === "water" || layer === "waterway") return rgba(BASE.water);
  if (layer === "transportation") return rgba(["motorway", "trunk", "primary", "secondary", "tertiary"].includes(cls) ? BASE.road : BASE.minor);
  if (layer === "landcover" || layer === "park") return rgba(BASE.green);
  if (layer === "landuse") return rgba(BASE.land);
  return [0, 0, 0, 0]; // buildings, labels and boundaries: the view draws its own or none
}

function initialView(fit: Village3DProps["fit"], width: number, height: number, bearing: number, padding?: Padding): MapViewState {
  const [w, s, e, n] = fit ?? [0, 0, 0, 0];
  const v = new WebMercatorViewport({ width: Math.max(width, 200), height: Math.max(height, 200) }).fitBounds(
    [
      [w, s],
      [e, n],
    ],
    // left of the floating panel in the map-as-canvas frame, as the 2D map fits
    { padding: padding ?? 40 },
  );
  return { longitude: v.longitude, latitude: v.latitude, zoom: v.zoom, pitch: PITCH, bearing };
}

export function Village3D(props: Village3DProps) {
  const box = useRef<HTMLDivElement>(null);
  const deck = useRef<Deck<MapView> | null>(null);
  const view = useRef<MapViewState | null>(null);
  const live = useRef(props);
  live.current = props;
  // a capture waiting for the next frame: the canvas is read inside the frame that drew it
  const pending = useRef<((c: HTMLCanvasElement | null) => void) | null>(null);

  // the canvas, once
  useEffect(() => {
    if (!box.current) return;
    const el = box.current;
    const first = initialView(live.current.fit, el.clientWidth, el.clientHeight, live.current.bearing, fitPadding(el, 40));
    view.current = first;
    const d = new Deck<MapView>({
      parent: el,
      views: new MapView({ id: "village", orthographic: true, controller: CONTROLLER }),
      initialViewState: first,
      effects: [LIGHTS],
      useDevicePixels: true,
      onViewStateChange: ({ viewState }) => {
        view.current = viewState as MapViewState;
        el.dataset.bearing = String(compass((viewState as MapViewState).bearing ?? 0));
        el.dataset.zoom = ((viewState as MapViewState).zoom ?? 0).toFixed(2);
        return viewState;
      },
      getTooltip: (info: PickingInfo) => {
        if (info.layer?.id !== "village-buildings" || !info.object) return null;
        const f = info.object as Footprint;
        const p = live.current;
        const text = heightText(heightsById(p.heights)(f.id), p.heights);
        return { text, style: tooltipStyle(info.x, info.y, el.clientWidth, el.clientHeight) as Record<string, string> };
      },
      // whether every layer has what it draws (the terrain's mesh, the base's tiles): the
      // browser test waits on it in each of the four views
      onAfterRender: () => {
        const done = pending.current;
        if (done) {
          pending.current = null;
          const src = deck.current?.getCanvas() ?? null;
          let copy: HTMLCanvasElement | null = null;
          if (src) {
            copy = document.createElement("canvas");
            copy.width = src.width;
            copy.height = src.height;
            copy.getContext("2d")?.drawImage(src, 0, 0);
          }
          done(copy);
        }
        const layers = (deck.current?.props.layers ?? []) as Layer[];
        const loaded = String(layers.length > 0 && layers.every((l) => l.isLoaded));
        if (el.dataset.loaded !== loaded) {
          el.dataset.loaded = loaded;
          if (loaded === "true") window.dispatchEvent(new Event("gisele:map-settled"));
        }
      },
      // a tile or layer that fails is a blank, never a broken view, and it says so in the console
      onError: (e: Error) => {
        console.warn(`3D view: ${e.message}`);
        return true;
      },
    });
    deck.current = d;
    if (live.current.capture) {
      live.current.capture.current = () =>
        new Promise((resolve) => {
          pending.current = resolve;
          d.redraw("export");
        });
    }
    el.dataset.orthographic = "true";
    el.dataset.pitch = String(PITCH);
    el.dataset.bearing = String(compass(first.bearing ?? 0));
    return () => {
      if (live.current.capture) live.current.capture.current = null;
      pending.current?.(null);
      pending.current = null;
      d.finalize();
      deck.current = null;
    };
  }, []);

  // a quarter turn, from wherever the user has panned and zoomed, the short way round: deck
  // holds the bearing in (-180, 180], so the turn is the signed difference, never 315 to 45
  // the long way
  useEffect(() => {
    const d = deck.current;
    const v = view.current;
    if (!d || !v) return;
    const from = v.bearing ?? 0;
    const delta = ((((props.bearing - from) % 360) + 540) % 360) - 180;
    if (Math.abs(delta) < 0.5) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const next = { ...v, bearing: from + delta };
    d.setProps({
      initialViewState: {
        ...next,
        transitionDuration: reduce ? 0 : TURN_MS,
        transitionInterpolator: new LinearInterpolator(["bearing"]),
      },
    });
    // a jump sends no onViewStateChange, so the view it lands on is kept here, or the next
    // turn would start from the old bearing
    if (reduce) {
      view.current = next;
      if (box.current) box.current.dataset.bearing = String(compass(next.bearing));
    }
  }, [props.bearing]);

  // Walk the line: a pole chosen on the profile brings the view to it, close enough to see the
  // poles either side, keeping the bearing
  const at = props.walk?.at ?? null;
  useEffect(() => {
    const d = deck.current;
    const v = view.current;
    if (!d || !v || !at) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
    const next = { ...v, longitude: at[0], latitude: at[1], zoom: Math.max(v.zoom ?? 0, 17.5) };
    d.setProps({ initialViewState: { ...next, transitionDuration: reduce ? 0 : 600 } });
    view.current = next;
    if (box.current) box.current.dataset.focus = `${at[0].toFixed(6)},${at[1].toFixed(6)}`;
  }, [at?.[0], at?.[1]]);

  // on Export, only the buildings that are no home (public facilities, businesses): the homes show
  // as their 100 m squares
  const shown = useMemo<FC | undefined>(() => {
    const fc = props.buildings;
    if (!fc || !props.keep) return fc;
    const keep = props.keep;
    return { ...fc, features: fc.features.filter((f) => keep((f.properties ?? {}) as Props)) };
  }, [props.buildings, props.keep]);
  const parts = useMemo(() => footprints(shown), [shown]);
  const layers = useMemo(() => {
    const t = props.terrain;
    const onTerrain = Boolean(t?.available && t.image && t.bounds);
    const drape = onTerrain ? { extensions: [new TerrainExtension()], terrainDrawMode: "drape" as const } : {};
    const stand = onTerrain ? { extensions: [new TerrainExtension()], terrainDrawMode: "offset" as const } : {};
    const height = heightsById(props.heights);
    const out: Layer[] = [];
    if (onTerrain && t?.image && t.bounds) {
      out.push(
        new TerrainLayer({
          id: "village-terrain",
          elevationData: apiUrl(t.image),
          bounds: t.bounds,
          elevationDecoder: terrainDecoder(t.exaggeration, t.min_m ?? 0),
          // parsed here, never by a worker fetched from a CDN: no host but this app's
          loaders: [TerrainLoader],
          loadOptions: { worker: false },
          color: BACKGROUND,
          material: GROUND_MATERIAL,
          meshMaxError: 1.5,
          operation: "terrain+draw",
        }),
      );
    }
    if (props.baseTiles) {
      out.push(
        new MVTLayer({
          id: "village-base",
          data: props.baseTiles,
          minZoom: 0,
          maxZoom: 14,
          binary: false,
          loadOptions: { worker: false, mvt: { layerProperty: "layerName" } },
          filled: true,
          stroked: true,
          pointType: "circle",
          getPointRadius: 0,
          getFillColor: (f: GeoJSON.Feature) => baseColour((f.properties ?? {}) as Props),
          getLineColor: (f: GeoJSON.Feature) => baseColour((f.properties ?? {}) as Props),
          lineWidthMinPixels: 1,
          getLineWidth: 4,
          lineWidthUnits: "meters",
          onTileError: () => undefined,
          ...drape,
        }),
      );
    }
    // Export: the homes as squares on the ground, shaded by how many each holds; a square with
    // fewer than 3 shows none
    if (props.homes?.length) {
      out.push(
        new PolygonLayer<HomeCell>({
          id: "village-home-cells",
          data: props.homes,
          getPolygon: (c) => [
            [c.bounds[0], c.bounds[1]],
            [c.bounds[2], c.bounds[1]],
            [c.bounds[2], c.bounds[3]],
            [c.bounds[0], c.bounds[3]],
            [c.bounds[0], c.bounds[1]],
          ],
          filled: true,
          stroked: true,
          getFillColor: (c) => homeCellColour(c, props.homes ?? []),
          getLineColor: [255, 255, 255, 220],
          getLineWidth: 1,
          lineWidthUnits: "pixels",
          ...drape,
        }),
      );
    }
    // the colour under each building, its footprint grown by PATCH_M
    out.push(
      new SolidPolygonLayer<Footprint>({
        id: "village-ground-patches",
        data: parts,
        getPolygon: (f) => f.polygon,
        getFillColor: (f) => rgba(GROUND[props.ground(f.props)].fill, 235),
        updateTriggers: { getFillColor: [props.ground] },
        ...drape,
      }),
    );
    out.push(
      new GeoJsonLayer({
        id: "village-ground-rims",
        data: shown ?? { type: "FeatureCollection", features: [] },
        filled: false,
        stroked: true,
        getLineColor: (f: GeoJSON.Feature) => rgba(GROUND[props.ground((f.properties ?? {}) as Props)].fill, 235),
        getLineWidth: PATCH_M * 2,
        lineWidthUnits: "meters",
        updateTriggers: { getLineColor: [props.ground] },
        ...drape,
      }),
    );
    // the network on the ground: every LV line in one colour, the MV line in another
    const line = (id: string, fc: FC | undefined, colour: [number, number, number], px: number) =>
      fc
        ? [
            new GeoJsonLayer({
              id,
              data: fc,
              stroked: true,
              filled: false,
              getLineColor: rgba(colour, 240),
              getLineWidth: px,
              lineWidthUnits: "pixels",
              ...drape,
            }),
          ]
        : [];
    out.push(...line("village-drops", props.drops, LV, 1), ...line("village-feeders", props.feeders, LV, 3));
    out.push(...line("village-mv", props.mv, MV, 4));
    if (props.powerHouse) {
      out.push(
        new GeoJsonLayer({
          id: "village-power-house",
          data: props.powerHouse,
          pointType: "circle",
          getFillColor: rgba(MV),
          getPointRadius: 7,
          pointRadiusUnits: "pixels",
          ...stand,
        }),
      );
    }
    // the buildings, white at their height, a pale roof where the height is the convention
    out.push(
      new SolidPolygonLayer<Footprint>({
        id: "village-buildings",
        data: parts,
        extruded: true,
        getPolygon: (f) => f.polygon,
        getElevation: (f) => height(f.id).m,
        getFillColor: (f) => rgba(height(f.id).measured ? BUILDING : FALLBACK_ROOF),
        material: MATERIAL,
        pickable: true,
        updateTriggers: { getElevation: [props.heights], getFillColor: [props.heights] },
        ...stand,
      }),
    );
    // on Export, the tags' names would overlap into an unreadable line at the image's size, so
    // they stay on screen only; the ground's colours mark the businesses and public buildings
    const tags = new Set(["village-tags", "village-tag-leaders", "village-tag-icons", "village-item-markers", "village-item-numbers"]);
    out.push(...contentLayers(props.model ?? null, onTerrain).filter((l) => !props.homes || !tags.has(l.id)));
    // the branch walked, over the network, and the chosen pole
    if (props.walk?.path.length) {
      out.push(
        new PathLayer<[number, number][]>({
          id: "village-walk",
          data: [props.walk.path],
          getPath: (p) => p,
          getColor: [240, 228, 66, 255],
          getWidth: 6,
          widthUnits: "pixels",
          ...drape,
        }),
      );
    }
    if (props.walk?.at) {
      out.push(
        new ScatterplotLayer<[number, number]>({
          id: "village-walk-pole",
          data: [props.walk.at],
          getPosition: (p) => [p[0], p[1], 1],
          getRadius: 9,
          radiusUnits: "pixels",
          stroked: true,
          filled: false,
          getLineColor: [0, 0, 0, 255],
          lineWidthMinPixels: 3,
          ...stand,
        }),
      );
    }
    return out;
  }, [props.model, parts, shown, props.homes, props.walk, props.drops, props.feeders, props.mv, props.powerHouse, props.ground, props.heights, props.terrain, props.baseTiles]);

  useEffect(() => {
    if (box.current) box.current.dataset.loaded = "false";
    deck.current?.setProps({ layers });
    // each footprint once: the number of buildings the view draws
    if (box.current) box.current.dataset.layers = layers.map(l => l.id).join(" ");
    if (box.current) box.current.dataset.buildings = String(new Set(parts.map((f) => f.id)).size);
  }, [layers, parts]);

  return (
    <>
      <div ref={box} className="village3d" data-testid="village3d" data-tour="map-scene" />
      <div className="sceneattr" data-reader-keep>{ATTRIBUTION}</div>
    </>
  );
}
