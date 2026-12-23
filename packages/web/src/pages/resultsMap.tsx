// Page 10, the Results map, its first sub-page Map: every layer the study made, on one map,
// read-only, grouped by theme. The toggles live on the map, in its key, and the key opens
// folded. The panel lists what each layer holds and links to the sub-page that explains
// it; a link only moves the reader, it never starts a computation. The 3D model is the page's other
// mode, its next sub-page.
//
// Nothing here is computed: each layer is one the run stored (GET /api/runs/{id}/layers/...),
// read once by the study with its step, and drawn the way the page that explains it draws it.
// The one exception is the demand squares, the demand step's download, read only when the reader
// switches that layer on, as Demand reads it.

import { useMemo, useSyncExternalStore, type ReactNode } from "react";
import { GeoJsonLayer } from "@deck.gl/layers";
import { PathStyleExtension } from "@deck.gl/extensions";
import type { Layer, PickingInfo } from "@deck.gl/core";
import type { PageProps } from "../App";
import { fmt, fmtGrouped } from "../components/Num";
import { DrawnAt, offerDrawn, OFFER } from "../drawnAt";
import { Parts, ScrollBox } from "../components/ui";
import { siteLayer } from "../map/MapView";
import { OnMap } from "../map/onMap";
import { PlannedHere } from "../components/Planned";
import { PAGE_DEF, tabsOf, type MainPage } from "../pagedefs";
import { rasterTileLayer, type MapLayer, type MapLayers } from "../map/rasterTiles";
import { useRunLayers } from "../useRunLayers";
import type { Study } from "../study";
import type { FC } from "../types";
import { powerHouse, type Rec } from "./common";
import { demandCells, type DesignDay, type DrawnCell } from "./demandCells";
import { heatColor, heatLayers, heatTooltip, useDemandDownload } from "./demandHeat";
import { withOwnHydro } from "./hydroSizing";
import { CLASS, OI, gridColor, hex, type RGB } from "./legends";
import { Legend, SITE_POINTS, kindPoints, points, usePageMap, type RGBA } from "./maps";
import { DROP, feederColour, feederSwatch } from "./networkColours";
import { networkLineText } from "./networkDisplay";
import { schemeDrawing, schemeLayers, schemeLegend, type SchemeDrawing } from "./schemeDrawing";
import { riskDefs, useRiskRegister } from "./riskLayers";
import { DRAWS, FileLinks, filesOf, layerWords, notDrawn, unreadWords, useStoredLayers, versionWords } from "./storedLayers";
import { stepLabel } from "../stepOutputs";

/** The themes, in the order of the left menu's groups. */
export const THEMES = [
  { id: "place", title: "The place" },
  { id: "community", title: "The community" },
  { id: "demand", title: "Demand and productive use" },
  { id: "resource", title: "Site and resource" },
  { id: "network", title: "The network" },
  // the hazards Risks draws on its map, from the run's risk register (riskLayers.ts)
  { id: "risks", title: "Risks and hazards" },
  // what the run read from satellites and open data, drawn by the background pass
  { id: "open", title: "From satellites and open data" },
] as const;
export type ThemeId = (typeof THEMES)[number]["id"];

type Swatch = [string, string, ("box" | "line" | "dash" | "dot")?];

/** What a layer is drawn from: the run's stored layers, and what a few of them need beside. */
export interface Ctx {
  L: Record<string, FC>;
  site: GeoJSON.Geometry | null;
  // the power house's points, the pick's or block 5's (common.powerHouse)
  ph: FC | undefined;
  // the hydro scheme the supply step costed, drawn as Supply draws it
  drawing: SchemeDrawing | null;
  // the demand squares, once read
  heat: ReturnType<typeof demandCells>;
  // the national grid tiles the server holds for the site's country
  tiles: boolean;
}

export interface ResultLayer {
  id: string;
  theme: ThemeId;
  title: string;
  // what one sees, in a few words, for the panel's list
  holds: (c: Ctx) => string;
  // shown when the page opens (the reader's choice holds after that)
  on: boolean;
  // where it comes from, in the lexicon's plain words (each licence is on Settings, Data and
  // licences), or the study's own work
  source: string;
  // the sub-page that explains it
  where: { page: MainPage; tab: string; words: string };
  has: (c: Ctx) => boolean;
  build: (c: Ctx) => Layer[];
  legend: (c: Ctx) => Swatch[];
  // a feature's hover, by the deck layer's id
  tip?: (p: Rec, layer: string) => string | null;
  // the deck layers it draws, when not just rm-<id> (its hover is found by them)
  ids?: string[];
}

const n = (fc: FC | undefined) => fc?.features.length ?? 0;
const has = (...keys: string[]) => (c: Ctx) => keys.some((k) => n(c.L[k]) > 0);
const plural = (k: number, one: string, many = `${one}s`) => `${fmtGrouped(k)} ${k === 1 ? one : many}`;
const words = (s: unknown) => String(s ?? "").replace(/_/g, " ");

/** A line layer's length in km, along its segments (the haversine on WGS84). */
export function lengthKm(fc: FC | undefined): number {
  let m = 0;
  const seg = (a: number[], b: number[]) => {
    const r = Math.PI / 180;
    const dLat = (b[1] - a[1]) * r;
    const dLon = (b[0] - a[0]) * r;
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[1] * r) * Math.cos(b[1] * r) * Math.sin(dLon / 2) ** 2;
    return 2 * 6371008.8 * Math.asin(Math.sqrt(h));
  };
  const walk = (line: number[][]) => {
    for (let i = 1; i < line.length; i++) m += seg(line[i - 1], line[i]);
  };
  for (const f of fc?.features ?? []) {
    const g = f.geometry;
    if (g?.type === "LineString") walk(g.coordinates as number[][]);
    else if (g?.type === "MultiLineString") (g.coordinates as number[][][]).forEach(walk);
  }
  return m / 1000;
}

const km = (fc: FC | undefined) => {
  const k = lengthKm(fc);
  return `${fmt(k, k < 10 ? 1 : 0)} km`;
};

const fill = (c: RGB, a: number): RGBA => [...c, a];

/** Every layer the Results map can draw, by theme, in the order the key lists them. */
export const RESULT_LAYERS: ResultLayer[] = [
  // ---- the place
  {
    id: "site",
    theme: "place",
    title: "The site's outline",
    holds: () => "the area the study covers",
    on: true,
    source: "your outline",
    where: { page: "site", tab: "pick", words: "Site, Pick" },
    has: (c) => c.site !== null,
    build: (c) => siteLayer(c.site, "rm-site"),
    legend: () => [["the site's outline", hex(OI.orange), "line"]],
  },
  {
    id: "protected",
    theme: "place",
    title: "Protected areas",
    holds: (c) => plural(n(c.L["block1/protected"]), "protected area"),
    on: true,
    source: "Land use and reserves (open maps)",
    where: { page: "context", tab: "flags", words: "Context, Flags" },
    has: has("block1/protected"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-protected",
        data: c.L["block1/protected"],
        filled: true,
        stroked: true,
        getFillColor: fill(OI.green, 40),
        getLineColor: fill(OI.green, 200),
        getLineWidth: 1.5,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [["protected area", hex(OI.green)]],
    tip: (p) => `Protected area: ${String(p.name ?? p.class ?? "unnamed")}`,
  },
  {
    id: "grid",
    theme: "place",
    title: "The grid near the site",
    holds: (c) => {
      const fs = c.L["block1/grid"]?.features ?? [];
      const subs = fs.filter((f) => ["substation", "transformer"].includes(String((f.properties as Rec).feature))).length;
      const lines = fs.filter((f) => /Line/.test(f.geometry?.type ?? "")).length;
      return [lines ? `${plural(lines, "line")}, mapped or predicted` : "", subs ? plural(subs, "substation") : ""].filter(Boolean).join(", ") || plural(fs.length, "feature");
    },
    on: true,
    source: "Mapped lines (crowdsourced) and predicted lines (estimated from night lights)",
    where: { page: "context", tab: "the-grid", words: "Context, The grid" },
    has: has("block1/grid"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-grid",
        data: c.L["block1/grid"],
        stroked: true,
        filled: true,
        lineWidthUnits: "pixels",
        getLineWidth: (f: GeoJSON.Feature) => ((f.properties as Rec).source === "osm" ? 3 : 2),
        getLineColor: (f: GeoJSON.Feature) => fill(gridColor(f.properties as Rec), 230),
        getFillColor: (f: GeoJSON.Feature) => fill(gridColor(f.properties as Rec), 255),
        pointType: "circle",
        getPointRadius: 5,
        pointRadiusUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [
      ["HV line", hex(OI.vermillion), "line"],
      ["MV line, mapped", hex(OI.blue), "line"],
      ["MV line, predicted (an estimate)", hex(OI.vermillion), "dash"],
      ["substation", hex(OI.purple), "dot"],
    ],
    tip: (p) => {
      const kv = p.voltage_kv ? `${String(p.voltage_kv)} kV` : "voltage not tagged";
      const from = p.source === "osm" ? "crowdsourced map of existing lines" : p.source === "gridfinder" ? "predicted lines" : words(p.source);
      return `${words(p.feature ?? "line")} · ${words(p.voltage_class)} · ${kv} · ${from}${p.name ? ` · ${String(p.name)}` : ""}`;
    },
  },
  {
    id: "national",
    theme: "place",
    title: "The national grid, existing and planned",
    holds: () => "the country's lines, as Context draws them",
    on: false,
    source: "Grid lines, mapped, predicted and officially reported, and planned lines",
    where: { page: "context", tab: "the-grid", words: "Context, The grid" },
    has: (c) => c.tiles,
    // drawn by the map itself, from the national tiles (showTiles)
    build: () => [],
    legend: () => [["national grid lines", hex(OI.blue), "line"]],
  },
  {
    id: "route",
    theme: "place",
    title: "The route to the grid",
    holds: (c) => plural(n(c.L["grid_route/routes"]), "route"),
    on: false,
    source: "this study's route along the roads and paths (open maps)",
    where: { page: "context", tab: "the-grid", words: "Context, The grid" },
    has: has("grid_route/routes"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-route",
        data: c.L["grid_route/routes"],
        stroked: true,
        lineWidthUnits: "pixels",
        getLineWidth: (f: GeoJSON.Feature) => ((f.properties as Rec).key === "current" ? 4 : 2),
        getLineColor: (f: GeoJSON.Feature) => fill(OI.ink, (f.properties as Rec).key === "current" ? 220 : 90),
        pickable: true,
      }),
    ],
    legend: () => [
      ["route to today's connection point", hex(OI.ink), "line"],
      ["routes to the other points", "rgba(42,36,32,0.35)", "line"],
    ],
    tip: (p) => `Route to the ${String(p.label ?? "grid")}${typeof p.route_km === "number" ? `: ${fmt(p.route_km, 1)} km` : ""}`,
  },
  // ---- the community
  {
    id: "buildings",
    theme: "community",
    title: "Buildings by type",
    holds: (c) => plural(n(c.L["block2/buildings"]), "building"),
    on: true,
    source: "Buildings (Microsoft, Google and open maps); their types estimated",
    where: { page: "community", tab: "buildings-by-type", words: "Community, Buildings by type" },
    has: has("block2/buildings"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-buildings",
        data: c.L["block2/buildings"],
        filled: true,
        stroked: true,
        getFillColor: (f: GeoJSON.Feature) => fill(CLASS[String((f.properties as Rec).class)] ?? CLASS.other, 215),
        getLineColor: (f: GeoJSON.Feature) => ((f.properties as Rec).lit ? fill(OI.orange, 255) : ([60, 60, 60, 60] as RGBA)),
        getLineWidth: (f: GeoJSON.Feature) => ((f.properties as Rec).lit ? 1.5 : 0.5),
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: (c) => {
      const seen = new Set((c.L["block2/buildings"]?.features ?? []).map((f) => String((f.properties as Rec).class)));
      return [
        ...Object.entries(CLASS)
          .filter(([k]) => seen.has(k))
          .map(([k, col]): Swatch => [k, hex(col)]),
        ["lit at night (orange edge)", hex(OI.orange), "line"],
      ];
    },
    tip: (p) => {
      const hh = Number(p.households ?? 0);
      const area = typeof p.area_m2 === "number" ? ` · ${fmt(p.area_m2, 0)} m²` : "";
      const name = p.facility_name ? ` · ${String(p.facility_name)}` : "";
      return `Building · ${words(p.class)}, ${words(p.subtype)}${name}${hh ? ` · ${plural(hh, "household")}` : ""}${area}${p.lit ? " · lit at night" : ""}`;
    },
  },
  {
    id: "homesteads",
    theme: "community",
    title: "Homesteads",
    holds: (c) => plural(n(c.L["block2/homesteads"]), "homestead"),
    on: false,
    source: "Homes (estimated from buildings)",
    where: { page: "community", tab: "homesteads-and-households", words: "Community, Homesteads and households" },
    has: has("block2/homesteads"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-homesteads",
        data: c.L["block2/homesteads"],
        filled: false,
        stroked: true,
        getLineColor: (f: GeoJSON.Feature) => ((f.properties as Rec).dropped ? ([120, 120, 120, 170] as RGBA) : fill(OI.green, 200)),
        getLineWidth: 1.25,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [["homestead outline", hex(OI.green), "line"]],
    tip: (p) =>
      `Homestead of ${plural(Number(p.buildings ?? 0), "building")} · ${plural(Number(p.households ?? 0), "household")}${p.dropped ? " · dropped by the calibration to the census" : ""}`,
  },
  {
    id: "meters",
    theme: "community",
    title: "Meters",
    holds: (c) => `${plural(n(c.L["block2/meters"]), "meter")}, one per homestead`,
    on: false,
    source: "Homes (estimated from buildings)",
    where: { page: "community", tab: "homesteads-and-households", words: "Community, Homesteads and households" },
    has: has("block2/meters"),
    build: (c) => points("rm-meters", c.L["block2/meters"], OI.ink, 3),
    legend: () => [["a homestead's meter", hex(OI.ink), "dot"]],
    tip: (p) => `A homestead's meter, on its building nearest a road · ${plural(Number(p.households ?? 0), "household")}`,
  },
  {
    id: "facilities",
    theme: "community",
    title: "Public facilities",
    holds: (c) => plural(n(c.L["block2/facilities"]) + n(c.L["block2/institutions"]), "facility", "facilities"),
    on: true,
    source: "Schools and health facilities (national lists), places (open maps)",
    where: { page: "community", tab: "public-facilities", words: "Community, Public facilities" },
    has: has("block2/facilities", "block2/institutions"),
    ids: ["rm-institutions", "rm-facilities"],
    build: (c) => [
      ...(c.L["block2/institutions"]
        ? [
            new GeoJsonLayer({
              id: "rm-institutions",
              data: c.L["block2/institutions"],
              filled: true,
              stroked: true,
              getFillColor: fill(OI.purple, 40),
              getLineColor: fill(OI.purple, 220),
              getLineWidth: 1.5,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...points("rm-facilities", c.L["block2/facilities"], OI.purple, 6),
    ],
    legend: () => [
      ["school, health facility and other public place", hex(OI.purple), "dot"],
      ["its compound", "rgba(204,121,167,0.35)"],
    ],
    tip: (p, layer) =>
      layer === "rm-institutions"
        ? `The compound of a ${words(p.kind)} · ${plural(Number(p.buildings ?? 0), "building")}`
        : `${p.name ? `${String(p.name)} · ` : ""}${words(p.category)}${p.class ? `, ${words(p.class)}` : ""}${p.from ? ` · from the ${String(p.from)}` : ""}`,
  },
  {
    id: "water",
    theme: "community",
    title: "Water points",
    holds: (c) => plural(n(c.L["block2/water_points"]), "water point"),
    on: true,
    source: "Places and mapped infrastructure (open maps)",
    where: { page: "community", tab: "public-facilities", words: "Community, Public facilities" },
    has: has("block2/water_points"),
    build: (c) => points("rm-water", c.L["block2/water_points"], OI.sky, 6),
    legend: () => [["water point", hex(OI.sky), "dot"]],
    tip: (p) => `Water point${p.name ? ` · ${String(p.name)}` : ""}`,
  },
  {
    id: "roads",
    theme: "community",
    title: "Roads and tracks",
    holds: (c) => `${plural(n(c.L["block2/roads"]), "road")}, ${km(c.L["block2/roads"])}`,
    on: false,
    source: "Roads and paths (open maps)",
    where: { page: "community", tab: "buildings-by-type", words: "Community, Buildings by type" },
    has: has("block2/roads"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-roads",
        data: c.L["block2/roads"],
        stroked: true,
        getLineColor: [120, 112, 104, 200],
        getLineWidth: 2,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [["road or track", "rgb(120,112,104)", "line"]],
    tip: (p) => `Road · ${words(p.class)}${p.name ? ` · ${String(p.name)}` : ""}${p.surface ? ` · ${words(p.surface)}` : ""}`,
  },
  {
    id: "lines",
    theme: "community",
    title: "Power lines mapped in the village",
    holds: (c) => `${plural(n(c.L["block2/existing_lines"]), "line")}, ${km(c.L["block2/existing_lines"])}`,
    on: true,
    source: "Mapped infrastructure (crowdsourced)",
    where: { page: "context", tab: "served-today", words: "Context, Served today" },
    has: has("block2/existing_lines"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-lines",
        data: c.L["block2/existing_lines"],
        stroked: true,
        getLineColor: fill(OI.blue, 220),
        getLineWidth: 2,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [["power line mapped today", hex(OI.blue), "line"]],
    tip: (p) => `Power line mapped today${p.voltage ? ` · ${String(p.voltage)}` : ""}${p.name ? ` · ${String(p.name)}` : ""}`,
  },
  {
    id: "sections",
    theme: "community",
    title: "Survey sections",
    holds: (c) => plural(n(c.L["block2/sections"]), "section"),
    on: false,
    source: "this study's survey sections",
    where: { page: "community", tab: "survey-sections", words: "Community, Survey sections" },
    has: has("block2/sections"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-sections",
        data: c.L["block2/sections"],
        filled: true,
        stroked: true,
        getFillColor: fill(OI.sky, 25),
        getLineColor: fill(OI.ink, 160),
        getLineWidth: 1.5,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [["survey section", "rgba(42,36,32,0.6)", "line"]],
    tip: (p) => `Section ${Number(p.section ?? 0) + 1}: ${plural(Number(p.buildings ?? 0), "building")}, ${plural(Number(p.households ?? 0), "household")}`,
  },
  // ---- demand and productive use
  {
    id: "productive",
    theme: "demand",
    title: "Businesses and productive users",
    holds: (c) => plural(n(c.L["block4/loads"]), "business", "businesses"),
    on: true,
    source: "Places (shops, clinics) on open maps, and this study's candidates",
    where: { page: "productive", tab: "what-exists-today", words: "Productive use, What exists today" },
    has: has("block4/loads"),
    build: (c) => points("rm-productive", c.L["block4/loads"], OI.orange, 6),
    legend: () => [["business or productive user", hex(OI.orange), "dot"]],
    tip: (p) =>
      `${String(p.type_name ?? p.name ?? words(p.activity ?? p.type_id) ?? "Business")}${typeof p.daily_kwh === "number" ? ` · ${fmt(p.daily_kwh, 1)} kWh a day` : ""}${
        typeof p.rated_kw === "number" ? ` · ${fmt(p.rated_kw, 2)} kW rated` : ""
      }${String(p.status ?? "").startsWith("existing") ? " · found on the ground" : p.status ? " · a candidate" : ""}`,
  },
  {
    id: "heat",
    theme: "demand",
    title: "Where the load sits",
    holds: (c) => (c.heat ? `${plural(c.heat.cells.length, "square")} of ${fmt(c.heat.cellM)} m` : "squares of the demand step, read when switched on"),
    on: false,
    source: "this study's demand estimate",
    where: { page: "demand", tab: "the-day-and-the-year", words: "Demand, The day and the year" },
    has: (c) => c.L["block2/buildings"] !== undefined,
    build: (c) => (c.heat ? heatLayers(c.heat).map((l) => l.clone({ id: `rm-${l.id}` })) : []),
    legend: (c) =>
      c.heat
        ? [
            ["a quiet square", hex(heatColor(0))],
            ["the busiest square", hex(heatColor(1))],
          ]
        : [["reading the demand squares", hex(heatColor(0.5))]],
  },
  // ---- site and resource
  {
    id: "powerhouse",
    theme: "resource",
    title: "The power house's site and the load centre",
    holds: () => "the plot the study chose, and where the load is centred",
    on: true,
    source: "this study's siting",
    where: { page: "resource", tab: "power-house-and-plots", words: "Site and resource, Power house and plots" },
    has: (c) => n(c.ph) > 0,
    build: (c) => kindPoints("rm-points", c.ph, SITE_POINTS),
    ids: ["rm-points"],
    legend: () => [
      ["the power house", hex(OI.ink), "dot"],
      ["the load centre", hex(OI.sky), "dot"],
    ],
    tip: (p) => (p.kind === "load_centre" ? "The load centre" : `The power house${p.source ? ` · ${String(p.source)}` : ""}`),
  },
  {
    id: "plots",
    theme: "resource",
    title: "Candidate plots",
    holds: (c) => plural(n(c.L["block5/plots"]), "plot"),
    on: false,
    source: "this study's siting, on land cover (ESA) and ground height (30 m)",
    where: { page: "resource", tab: "power-house-and-plots", words: "Site and resource, Power house and plots" },
    has: has("block5/plots"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-plots",
        data: c.L["block5/plots"],
        filled: true,
        stroked: true,
        getFillColor: fill(OI.orange, 50),
        getLineColor: fill(OI.vermillion, 220),
        getLineWidth: 1.5,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [["candidate plot", hex(OI.vermillion), "line"]],
    tip: (p) =>
      `Candidate plot${p.rank ? `, rank ${String(p.rank)}` : ""}${typeof p.area_m2 === "number" ? ` · ${fmt(p.area_m2, 0)} m²` : ""}${p.landcover ? ` · ${words(p.landcover)}` : ""}`,
  },
  {
    id: "hydro",
    theme: "resource",
    title: "The hydro scheme",
    holds: (c) => plural(c.drawing?.parts.length ?? 0, "part"),
    on: true,
    source: "Global river data and ground height (30 m), this study's layout",
    where: { page: "resource", tab: "water", words: "Site and resource, Water" },
    has: (c) => (c.drawing?.parts.length ?? 0) > 0,
    build: (c) => schemeLayers(c.drawing).map((l) => l.clone({ id: `rm-${l.id}` })),
    legend: (c) => schemeLegend(c.drawing),
  },
  // ---- the network
  {
    id: "power",
    theme: "network",
    title: "The power house",
    holds: () => "where the network starts",
    on: true,
    source: "this study's network design",
    where: { page: "network", tab: "design", words: "Network, Design" },
    has: has("block7/power_house"),
    build: (c) => points("rm-power-house", c.L["block7/power_house"], OI.ink, 8),
    ids: ["rm-power-house"],
    legend: () => [["the power house", hex(OI.ink), "dot"]],
    tip: (p) => `The power house${typeof p.feeders === "number" ? ` · ${plural(p.feeders, "feeder")}` : ""}`,
  },
  {
    id: "mv",
    theme: "network",
    title: "Medium-voltage line",
    holds: (c) => km(c.L["block7/mv_line"]),
    on: true,
    source: "this study's network design",
    where: { page: "network", tab: "design", words: "Network, Design" },
    has: has("block7/mv_line"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-mv-line",
        data: c.L["block7/mv_line"],
        stroked: true,
        getLineColor: fill(OI.ink, 230),
        getLineWidth: 5,
        extensions: [new PathStyleExtension({ dash: true })],
        getDashArray: [4, 2],
        dashJustified: true,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [["medium-voltage line", hex(OI.ink), "dash"]],
  },
  {
    id: "lv",
    theme: "network",
    title: "Low-voltage feeders",
    holds: (c) => `${plural(new Set((c.L["block7/backbone"]?.features ?? []).map((f) => (f.properties as Rec).feeder)).size, "feeder")}, ${km(c.L["block7/backbone"])}`,
    on: true,
    source: "this study's network design",
    where: { page: "network", tab: "feeders", words: "Network, Feeders" },
    has: has("block7/backbone"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-backbone",
        data: c.L["block7/backbone"],
        stroked: true,
        getLineColor: (f: GeoJSON.Feature) => fill(feederColour(Number((f.properties as Rec).feeder ?? 0)), 240),
        getLineWidth: 3,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: (c) => [
      ["low-voltage feeder, one colour each", feederSwatch((c.L["block7/backbone"]?.features ?? []).map((f) => Number((f.properties as Rec).feeder ?? 0))), "line"],
    ],
  },
  {
    id: "drops",
    theme: "network",
    title: "Service drops",
    holds: (c) => `${plural(n(c.L["block7/drops"]), "drop")}, ${km(c.L["block7/drops"])}`,
    on: true,
    source: "this study's network design",
    where: { page: "network", tab: "design", words: "Network, Design" },
    has: has("block7/drops"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-drops",
        data: c.L["block7/drops"],
        stroked: true,
        getLineColor: fill(DROP, 200),
        getLineWidth: 1,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [["service drop", hex(DROP), "line"]],
  },
  {
    id: "transformers",
    theme: "network",
    title: "Pole transformers",
    holds: (c) => plural(n(c.L["block7/transformers"]), "transformer"),
    on: true,
    source: "this study's network design",
    where: { page: "network", tab: "lv-or-mv", words: "Network, LV or MV" },
    has: has("block7/transformers"),
    build: (c) => points("rm-transformers", c.L["block7/transformers"], OI.purple, 7),
    legend: () => [["pole transformer", hex(OI.purple), "dot"]],
  },
  {
    id: "left-out",
    theme: "network",
    title: "Buildings the network leaves out",
    holds: (c) => plural(n(c.L["block7/not_connected"]) + n(c.L["block7/unreachable"]), "building"),
    on: false,
    source: "this study's network design",
    where: { page: "network", tab: "checks", words: "Network, Checks" },
    has: has("block7/not_connected", "block7/unreachable"),
    build: (c) => [
      ...points("rm-unreachable", c.L["block7/unreachable"], OI.vermillion, 5),
      ...points("rm-not-connected", c.L["block7/not_connected"], OI.vermillion, 5),
    ],
    legend: () => [["left out: beyond reach or above the cost cap", hex(OI.vermillion), "dot"]],
  },
  {
    id: "pruned",
    theme: "network",
    title: "Connections changed at the adjusted tariff",
    holds: (c) => plural(n(c.L["affordability/pruned"]), "connection"),
    on: false,
    source: "this study's tariff adjustment",
    where: { page: "network", tab: "design", words: "Network, Design" },
    has: has("affordability/pruned"),
    build: (c) => [
      new GeoJsonLayer({
        id: "rm-pruned",
        data: c.L["affordability/pruned"],
        stroked: true,
        getLineColor: (f: GeoJSON.Feature) => fill((f.properties as Rec).change === "added" ? OI.green : OI.vermillion, 255),
        getLineWidth: 4,
        lineWidthUnits: "pixels",
        pickable: true,
      }),
    ],
    legend: () => [
      ["removed at the adjusted tariff", hex(OI.vermillion), "line"],
      ["added at the adjusted tariff", hex(OI.green), "line"],
    ],
  },
];

// the satellite and open-data layers in the lexicon's plain words, by the raster store's layer
const OPEN_TITLE: Record<string, string> = {
  elevation: "Ground height",
  hillshade: "Relief shading",
  land_cover: "Land cover",
  land_use: "Land use",
  population: "Population grid (WorldPop)",
  population_ghsl: "Population grid (EU global map)",
  built_up: "Built-up area (EU global map)",
  night_lights: "Night-time lights",
  electrification: "Estimated share of homes with light",
  solar: "Solar resource (Global Solar Atlas)",
  wind: "Wind resource (Global Wind Atlas)",
  wealth: "Relative wealth (estimated)",
  feedstock_cereals: "Cereal production, 2020 (MapSPAM)",
  feedstock_cattle: "Cattle, 2015 (GLW4)",
};

// the biomass reading's feedstock cells: what each counts, for the hover and for a layer that holds
// none ("no cattle recorded here in GLW4", never a 0-to-0 legend); their values are the source's
// own, before the reading's ratios a layer whose largest cell holds under half a unit holds none
const FEEDSTOCK: Record<string, { noun: string; unit: string; none: string }> = {
  feedstock_cereals: { noun: "Cereals", unit: "t a year, as reported", none: "no cereal production recorded here in MapSPAM 2020: under half a tonne in any cell" },
  feedstock_cattle: { noun: "Cattle", unit: "head", none: "no cattle recorded here in GLW4: under one head in any cell" },
};

/** A feedstock cell's hover: its value, each crop's, and its share inside the reading's disk. */
export function feedstockTip(key: string, p: Rec): string | null {
  const f = FEEDSTOCK[key];
  if (!f || typeof p.value !== "number") return null;
  const by = p.by && typeof p.by === "object" ? Object.entries(p.by as Record<string, unknown>).filter(([, v]) => typeof v === "number" && v > 0) : [];
  const crops = by.length > 1 ? ` (${by.map(([k, v]) => `${k.replace(/_t$/, "").replace(/_/g, " ")} ${fmt(v as number, 0)}`).join(", ")})` : "";
  const disk = typeof p.in_disk === "number" ? `; ${fmt(p.in_disk * 100, 0)}% of the cell inside the disk the reading counts` : "";
  return `${f.noun}: ${fmt(p.value, 0)} ${f.unit}${crops}${disk}`;
}

const hexRgb = (h: string): RGB => {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/i.exec(h);
  return m ? [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)] : OI.grey;
};

/** The sub-page that explains a layer: the first the manifest switches it on, by its title. */
function whereOf(l: MapLayer): ResultLayer["where"] {
  for (const { page, on } of [...l.pages].sort((a, b) => Number(b.on) - Number(a.on))) {
    const [p, tab] = page.split("/");
    const def = PAGE_DEF[p as MainPage];
    const t = def ? tabsOf(p as MainPage).find((x) => x.slug === tab) : undefined;
    if (def && t && on !== undefined) return { page: p as MainPage, tab, words: `${def.title}, ${t.title}` };
  }
  return { page: "settings", tab: "data-and-licences", words: "Settings, Data and licences" };
}

/** What a layer's legend says, as the key draws it: a ramp as one gradient from its first value
 * to its last, classes one by one. */
export function openLegend(l: MapLayer): Swatch[] {
  const g = l.legend;
  if (g?.type === "classes") return (g.classes ?? []).map((c): Swatch => [c.label, c.colour]);
  const stops = g?.stops ?? [];
  if (g?.type === "ramp" && stops.length) {
    const lo = stops[0].value;
    const hi = stops[stops.length - 1].value;
    const unit = g.unit ? ` ${g.unit}` : "";
    const words = l.layer === "hillshade" ? "shade, from the north-west sun" : `${fmt(lo, Math.abs(hi - lo) < 10 ? 2 : 0)} to ${fmt(hi, Math.abs(hi - lo) < 10 ? 2 : 0)}${unit}`;
    return [[words, `linear-gradient(90deg, ${stops.map((x) => x.colour).join(", ")})`]];
  }
  return [];
}

/** The manifest's layers as the Results map's, off when the page opens and drawn under the run's
 * own; a series named by its year where it has more than one. */
export function openDefs(m: MapLayers | null): ResultLayer[] {
  if (!m) return [];
  const town = townDef(m);
  const count = new Map<string, number>();
  const key = (l: MapLayer) => l.layer ?? l.id;
  for (const l of m.layers) count.set(key(l), (count.get(key(l)) ?? 0) + 1);
  return [...town, ...m.layers.flatMap((l): ResultLayer[] => {
    const id = `open-${l.id}`;
    const title = `${OPEN_TITLE[key(l)] ?? l.title}${l.band && (count.get(key(l)) ?? 0) > 1 ? `, ${l.band}` : ""}${l.projected ? ", projected" : ""}`;
    const source = [l.source?.attribution, l.source?.licence].filter(Boolean).join(", ") || "open data";
    const legend = openLegend(l);
    if (l.kind === "vector" && l.data) {
      // the feedstock's disk, drawn as a line: the map fills every vector feature, so the manifest
      // carries it as a field
      const disk = (l as unknown as Rec).disk as Rec | undefined;
      const ring = disk && typeof disk === "object" ? (disk.geometry as GeoJSON.Polygon | undefined) : undefined;
      const feed = FEEDSTOCK[key(l)];
      const empty = feed !== undefined && (l.data.features ?? []).every((f) => !((Number((f.properties as Rec | null)?.value) || 0) >= 0.5));
      return [
        {
          id,
          theme: "open",
          title,
          holds: () =>
            empty
              ? feed.none
              : `${plural(l.data?.features.length ?? 0, "cell")}${ring && typeof disk?.radius_km === "number" ? `, and the ${fmt(disk.radius_km, 1)} km disk the biomass reading counts` : ""}`,
          source,
          on: false,
          where: whereOf(l),
          has: () => true,
          ids: ring ? [`rm-${id}`, `rm-${id}-disk`] : [`rm-${id}`],
          build: () => [
            new GeoJsonLayer({
              id: `rm-${id}`,
              data: l.data,
              filled: true,
              stroked: true,
              getFillColor: (f: GeoJSON.Feature) => fill(hexRgb(String((f.properties as Rec).colour ?? "")), 150),
              getLineColor: [255, 255, 255, 120],
              getLineWidth: 0.5,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
            ...(ring
              ? [
                  new GeoJsonLayer({
                    id: `rm-${id}-disk`,
                    data: { type: "Feature", geometry: ring, properties: {} } as GeoJSON.Feature,
                    filled: false,
                    stroked: true,
                    getLineColor: [...OI.green, 230] as RGBA,
                    getLineWidth: 2,
                    lineWidthUnits: "pixels",
                    getDashArray: [6, 4],
                    extensions: [new PathStyleExtension({ dash: true })],
                    pickable: false,
                  }),
                ]
              : []),
          ],
          // a layer holding none says so in its row, with no 0-to-0 legend
          legend: () => (empty ? [] : ring ? [...legend, ["the disk the biomass reading counts", hex(OI.green), "line"] as Swatch] : legend),
          tip: (p) =>
            typeof p.rwi === "number"
              ? `Relative wealth ${fmt(p.rwi, 2)}${typeof p.error === "number" ? `, give or take ${fmt(p.error, 2)}` : ""} (from -1.5, poorer, to 1.5, wealthier)`
              : feedstockTip(key(l), p),
        },
      ];
    }
    if (l.kind !== "raster" || !l.url) return [];
    const g = l.legend;
    return [
      {
        id,
        theme: "open",
        title,
        holds: () =>
          g?.type === "classes" ? plural((g.classes ?? []).length, "class", "classes") : g?.type === "ramp" ? (openLegend(l)[0]?.[0] ?? "a ramp") : "a drawing of the band",
        source,
        on: false,
        where: whereOf(l),
        has: () => true,
        ids: [`rm-${id}`],
        build: () => {
          const t = rasterTileLayer(l, `rm-${id}`);
          return t ? [t] : [];
        },
        legend: () => legend,
      },
    ];
  })];
}

/** The nearest town as a layer of The place: the line from the site's edge to it and its point,
 * with its name, its people and the distance in the hover. None where the manifest
 * has no town of the atlas's size, or the town is inside the site. */
export function townDef(m: MapLayers): ResultLayer[] {
  const t = m.nearest_town;
  if (!t || !t.line || t.line.coordinates.length < 2) return [];
  const end = t.line.coordinates[t.line.coordinates.length - 1] as [number, number];
  const fc = {
    type: "FeatureCollection",
    features: [{ type: "Feature", geometry: t.line, properties: { name: t.name, people: t.people, distance_km: t.distance_km } }],
  } as unknown as FC;
  const words = `${t.name}, ${fmtGrouped(t.people)} people, ${fmt(t.distance_km, t.distance_km < 10 ? 2 : 1)} km from the site's edge`;
  return [
    {
      id: "town",
      theme: "place",
      title: "The nearest town",
      holds: () => words,
      source: "Settlement atlas (IFC and ESMAP), the nearest settlement of the atlas's town size",
      on: true,
      where: { page: "context", tab: "around-the-site", words: "Context, Around the site" },
      has: () => true,
      ids: ["rm-town", "rm-town-point"],
      build: () => [
        new GeoJsonLayer({
          id: "rm-town",
          data: fc,
          stroked: true,
          getLineColor: fill(OI.ink, 220),
          getLineWidth: 2,
          extensions: [new PathStyleExtension({ dash: true })],
          getDashArray: [3, 2],
          dashJustified: true,
          lineWidthUnits: "pixels",
          pickable: true,
        }),
        ...points("rm-town-point", { type: "FeatureCollection", features: [{ type: "Feature", geometry: { type: "Point", coordinates: end }, properties: { name: t.name, people: t.people, distance_km: t.distance_km } }] } as unknown as FC, OI.ink, 6),
      ],
      legend: () => [["the line to the nearest town", hex(OI.ink), "dash"]],
      tip: () => `Nearest town: ${words}`,
    },
  ];
}

// the layers each run's Results map read beside its stored ones (open data, the risk register's
// hazards), for the sentence's count (narrativeValues)
const OPEN_SEEN = new Map<string, ResultLayer[]>();

// the network's own hovers, as Network words them, by the deck layer's id
const NETWORK_TIP: Record<string, string> = {
  "rm-mv-line": "mv-line",
  "rm-backbone": "backbone",
  "rm-drops": "drops",
  "rm-transformers": "transformers",
  "rm-unreachable": "unreachable",
  "rm-not-connected": "not-connected",
  "rm-pruned": "pruned",
};

/** A feature's hover in plain words, by the deck layer that drew it. */
export function tipOf(id: string, p: Rec | undefined, extra: ResultLayer[] = []): string | null {
  if (!p) return null;
  if (NETWORK_TIP[id]) return networkLineText(NETWORK_TIP[id], p);
  const def = [...RESULT_LAYERS, ...extra].find((d) => (d.ids ?? [`rm-${d.id}`]).includes(id));
  return def?.tip?.(p, id) ?? null;
}

// the reader's choices, kept while the study is open so a return to the sub-page finds the map
// as it was left (a view control never recomputes), and read by the narrative's count:
// how each layer is shown, and the layers brought to the front, the last on top
export type Mode = "hide" | "show" | "half" | "faint";
export const MODES: [Mode, string][] = [
  ["show", "Show"],
  ["half", "Show at half"],
  ["faint", "Show faint"],
  ["hide", "Hide"],
];
const OPACITY: Record<Mode, number> = { show: 1, half: 0.5, faint: 0.25, hide: 0 };

export interface Choice {
  mode: Record<string, Mode>;
  front: string[];
}
let chosen: Choice = { mode: {}, front: [] };
const listeners = new Set<() => void>();
const subscribe = (l: () => void) => {
  listeners.add(l);
  return () => listeners.delete(l);
};
const emit = () => {
  for (const l of listeners) l();
};

/** How a layer is shown: the reader's choice, else its default. */
export function modeOf(def: ResultLayer, choice: Choice = chosen): Mode {
  return choice.mode[def.id] ?? (def.on ? "show" : "hide");
}

export function isShown(def: ResultLayer, choice: Choice = chosen): boolean {
  return modeOf(def, choice) !== "hide";
}

export function setMode(id: string, mode: Mode): void {
  chosen = { ...chosen, mode: { ...chosen.mode, [id]: mode } };
  emit();
}

/** Draw a layer over every other (the reader's order, P14). */
export function toFront(id: string): void {
  chosen = { ...chosen, front: [...chosen.front.filter((x) => x !== id), id] };
  emit();
}

/** Forget the reader's choices (a test, or another study). */
export function resetShown(): void {
  chosen = { mode: {}, front: [] };
  emit();
}

function useChoice(): Choice {
  return useSyncExternalStore(subscribe, () => chosen, () => chosen);
}

// the order the layers are drawn in until the reader brings one to the front: areas under
// lines, lines under points, so nothing small is hidden under something large
export const DRAW_ORDER = [
  "site",
  "protected",
  "risk-flood",
  "sections",
  "heat",
  "plots",
  "homesteads",
  "buildings",
  "facilities",
  "roads",
  "route",
  "town",
  "grid",
  "national",
  "lines",
  "drops",
  "lv",
  "mv",
  "pruned",
  "hydro",
  "left-out",
  "transformers",
  "risk-tree",
  "water",
  "productive",
  "meters",
  "risk-heritage",
  "powerhouse",
  "power",
];

/** The layers shown, in the order they are drawn (the last on top). */
export function drawn(defs: ResultLayer[], choice: Choice = chosen): ResultLayer[] {
  const rank = (d: ResultLayer) => {
    const f = choice.front.indexOf(d.id);
    return f >= 0 ? DRAW_ORDER.length + f : DRAW_ORDER.indexOf(d.id);
  };
  return defs.filter((d) => isShown(d, choice)).sort((a, b) => rank(a) - rank(b));
}

/** The context the layers draw from, without the demand squares (read apart, on request). */
export function ctxOf(study: Study, tiles: boolean): Ctx {
  const L = study.layers;
  // the hydro record as the supply step wrote it: once the detailed sizing is swapped in, its
  // own block 6 keeps the scheme (as Supply draws it)
  const own = study.swapped ? study.lensView(study.lens).unswapped.block6 : undefined;
  const drawing = schemeDrawing(withOwnHydro(study.blocks.block6 ?? study.blocks.block6_preview, own), study.blocks.block5);
  const ph = L[powerHouse(study).points] ?? L["block5/points"];
  return { L, site: study.site?.geometry ?? null, ph, drawing, heat: null, tiles };
}

/** The layers this run holds, by theme, in the key's order. */
export function available(c: Ctx, extra: ResultLayer[] = []): { theme: (typeof THEMES)[number]; layers: ResultLayer[] }[] {
  const all = [...RESULT_LAYERS, ...extra];
  return THEMES.map((theme) => ({ theme, layers: all.filter((d) => d.theme === theme.id && d.has(c)) })).filter((g) => g.layers.length > 0);
}

/** The narrative's figures (narrativeValues): layers and themes held, and how many are shown. */
export function mapCounts(study: Study): { layers: number; themes: number; shown: number } {
  const groups = available(ctxOf(study, false), OPEN_SEEN.get(study.runId ?? "") ?? []);
  const all = groups.flatMap((g) => g.layers);
  return { layers: all.length, themes: groups.length, shown: all.filter((d) => isShown(d)).length };
}

export function ResultsMap({ study, setMap, go, bundle, config }: PageProps) {
  const choice = useChoice();
  const tiles = (config.tiles ?? []).length > 0;
  const base = useMemo(() => ctxOf(study, tiles), [study, tiles]);
  // the demand squares, read only while their layer is on (as Demand reads them on its tab)
  const heatDef = RESULT_LAYERS.find((d) => d.id === "heat")!;
  const heatOn = isShown(heatDef, choice) && heatDef.has(base);
  const heatState = useDemandDownload(study.runId, heatOn);
  const designDay = useMemo((): DesignDay | null => {
    const b6 = (study.blocks.block6 ?? study.blocks.block6_preview) as { design_year?: number } | undefined;
    const r = study.blocks.block3?.bundles[bundle] ?? Object.values(study.blocks.block3?.bundles ?? {})[0];
    const row = r?.by_year?.find((y) => y.year === b6?.design_year);
    if (!row) return null;
    const kwhYear = (row.residential_kwh?.p50 ?? 0) + (row.public_kwh ?? 0);
    return kwhYear > 0 ? { year: row.year, kwhDay: kwhYear / 365 } : null;
  }, [study.blocks.block6, study.blocks.block6_preview, study.blocks.block3, bundle]);
  const heat = useMemo(
    () => (heatState && "data" in heatState ? demandCells(heatState.data, bundle, designDay) : null),
    [heatState, bundle, designDay],
  );
  const ctx = useMemo(() => ({ ...base, heat }), [base, heat]);
  // what the run read from satellites and open data, where the server stores it
  const manifest = useRunLayers(study.runId, study.status) as MapLayers | null;
  const openOnly = useMemo(() => openDefs(manifest), [manifest]);
  // the hazards Risks draws, from the run's register, read once the run has finished
  const register = useRiskRegister(study);
  const open = useMemo(() => [...openOnly, ...riskDefs(register)], [openOnly, register]);
  if (study.runId) OPEN_SEEN.set(study.runId, open);
  const groups = useMemo(() => available(ctx, open), [ctx, open]);
  const all = useMemo(() => groups.flatMap((g) => g.layers), [groups]);
  // every vector layer the run stored under the lens shown, its file and the step that wrote it,
  // read once without the geometry; the layers no drawing here reads are listed apart
  const stored = useStoredLayers(study.runId, study.lens);
  const apart = useMemo(() => notDrawn(stored, Object.keys(DRAWS)), [stored]);
  const unread = unreadWords(stored);

  // each layer at its opacity, in the drawing order (the reader's front ones last, on top)
  const layers = useMemo(
    () =>
      drawn(all, choice).flatMap((d) => {
        const o = OPACITY[modeOf(d, choice)];
        return d.build(ctx).map((l) => (o === 1 ? l : l.clone({ opacity: o * (l.props.opacity ?? 1) })));
      }),
    [all, choice, ctx],
  );
  const legend = useMemo(
    () => (
      <>
        {groups.map((g) => {
          const items = g.layers.filter((d) => isShown(d, choice)).flatMap((d) => d.legend(ctx));
          return items.length ? <Legend key={g.theme.id} title={g.theme.title} items={items} /> : null;
        })}
      </>
    ),
    [groups, choice, ctx],
  );
  const tip = (info: PickingInfo): string | null => {
    const id = info.layer?.id ?? "";
    if (id.startsWith("rm-demand-heat")) return heatTooltip(info.object as DrawnCell | undefined, heat?.cellM ?? 0, designDay?.year ?? null);
    return tipOf(id, (info.object as GeoJSON.Feature | undefined)?.properties as Rec | undefined, open);
  };
  // the network is drawn at the offer tariff, as Network and the 3D model draw it
  const offer = offerDrawn(study);
  const chip = useMemo(
    () =>
      offer?.tariff === undefined ? null : (
        <DrawnAt
          drawn={{ kind: "offer", tariff: offer.tariff, words: OFFER }}
          lens={study.lens}
          held={["offer"]}
          why={{ verdict: "The map draws the network's design, at the offer tariff" }}
        />
      ),
    [offer?.tariff, study.lens],
  );
  const showNational = all.some((d) => d.id === "national" && isShown(d, choice));
  usePageMap(setMap, layers, "Every layer of the study. Show, fade or hide each in the map's key; point at a feature for what it is.", legend, {
    tooltip: tip,
    showTiles: showNational,
    drawnAt: chip,
  });

  if (groups.length === 0) {
    return (
      <p className="note" data-testid="results-map-empty">
        No layer of this study has landed yet: each joins the map as its step finishes.
      </p>
    );
  }
  return (
    <>
      <KeyGroups groups={groups} choice={choice} />
      <p className="note" data-testid="results-map-sources">
        Each source&apos;s licence and version are on{" "}
        <button className="link" onClick={() => go("settings", "data-and-licences")}>
          Settings, Data and licences
        </button>
        . The same study in three dimensions, the buildings at their heights on the ground&apos;s own relief, is the{" "}
        <button className="link" onClick={() => go("model3d", "3d-model")} data-testid="results-map-3d">
          3D model
        </button>
        , the next sub-page.
      </p>
      {unread && (
        <p className="note" data-testid="stored-unread">
          {unread}
        </p>
      )}
      {/* the Coming later line here, not after the themes: the list's box must end the tab */}
      <PlannedHere page="model3d" tab="map" tight />
      {/* one part per theme, so the list fits one screen (parts, not sub-pages) */}
      <Parts
        label="Themes of the Results map"
        parts={groups.map((g): { id: string; title: string; body: ReactNode } => ({
          id: g.theme.id,
          title: `${g.theme.title} (${g.layers.length})`,
          body: (
            <div className="block" data-testid="results-map-theme" data-theme={g.theme.id}>
              {/* the part's list in its own box, the tab's last thing: the run's open data runs to
                  sixteen layers with their sources, past one screen */}
              <ScrollBox label={`The layers of ${g.theme.title.toLowerCase()}`}>
              <table className="t results-map-layers">
                <thead>
                  <tr>
                    <th>Layer</th>
                    <th>What it holds</th>
                    <th>Where it comes from</th>
                    <th>Explained on</th>
                  </tr>
                </thead>
                <tbody>
                  {g.layers.map((d) => (
                    <tr key={d.id} data-layer={d.id}>
                      <td>
                        {d.title}
                        {isShown(d, choice) ? "" : <span className="note"> (hidden)</span>}
                      </td>
                      <td>{d.holds(ctx)}</td>
                      <td>
                        {d.source}
                        {filesOf(stored, d.id).length > 0 && (
                          <div>
                            <FileLinks files={filesOf(stored, d.id)} />
                          </div>
                        )}
                      </td>
                      <td>
                        <button className="link" onClick={() => go(d.where.page, d.where.tab)}>
                          {d.where.words}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </ScrollBox>
            </div>
          ),
        })).concat(
          apart.length
            ? [
                {
                  id: "stored",
                  title: `Stored, not drawn here (${apart.length})`,
                  body: (
                    <div className="block" data-testid="results-map-stored">
                      <ScrollBox label="The layers the run stored that this map does not draw">
                        <p className="note">The run stored these layers too, under the lens shown; this map does not draw them. Each file is the layer as the run stored it.</p>
                        <table className="t results-map-layers">
                          <thead>
                            <tr>
                              <th>Layer</th>
                              <th>Written by</th>
                              <th>Explained on</th>
                              <th>File</th>
                            </tr>
                          </thead>
                          <tbody>
                            {apart.map((l) => {
                              const page = l.theme && l.theme in PAGE_DEF ? (l.theme as MainPage) : null;
                              const tab = page ? tabsOf(page)[0]?.slug : undefined;
                              return (
                                <tr key={l.id} data-stored={l.id}>
                                  <td>{layerWords(l)}</td>
                                  <td>
                                    {stepLabel(l.source.step)}
                                    {versionWords(l.source.step_version) ? `, ${versionWords(l.source.step_version)}` : ""}
                                  </td>
                                  <td>
                                    {page && tab ? (
                                      <button className="link" onClick={() => go(page, tab)}>
                                        {PAGE_DEF[page].title}
                                      </button>
                                    ) : (
                                      "–"
                                    )}
                                  </td>
                                  <td>
                                    <FileLinks files={[l]} />
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </ScrollBox>
                    </div>
                  ),
                },
              ]
            : [],
        )}
      />
    </>
  );
}

/** The layer controls, on the map, one group per theme: how each is shown, a named
 * choice, and a button that draws it over the others. */
function KeyGroups({ groups, choice }: { groups: ReturnType<typeof available>; choice: Choice }): ReactNode {
  return (
    <>
      {groups.map((g) => (
        <OnMap key={g.theme.id} title={g.theme.title}>
          {g.layers.map((d) => (
            <div className="rm-row" key={d.id} data-layer={d.id}>
              <span className="rm-name">{d.title}</span>
              <select aria-label={d.title} value={modeOf(d, choice)} onChange={(e) => setMode(d.id, e.target.value as Mode)}>
                {MODES.map(([m, label]) => (
                  <option key={m} value={m}>
                    {label}
                  </option>
                ))}
              </select>
              {d.id === "national" ? (
                // the national lines are the map's own tiles, drawn under the run's layers
                <span />
              ) : (
                <button
                  className="rm-front"
                  title={`Draw ${d.title.toLowerCase()} over the other layers`}
                  aria-label={`Draw ${d.title.toLowerCase()} on top`}
                  disabled={!isShown(d, choice) || choice.front.at(-1) === d.id}
                  onClick={() => toFront(d.id)}
                >
                  On top
                </button>
              )}
            </div>
          ))}
        </OnMap>
      ))}
    </>
  );
}
