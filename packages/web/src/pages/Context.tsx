// Page 2, Context (walkthrough s2, UX v2): should anyone build a mini-grid here at all?

import { AS_OF_MIN, AS_OF_NOTE } from "../newStudy";
import { OnMap } from "../map/onMap";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { GeoJsonLayer, ScatterplotLayer, TextLayer } from "@deck.gl/layers";
import { PathStyleExtension } from "@deck.gl/extensions";
import type { PickingInfo } from "@deck.gl/core";
import { cardFlags, flagMeaning, flagStatus, plainEvidence, plainHover } from "../flagCards";
import { Num, TagChip, fmt } from "../components/Num";
import { PriceDate, priceKey } from "../components/PriceDate";
import { Ring, Stack } from "../components/charts";
import { DistanceChart, type DistanceRow } from "../charts/kit";
import { Block, Headline, KV, PageHead, Parts, ScrollBox, Tile, type KvRow } from "../components/ui";
import { MINIGRID_CHIP, MinigridLegend, minigridChip, minigridLayers, minigridsSupported, useMinigrids } from "../minigrids";
import { siteLayer } from "../map/MapView";
import { GridDistanceTiles, gridDistanceLabel, distanceText, gridSourceLabel } from "../gridDistances";
import { api } from "../api";
import { PlannedGridLegend, PlannedSources, plannedDistanceRows, plannedTags, type PlannedGrid } from "../plannedGrid";
import { contextAnswer } from "../answers";
import { AroundSummary, AroundTheSite } from "../components/AroundTheSite";
import { PlannedHere } from "../components/Planned";
import { fillOf, projectFigures, useSiteContext } from "../siteContext";
import type { PageProps } from "../App";
import type { ContextSheet, Indicator, Tag } from "../types";
import { BlockWait, type Rec } from "./common";
import { GridLegend, OI, RouteLegend, ServedAreasLegend, gridColor, hex } from "./legends";
import { ROUTE_CHIP, hasOtherRoutes, isMainRoute, routeBounds, routeWaitWords } from "./gridRoute";
import { CorridorLegend, DEFAULT_BAND, GridCorridorPanel, computed, corridorBounds, corridorLayers, corridorTip, useGridCorridor } from "./gridCorridor";
import { Legend } from "./maps";
import { nearestGridLine } from "./nearestGridLine";
import { townView } from "./nearestTown";
import { useRunLayers } from "../useRunLayers";
import type { MapLayers } from "../map/rasterTiles";
import { READINGS, areaTip, areasLine, drawnAreas, readingColor, type ServedAreaProps } from "../servedAreas";
import { useServedAreas } from "../useServedAreas";
import { WealthBlock, WealthCredit, ind, numOf } from "./contextPeople";
import { RwiNationalMap } from "../components/RwiNationalMap";
import { CardFigures } from "./contextFigures";
import { LandChangeBlocks } from "./landChange";
import { TerrainTab } from "./terrainTab";
import { CountryAndRegion, RulesOfTheGame, countryName } from "./contextCountry";
import { LicenceProcessBlock } from "./licenceProcess";
import { PolicyReferencesBlock } from "./policyReferences";
import { POLICY_REFERENCES, SUPERSEDED_ROWS } from "../content/policyReferences";
import { MissingValue, ServedLead, isMissing } from "./contextServed";
import { useWorkingNotes } from "../workingNotes";
import { RanksHere } from "../ranksContext";
import { lookup } from "../lexicon";
import { useNarrativeExtra } from "../narrativeExtra";

// The grid's distance chart: each feature by its plain name, coloured by its line type as the map
// colours it (legends.tsx, UX v2 s9: HV and predicted MV vermillion, mapped MV blue, substations
// purple, plants and untagged lines grey), so a colour means the same thing on the map and in the
// chart. A predicted line is an open dot on a dashed bar, as the map dashes it, and keeps
// "estimate". The kinds read as the map's legend reads them (GridLegend).
/** A row of The grid's chart, with the phrase its title names it by ("the predicted MV line"). */
export type GridRow = DistanceRow & { phrase: string };
const PREDICTED_DASH = "4 3";
const PREDICTED_KIND = "MV line, predicted (an estimate)";
const LADDER: { label: string; key: string; kind: string; color: string; phrase: string; dash?: string }[] = [
  { label: "Connection point", key: "grid.mapped", kind: "MV line or substation, mapped", color: "--oi-blue", phrase: "the mapped connection point" },
  { label: "MV line", key: "grid.mv_model", kind: PREDICTED_KIND, color: "--oi-vermillion", phrase: "the predicted MV line", dash: PREDICTED_DASH },
  { label: "HV line", key: "grid.hv", kind: "HV line, mapped", color: "--oi-vermillion", phrase: "the mapped HV line" },
  { label: "Substation", key: "grid.substation", kind: "substation or transformer, mapped", color: "--oi-purple", phrase: "the mapped substation" },
  { label: "Transformer", key: "grid.transformer", kind: "substation or transformer, mapped", color: "--oi-purple", phrase: "the mapped transformer" },
  { label: "Power plant", key: "grid.plant", kind: "voltage not tagged, or power plant, mapped", color: "--oi-grey", phrase: "the mapped power plant" },
  { label: "Line, voltage unknown", key: "grid.unknown", kind: "voltage not tagged, or power plant, mapped", color: "--oi-grey", phrase: "the mapped line of unknown voltage" },
];

/** The grid's rows from block 1's sheet, and the tags their figures carry. */
export function gridRows(sheet: ContextSheet): { rows: GridRow[]; tags: Tag[] } {
  const rows = LADDER.map(({ label, key, kind, color, phrase, dash }) => ({
    label,
    centre: numOf(sheet, `${key}.centroid_km`),
    edge: numOf(sheet, `${key}.edge_km`),
    kind,
    color,
    dash,
    phrase,
  }));
  const tags = LADDER.filter((_, i) => rows[i].centre !== null)
    .map(({ key }) => ind(sheet, `${key}.centroid_km`)?.value.tag)
    .filter((t): t is Tag => !!t);
  return { rows, tags: [...new Set(tags)] };
}

const LANDCOVER: [string, string][] = [
  ["tree_cover", "--oi-green"],
  ["shrubland", "--oi-purple"],
  ["grassland", "--oi-sky"],
  ["cropland", "--oi-orange"],
  ["built-up", "--oi-grey"],
  ["bare_or_sparse_vegetation", "--line"],
  ["permanent_water", "--oi-blue"],
  ["herbaceous_wetland", "--oi-yellow"],
  ["mangroves", "--ink-2"],
];


// Served today's rows that answer the tab: how many buildings are lit, how brightly, and how many
// carry served evidence or would be excluded on it; the rest is each source's evidence
const SERVED_SUMMARY = new Set(["served.share_buildings", "served.hrea_mean", "served.buildings", "served.excludable"]);
// the share lit is the ring's own figure, so the rows under it leave it out
const SERVED_ROWS = new Set([...SERVED_SUMMARY].filter((k) => k !== "served.share_buildings"));

/** A served row's note in a reader's words: the run writes its sources by their own names ("an
 * OSM-mapped line", "a gridfinder line", "a DRE Atlas record"); a reader reads what each is. The
 * working notes keep the run's words. */
export function plainServed(note: string): string {
  return note
    .replace(/\ban OSM-mapped\b/g, "a mapped")
    .replace(/\bOSM-mapped\b/g, "mapped")
    .replace(/\ba gridfinder predicted MV line\b/g, "a predicted MV line (an estimate)")
    .replace(/\ba gridfinder line\b/g, "a predicted line (an estimate)")
    .replace(/\b[Gg]ridfinder\b/g, "the predicted-line model")
    .replace(/\bthe country's DRE Atlas release\b/g, "the country's release of the settlement atlas")
    .replace(/\b(an overlapping|the overlapping|no) DRE Atlas settlement(s?)\b/g, "$1 settlement$2 in the settlement atlas")
    .replace(/\ba DRE Atlas (record|mini-grid record)\b/g, "a $1 in the settlement atlas")
    .replace(/\bDRE Atlas\b/g, "the settlement atlas")
    .replace(/\bno HREA value\b/g, "no night-light estimate")
    .replace(/\bHREA\b/g, "the night-light estimate");
}

/** The MV route's target in the map's hover, by the names the route table uses. */
function routeTarget(p: Rec): string {
  const key = String(p.key ?? "");
  if (key === "current" || key === "as_of") return routeLabel(key, String(p.label ?? "")).replace(/^Mapped/, "mapped");
  if (key === "gridfinder") return "predicted MV line (an estimate)";
  return gridDistanceLabel(p);
}

export function ContextPage({ study, config, setMap, tab, go }: PageProps) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const sheet = study.blocks.block1;
  const hasPlanned = config.tiles?.some((t) => t.id === `grid-planned-${sheet?.iso3}`) ?? false;
  const [planned, setPlanned] = useState<{ runId: string; grid: PlannedGrid } | null>(null);
  const plannedGrid = planned?.runId === study.runId ? planned.grid : null;
  useEffect(() => {
    let active = true;
    const runId = study.runId;
    setPlanned(null);
    // Request plans only when the country's catalogue advertises their tiles.
    if (runId && hasPlanned) {
      void api.gridPlanned(runId).then((grid) => {
        if (active && grid.available) setPlanned({ runId, grid });
      }).catch(() => { /* Dated plans are optional; retain today's page on failure. */ });
    }
    return () => { active = false; };
  }, [study.runId, hasPlanned]);
  const mini = useMinigrids(study.runId, config);
  const notes = useWorkingNotes();
  // the site's context lines: read on request, never waited on
  const around = useSiteContext(study.runId);
  useNarrativeExtra("context/activity-nearby", projectFigures(around.ctx));
  const [showGrid, setShowGrid] = useState(true);
  // the MV route along the roads, on its own switch, and the part of The grid on screen: opening
  // The MV route frames the whole route
  const [showRoute, setShowRoute] = useState(true);
  const [gridPart, setGridPart] = useState("how-far");
  const [showNational, setShowNational] = useState(true);
  const [showProtected, setShowProtected] = useState(true);
  const [showServed, setShowServed] = useState(true);
  const [showCorridor, setShowCorridor] = useState(false);
  const [corridorPart, setCorridorPart] = useState(false);
  const [corridorBand, setCorridorBand] = useState(DEFAULT_BAND);
  const [corridorRoute, setCorridorRoute] = useState<string | null>(null);
  // the rings wait for their own switch, off by default
  const [showMinigrids, setShowMinigrids] = useState(false);
  const [asOf, setAsOf] = useState<string>("");
  // Served today reads the lit buildings per lit area: asked for on that sub-page only
  const servedTab = tab === "served-today";
  const served = useServedAreas(study.runId, servedTab);
  const areas = servedTab ? drawnAreas(served) : null;

  const grid = study.layers["block1/grid"];
  const protectedFc = study.layers["block1/protected"];
  const buildings = study.layers["block2/buildings"];
  const routes = study.layers["grid_route/routes"];
  const route = study.blocks.grid_route;
  const onGrid = on("the-grid");
  const onServed = on("served-today");
  const onFlags = on("flags");
  const localGrid = onGrid && showGrid;
  const routeShown = onGrid && showRoute && Boolean(routes);
  // the whole route in view while its part is open; memoised, as the corridor's view is
  const routeView = useMemo(() => (routeShown && gridPart === "route" ? routeBounds(routes, study.site?.geometry ?? null) : null), [routeShown, gridPart, routes, study.site]);
  const routeWait = onGrid ? routeWaitWords(study.status?.run, study.status?.blocks.find((b) => b.block === "grid_route"), Boolean(route)) : null;
  const national = onGrid && showNational;
  const protection = onFlags || (onGrid && showProtected);
  const litBuildings = onServed || (onGrid && showServed);
  const miniVisible = onGrid && showMinigrids;
  const corridor = useGridCorridor(onGrid && (showCorridor || corridorPart) ? study.runId : null, corridorRoute, corridorBand, study.lens);
  const corridorShown = onGrid && showCorridor ? computed(corridor.answer) : null;
  // memoised on the answer: a new view each render would set the map again without end
  const corridorView = useMemo(() => corridorBounds(corridorShown), [corridorShown]);
  // the length the business model prices each route at, as the page reads block 9
  const pricedKm = (key: string) => {
    const rows = ((study.blocks.block9 as Rec | undefined)?.grid_comparison as Rec | undefined)?.distances;
    const hit = Array.isArray(rows) ? (rows as Rec[]).find((d) => d.key === key) : undefined;
    return typeof hit?.priced_km === "number" ? hit.priced_km : null;
  };
  // the tariff block 9's per-connection figures stand at on this view
  const verdict = study.blocks.affordability as Rec | undefined;
  const corridorTariff = verdict?.status === "fixed_point" ? "at the tariff where price and uptake meet"
    : verdict?.least_gap ? "at the least-gap tariff"
      : verdict?.least_subsidy || verdict?.status === "never_meet" ? "at the least-subsidy tariff" : "at the business model's tariff";
  const geometry = study.site?.geometry ?? null;
  const plannedLines = national ? plannedGrid?.layer : undefined;
  const measure = useMemo(() => onGrid ? nearestGridLine(geometry, localGrid ? grid : undefined, plannedLines) : null, [onGrid, localGrid, geometry, grid, plannedLines]);
  const gridDistance = measure ? distanceText(measure.distanceKm) : null;
  const gridCaption = measure && gridDistance
    ? `${gridDistance} from the site outline to the nearest ${measure.line}.`
    : null;
  // Around the site: the way to the nearest town, from the run's layers
  const onAround = on("around-the-site");
  const runLayers = useRunLayers(onAround ? study.runId : null, study.status) as MapLayers | null;
  const town = useMemo(() => (onAround ? townView(runLayers?.nearest_town, geometry) : null), [onAround, runLayers, geometry]);

  const layers = useMemo(
    () => [
      ...minigridLayers(mini, miniVisible).map((props) => new ScatterplotLayer(props)),
      ...corridorLayers(corridorShown),
      ...(protection && protectedFc
        ? [
            new GeoJsonLayer({
              id: "protected",
              data: protectedFc,
              filled: true,
              stroked: true,
              getFillColor: [...OI.green, 40] as [number, number, number, number],
              getLineColor: [...OI.green, 200] as [number, number, number, number],
              getLineWidth: 1.5,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...siteLayer(geometry),
      // the lit areas under their buildings, one reading each, so neighbours agree
      ...(onServed && areas
        ? [
            new GeoJsonLayer({
              id: "served-areas",
              data: areas,
              filled: true,
              stroked: true,
              getFillColor: (f: GeoJSON.Feature) => [...readingColor((f.properties as Rec).reading), 70] as [number, number, number, number],
              getLineColor: (f: GeoJSON.Feature) => [...readingColor((f.properties as Rec).reading), 255] as [number, number, number, number],
              getLineWidth: 2,
              lineWidthUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      ...(litBuildings && buildings
        ? [
            new GeoJsonLayer({
              id: "lit",
              data: {
                ...buildings,
                features: buildings.features.filter((f) => (f.properties as Rec).lit),
              } as GeoJSON.FeatureCollection,
              filled: true,
              stroked: true,
              getFillColor: [...OI.orange, 90] as [number, number, number, number],
              // the served evidence, a warning: lit with a line or mini-grid record within reach,
              // whether or not the run excludes it where the lit areas are drawn, the area carries
              // the reading and a building is only lit, so two neighbours never read differently
              getLineColor: (f: GeoJSON.Feature) =>
                ((f.properties as Rec).served_by && !areas ? [...OI.green, 255] : [...OI.orange, 255]) as [number, number, number, number],
              getLineWidth: 1.2,
              lineWidthUnits: "pixels",
              updateTriggers: { getLineColor: [Boolean(areas)] },
            }),
          ]
        : []),
      ...(localGrid && grid
        ? [
            new GeoJsonLayer({
              id: "grid",
              data: grid,
              stroked: true,
              filled: true,
              lineWidthUnits: "pixels",
              getLineWidth: (f: GeoJSON.Feature) => ((f.properties as Rec).source === "osm" ? 3 : 2),
              getLineColor: (f: GeoJSON.Feature) => [...gridColor(f.properties as Rec), 230] as [number, number, number, number],
              getFillColor: (f: GeoJSON.Feature) => [...gridColor(f.properties as Rec), 255] as [number, number, number, number],
              pointType: "circle",
              getPointRadius: 5,
              pointRadiusUnits: "pixels",
              pickable: true,
            }),
          ]
        : []),
      // the MV route along the roads: yellow on a dark edge, a colour no grid line has, the route
      // to the mapped connection point thick and the other targets' thin
      ...(routeShown && routes
        ? [
            new GeoJsonLayer({
              id: "grid-route-edge",
              data: routes,
              stroked: true,
              lineWidthUnits: "pixels",
              getLineWidth: (f: GeoJSON.Feature) => (isMainRoute(f.properties as Rec) ? 7 : 4),
              getLineColor: (f: GeoJSON.Feature) => [...OI.ink, isMainRoute(f.properties as Rec) ? 235 : 150] as [number, number, number, number],
            }),
            new GeoJsonLayer({
              id: "grid-route",
              data: routes,
              stroked: true,
              lineWidthUnits: "pixels",
              getLineWidth: (f: GeoJSON.Feature) => (isMainRoute(f.properties as Rec) ? 4 : 2),
              getLineColor: (f: GeoJSON.Feature) => [...OI.yellow, isMainRoute(f.properties as Rec) ? 255 : 200] as [number, number, number, number],
              pickable: true,
            }),
          ]
        : []),
      ...(measure && gridDistance ? [
        new GeoJsonLayer({
          id: "grid-line-distance",
          data: { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: measure.ends } },
          getLineColor: [...OI.ink, 255],
          getLineWidth: 3,
          lineWidthUnits: "pixels",
          extensions: [new PathStyleExtension({ dash: true })],
          getDashArray: [4, 3],
          pickable: true,
        }),
        new TextLayer({
          id: "grid-line-distance-label",
          data: [measure],
          getPosition: ({ ends: [a, b] }) => [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2],
          getText: () => gridDistance,
          getSize: 13,
          getColor: OI.ink,
          background: true,
          getBackgroundColor: [255, 255, 255, 235],
          backgroundPadding: [4, 2],
          getPixelOffset: [0, -10],
        }),
      ] : []),
      ...(town ? [
        new GeoJsonLayer({
          id: "town-line",
          data: { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: town.path } },
          getLineColor: [...OI.ink, 220],
          getLineWidth: 2,
          lineWidthUnits: "pixels",
          extensions: [new PathStyleExtension({ dash: true })],
          getDashArray: [3, 2],
          pickable: true,
        }),
        new ScatterplotLayer({
          id: "town-point",
          data: [town],
          getPosition: (t: { end: [number, number] }) => t.end,
          getFillColor: [...OI.ink, 255],
          getLineColor: [255, 255, 255, 255],
          stroked: true,
          lineWidthUnits: "pixels",
          getLineWidth: 2,
          radiusUnits: "pixels",
          getRadius: 6,
          pickable: true,
        }),
        new TextLayer({
          id: "town-label",
          data: [town],
          getPosition: (t: { end: [number, number] }) => t.end,
          getText: (t: { label: string }) => t.label,
          getSize: 13,
          getColor: OI.ink,
          background: true,
          getBackgroundColor: [255, 255, 255, 235],
          backgroundPadding: [4, 2],
          getPixelOffset: [0, -16],
        }),
      ] : []),
    ],
    [geometry, grid, protectedFc, buildings, routes, routeShown, localGrid, protection, litBuildings, mini, miniVisible, measure, gridDistance, onServed, areas, town, corridorShown],
  );

  useEffect(() => {
    setMap({
      layers,
      showTiles: national,
      legend: town ? <Legend title="Nearest town" items={[["the line to the nearest town", hex(OI.ink), "dash"]]} /> : onServed && areas ? <ServedAreasLegend readings={READINGS} /> : onGrid ? <>
        <GridLegend national={national} />
        {routeShown && <RouteLegend others={hasOtherRoutes(routes)} />}
        {measure && <Legend title="Distance" items={[["Straight line from the site outline", hex(OI.ink), "dash"]]} />}
        {national && plannedGrid && <PlannedGridLegend sources={plannedGrid.sources} />}
        {mini && miniVisible && <MinigridLegend sources={mini.sources} />}
        {corridorShown && <CorridorLegend band={corridorBand} />}
      </> : undefined,
      hint: onServed
        ? areas
          ? "Orange buildings appear lit at night. Each lit area takes one reading from its buildings' served evidence (a power line or mini-grid record within reach), so two neighbours never read differently."
          : "Orange buildings appear lit at night. A green outline means a nearby power line or mini-grid also suggests service."
        : town ? town.caption : gridCaption,
      flyTo: corridorView
        ? { key: `${study.runId}/corridor/${corridorView.join(",")}`, bounds: corridorView, lon: 0, lat: 0, zoom: 0 }
        : routeView
        ? { key: `${study.runId}/the-route/${routeView.join(",")}`, bounds: routeView, lon: 0, lat: 0, zoom: 0, besideKey: true }
        : measure
        ? { key: `${study.runId}/the-grid/${measure.bounds.join(",")}`, bounds: measure.bounds, lon: 0, lat: 0, zoom: 0 }
        : town
          ? { key: `${study.runId}/around/${town.bounds.join(",")}`, bounds: town.bounds, lon: 0, lat: 0, zoom: 0 }
          : null,
      tooltip: (info: PickingInfo) => {
        if (info.layer?.id === "town-line" || info.layer?.id === "town-point") return town?.caption ?? null;
        const corridorLine = corridorTip(info, corridorShown?.route.key);
        if (corridorLine) return corridorLine;
        const p = (info.object as GeoJSON.Feature | undefined)?.properties as Rec | undefined;
        if (!p) return null;
        if (info.layer?.id === "grid-line-distance") return gridCaption;
        if (info.layer?.id === "minigrids") return `${String(p.name || "Mini-grid")} · ${String(p.status).replaceAll("_", " ")} · ${gridSourceLabel(p.source) ?? "Mini-grid register"}${p.source_date ? `, ${String(p.source_date)}` : ""}`;
        if (info.layer?.id === "served-areas") return areaTip(p as Partial<ServedAreaProps>);
        if (info.layer?.id === "protected") return `Protected area: ${String(p.name ?? p.class ?? "unnamed")}`;
        if (info.layer?.id === "grid-route") return `MV route to the ${routeTarget(p)}: ${distanceText(p.route_km)}`;
        const kv = p.voltage_kv ? `${String(p.voltage_kv)} kV` : "voltage not tagged";
        return `${String(p.feature ?? "line")} · ${String(p.voltage_class ?? "voltage class unknown")} · ${kv} · ${gridSourceLabel(p.source) ?? "Source not recorded"}${p.name ? ` · ${String(p.name)}` : ""}`;
      },
    });
  }, [layers, national, setMap, plannedGrid, mini, miniVisible, onGrid, onServed, gridCaption, measure, study.runId, areas, town, corridorShown, corridorView, corridorBand, routeShown, routeView, routes]);

  if (!sheet) {
    return (
      <>
        <PageHead page="context" n={2} title="Context" question="Should anyone build a mini-grid here at all?" />
        <BlockWait study={study} block="block1" what="Context" />
      </>
    );
  }

  const name = study.site?.site.name || study.site?.site.district.value || "The site";
  const lit = numOf(sheet, "served.share_buildings");
  const land = LANDCOVER.map(([k, color]) => ({
    label: k.replace(/_/g, " ").replace("bare or sparse vegetation", "bare"),
    value: (numOf(sheet, `landcover.${k}`) ?? 0) * 100,
    color,
  })).filter((x) => x.value > 0);
  // a row no dataset fills yet reads "Not yet available" with what that means on hover; the
  // server's own note on it (a mirror, a milestone) shows only with the working notes on
  const kvOf = (items: Indicator[]): KvRow[] =>
    items.map((i) => [
      <>
        {lookup(i.key)?.reader ?? i.label}
        {i.value.note && (notes || !isMissing(i.value) || fillOf(i.key, around.ctx)) && (
          <span className="note">{notes ? i.value.note : plainServed(i.value.note)}</span>
        )}
      </>,
      i.value.status === "not_yet_computed" && fillOf(i.key, around.ctx) ? (
        fillOf(i.key, around.ctx)
      ) : i.key.startsWith("grid.") && (i.value.status !== "computed" || i.value.value == null) ? (
        "not assessed"
      ) : isMissing(i.value) ? (
        <MissingValue note={i.value.note} />
      ) : (
        <><Num v={i.value} />{priceKey(i.key) && <PriceDate price={priceKey(i.key)!} />}</>
      ),
    ]);

  return (
    <>
      <PageHead page="context" n={2} title="Context" question="Should anyone build a mini-grid here at all?" />
      {on("country-and-region") && <CountryAndRegion sheet={sheet} card={study.site?.site} open={() => go("context", "policy-and-regulation")} />}
      {/* the run's years, and reading the data as of another year, from All indicators */}
      {on("country-and-region") && (
        <div className="row as-of-line" data-testid="as-of-line">
          <CardFigures sheet={sheet} card="country-and-region" lead="The run" />
          <form
            className="row"
            onSubmit={(e) => {
              e.preventDefault();
              // held for the top bar's one run
              if (asOf)
                study.stage({
                  id: "context.as_of",
                  label: `Data as of ${asOf}`,
                  page: "context",
                  keys: ["run.as_of_year"],
                  value: Number(asOf),
                  apply: () => ({ as_of_year: Number(asOf) }),
                });
            }}
          >
            <label className="note" htmlFor="as-of-year">
              Read the data as of another year
            </label>
            <input
              id="as-of-year"
              type="number"
              min={AS_OF_MIN}
              max={sheet.run_year}
              placeholder={String(sheet.as_of_year)}
              value={asOf}
              onChange={(e) => setAsOf(e.target.value)}
              style={{ width: 90 }}
            />
            <button type="submit" disabled={!asOf}>
              Keep this year
            </button>
          </form>
          {/* what a past year changes, as New study's Advanced says it */}
          <p className="note" data-testid="as-of-note">{AS_OF_NOTE}</p>
        </div>
      )}
      {/* how a mini-grid gets permission to operate, above the country table's rules */}
      {/* where the country has the plan, connection rules and funding with their sources, they
          are a second part of the tab, so each part keeps under two screens; the country table's
          older lines on the three give way to them */}
      {on("policy-and-regulation") &&
        (POLICY_REFERENCES[sheet.iso3] ? (
          <Parts
            label="Parts of Policy and regulation"
            parts={[
              {
                id: "permission",
                title: "Permission to operate",
                body: (
                  <>
                    <LicenceProcessBlock study={study} iso3={sheet.iso3} country={countryName(sheet)} />
                    <RulesOfTheGame sheet={sheet} omit={SUPERSEDED_ROWS} />
                  </>
                ),
              },
              {
                id: "plan-and-funding",
                title: "Plan, connections and funding",
                body: <PolicyReferencesBlock iso3={sheet.iso3} country={countryName(sheet)} />,
              },
            ]}
          />
        ) : (
          <>
            <LicenceProcessBlock study={study} iso3={sheet.iso3} country={countryName(sheet)} />
            <RulesOfTheGame sheet={sheet} />
          </>
        ))}
      {on("flags") && (
        <Headline
          tiles={
            <>
              <Tile label={`of buildings lit at night${sheet.hrea_year ? `, ${sheet.hrea_year}` : ""}`} v={ind(sheet, "served.share_buildings")?.value ?? null} />
              <GridDistanceTiles sheet={sheet} />
            </>
          }
        >
          {contextAnswer(sheet, String(name))}
        </Headline>
      )}
      {on("flags") && (
      <div className="flags" data-testid="flags">
        {/* status cards: the status, what it means for the site, its evidence in plain words; the
           full evidence on hover */}
        {cardFlags(sheet.flags).map((f) => {
          const status = flagStatus(f.state);
          const meaning = flagMeaning(f.key, f.state);
          return (
            <div key={f.key} className={`flag ${f.state} status-${status.kind}`} title={plainHover(f.evidence, f.state)} data-testid={`flag-${f.key}`}>
              <div className="fh">
                <div className="fl">{f.label}</div>
                <div className="fv">{status.word}</div>
              </div>
              {meaning && <div className="fm">{meaning}</div>}
              <div className="ev">
                {plainEvidence(f.evidence[0] ?? "", f.state)} <TagChip tag={f.state === "not_yet_computed" ? null : f.tag} />
              </div>
            </div>
          );
        })}
      </div>
      )}
      {on("flags") && <CardFigures sheet={sheet} card="flags" />}
      {on("flags") && <PlannedHere page="context" tab="flags" />}
      {/* the full list sits on its own tab; Flags points to it */}
      {on("flags") && <AroundSummary ctx={around.ctx} error={around.error} open={() => go("context", "around-the-site")} />}
      {on("around-the-site") && (
        <AroundTheSite
          ctx={around.ctx}
          error={around.error}
          after={
            <>
              <CardFigures sheet={sheet} card="around-the-site" />
              {/* the ranks at the list's end (ranksContext.tsx) */}
              <RanksHere />
            </>
          }
        />
      )}
      {on("around-the-site") && !around.ctx && <RanksHere />}
      {on("activity-nearby") && <AroundTheSite ctx={around.ctx} error={around.error} rest />}
      {/* The grid in two parts: how far the grid is, with the other
         distances measured; then the MV route, so each fits one screen with every fold open on
         both recordings */}
      {on("the-grid") && (
        <Parts
          key="the-grid"
          label="Parts of The grid"
          onChoose={setGridPart}
          parts={[
            {
              id: "how-far",
              title: "How far",
              body: (
      <>
      <Block
        title="How far is the grid"
        how="Nearest feature of each kind on a log scale from 100 m to 300 km: the dot from the polygon's centre, the faded bar back to its edge. Each row takes the colour the map gives its line type; a predicted or planned line is an open dot on a dashed bar, as the map dashes it. OSM lines are mapped by people, gridfinder lines are estimates predicted from night lights and roads, so both carry a proxy tag, shown beside the chart's title. The headline is the mapped connection point (an MV line up to 33 kV or a substation; 66 kV is sub-transmission)."
      >
        {/* the plan's lines join the chart, named by status and dashed as the map's legend keys
           them; their source sits in the chart's foot */}
        <GridDistances
          rows={[...gridRows(sheet).rows, ...(plannedGrid ? plannedDistanceRows(plannedGrid.rows) : [])]}
          tags={[...new Set([...gridRows(sheet).tags, ...(plannedGrid ? plannedTags(plannedGrid.rows) : [])])]}
          note={plannedGrid && plannedGrid.sources.length > 0 ? <PlannedSources sources={plannedGrid.sources} /> : undefined}
        />
        <CardFigures sheet={sheet} card="the-grid" lead="Also measured" />
      </Block>
      {/* the route step waits for the power house: say so until it lands */}
      {routeWait && <p className="note" data-testid="route-wait">{routeWait}</p>}
      {/* the ranks in the part about how far the grid is (ranksContext.tsx) */}
      <RanksHere />
      </>
              ),
            },
            ...(route && route.status === "computed"
              ? [
                  {
                    id: "route",
                    title: "The MV route",
                    body: (
        <Block
          title="The MV route to the grid"
          how="From the power house along the roads, attaching anywhere on the line (Ceccato et al. 2025). A km across country is priced at the off-road multiplier times a km beside a road; the multiplier is a labelled placeholder."
        >
          <div className="note" data-testid="route-basis">
            Kilometres from the power house: in a straight line, along the route, and as priced; on roads is the route&apos;s share
            beside a road. {route.roads.segments ?? 0} road segments read; off-road multiplier {String(route.parameters.offroad_multiplier)}{" "}
            <TagChip tag="default" />
          </div>
          <ScrollBox label="The MV route to the grid">
            <table className="t route-table" data-testid="grid-route">
              <thead>
                <tr>
                  <th>To the</th>
                  <th className="n">straight</th>
                  <th className="n">along the route</th>
                  <th className="n">on roads</th>
                  <th className="n">priced</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(route.routes).map(([k, r]) => (
                  <tr key={k}>
                    <td>{routeLabel(k, r.label)}</td>
                    <td className="n">{r.straight_km.toFixed(1)}</td>
                    <td className="n">{r.route_km.toFixed(1)}</td>
                    <td className="n">{Math.round(r.road_share * 100)}%</td>
                    <td className="n">{r.priced_km.toFixed(1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollBox>
        </Block>
                    ),
                  },
                  // The corridor along that route, read when the part opens
                  {
                    id: "corridor",
                    title: "Grid corridor",
                    body: (
                      <GridCorridorPanel
                        {...corridor}
                        band={corridorBand}
                        setBand={setCorridorBand}
                        route={corridorRoute}
                        setRoute={setCorridorRoute}
                        routeName={(k) => routeLabel(k, route.routes[k]?.label)}
                        tariff={corridorTariff}
                        pricedKm={pricedKm}
                        onShow={() => {
                          setCorridorPart(true);
                          setShowCorridor(true);
                        }}
                      />
                    ),
                  },
                ]
              : []),
          ]}
        />
      )}
      {/* the map's layers sit under the chart, so the route's table can be the tab's last block, in
         its one scroll box */}
      {on("the-grid") && (
      // the layers' toggles on the map, not in the card
      <OnMap title="The grid">
        <div className="chips">
          {(
            [
              ["grid near the site", showGrid, setShowGrid],
              ...(routes ? [[ROUTE_CHIP, showRoute, setShowRoute]] : []),
              ["national grid", showNational, setShowNational],
              ["protected areas", showProtected, setShowProtected],
              ["lit buildings", showServed, setShowServed],
              ...(route && route.status === "computed" ? [["grid corridor", showCorridor, setShowCorridor]] : []),
            ] as [string, boolean, (b: boolean) => void][]
          ).map(([label, on, set]) => (
            <label className="chip" key={label}>
              <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} />
              {label}
            </label>
          ))}
          {minigridsSupported(config) && (
            <label className="chip" title={minigridChip(mini).title} data-testid="minigrid-chip">
              <input
                type="checkbox"
                checked={showMinigrids && mini !== null}
                disabled={minigridChip(mini).disabled}
                onChange={(e) => setShowMinigrids(e.target.checked)}
              />
              {MINIGRID_CHIP}
            </label>
          )}
        </div>
      </OnMap>
      )}
      {on("served-today") && (
      <Block
        title="Served today"
        how="Per building, an HREA lightscore of at least 0.5 (the HREA authors' cut-off) and a line or mini-grid within the drop distance: evidence of service, shown as a warning. An OSM-mapped line counts when it is a distribution line, up to the MV ceiling (33 kV by default; 66 kV is sub-transmission) or an untagged minor line or cable; a sub-transmission or transmission line above it, or a power line with no voltage tag, is reported as context, since no service drop hangs from it. By default no building is excluded on it, since the whole community is treated as unelectrified (the Assumptions drawer, under Community). With that switch off, a building lit with an OSM-mapped distribution line within the drop distance is excluded with its homestead; a gridfinder line (an estimate) or a DRE Atlas record alone never excludes one. The drop distance is a design choice, tagged default. Night lights miss most mini-grids, so a dark building is never called unserved on that alone."
      >
        {/* the ring is the share lit, not the share served: it says so under it, beside the
            sentence on what served means; the rows take the width under both */}
        <div className="row served-top">
          <figure className="served-ring" data-testid="served-ring">
            <Ring share={lit ?? 0} label="Share of buildings lit at night" />
            <figcaption className="note">lit at night</figcaption>
          </figure>
          <ServedLead drop={sheet.parameters?.drop_distance_m} />
        </div>
        {(() => {
          // the lit areas' reading, where the route gives them
          const l = areasLine(served);
          return l ? (
            <p className="note served-areas" data-testid="served-areas-line">
              {l.lead}
              {l.gap && (
                <>
                  {" "}(buildings within <span className="num">{fmt(l.gap.value, 0)} m</span> <TagChip tag={l.gap.tag} /> of one another)
                </>
              )}
              {l.rest}
            </p>
          ) : null;
        })()}
        {/* the four rows that answer the tab, then each source's evidence as part of the card,
           under its own header and last, in its own box, never in a fold */}
        <KV rows={kvOf(sheet.indicators.filter((i) => i.section.startsWith("3.2") && SERVED_ROWS.has(i.key)))} />
        {(() => {
          const evidence = sheet.indicators.filter((i) => i.section.startsWith("3.2") && !SERVED_SUMMARY.has(i.key));
          return evidence.length ? (
            <>
              <div className="sub-h" data-testid="served-evidence-head">
                The evidence near the site, source by source<span>{evidence.length} sources</span>
              </div>
              <ScrollBox label="The evidence near the site, source by source">
                <div className="kvbox">
                  <KV rows={kvOf(evidence)} />
                </div>
                {/* the ranks at the box's end, so it never draws over the card (ranksContext.tsx) */}
                <RanksHere />
              </ScrollBox>
            </>
          ) : (
            <RanksHere />
          );
        })()}
      </Block>
      )}
      {on("land-cover") && land.length > 0 && (
        <Block title="Land cover">
          <Stack label="Land cover" parts={land} />
        </Block>
      )}
      {/* B1: the land-use maps here, the tree cover lost and the crops grown nearby on Trees and
         crops, so each sub-page is about one screen */}
      {on("land-cover") && <LandChangeBlocks runId={study.runId} part="use" />}
      {on("land-cover") && <CardFigures sheet={sheet} card="land-cover" />}
      {on("trees-and-crops") && <LandChangeBlocks runId={study.runId} part="trees" />}
      {/* The country's settlements by their index, the site ringed, on the page without a click,
         beside the wealth card where the panel is wide and under it where it is not; where this
         place sits among them follows (RankBlock) */}
      {on("wealth") && (
        <div className="wealth-pair">
          <div className="wealth-pair-grid">
            <WealthBlock w={sheet.wealth ?? null} index={ind(sheet, "place.wealth_index")?.value} />
            <RwiNationalMap iso3={sheet.iso3} centre={study.site?.site.centroid ?? null} country={countryName(sheet)} />
          </div>
        </div>
      )}
      {on("wealth") && <WealthCredit />}
      {on("terrain") && <TerrainTab runId={study.runId} lens={study.lens} />}
    </>
  );
}

/** The grid's distances: the kit's chart, its title the nearest feature by its full reader name
 * ("the under MV line" came of a kind's first word), the figures' tags beside it. */
export function GridDistances({ rows, tags, note }: { rows: GridRow[]; tags?: Tag[]; note?: ReactNode }) {
  return <DistanceChart title={gridTitle(rows)} rows={rows} tags={tags} note={note} />;
}

/** The MV route table's row names, short, as the chart names the same features (the table's names
 * ran to three lines). */
export function routeLabel(key: string, label?: string): string {
  if (key === "current") return "Mapped connection point";
  if (key === "as_of") {
    const when = /\bas of .+$/.exec(label ?? "")?.[0] ?? "as of the study year";
    return `Mapped connection point, ${when}`;
  }
  if (key === "gridfinder") return PREDICTED_KIND;
  return gridDistanceLabel({ key, label });
}

/** The chart's title: the nearest feature, named by its row's phrase. */
export function gridTitle(rows: GridRow[]): string {
  const near = rows.filter((r) => r.centre !== null).sort((a, b) => (a.centre as number) - (b.centre as number))[0];
  if (!near) return "No grid feature found within 300 km";
  const km = near.centre as number;
  const d = (v: number) => `${fmt(v, v < 10 ? 1 : 0)} km`;
  // each figure by its basis (the headline's edge distance, the chart's centre distance and the
  // route table's read as one line's three distances)
  const edge = near.edge !== null && near.edge < km ? `, ${d(near.edge)} from its edge` : "";
  return `Nearest: ${near.phrase}, ${d(km)} from the site's centre${edge}`;
}
