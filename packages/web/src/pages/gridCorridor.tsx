// Every figure is the read-only route's (`GET /api/runs/{run}/grid-corridor`), which reads only
// what the run and the buckets already store; this module draws it on The grid's map and in one
// panel. Communities are aggregates of the DRE Atlas's settlements: no household or building is
// shown.

import { useEffect, useState, type ReactNode } from "react";
import { GeoJsonLayer, ScatterplotLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { api } from "../api";
import { TAG_TEXT, TagChip, fmt, fmtGrouped, fmtShare } from "../components/Num";
import { Block, KV, type KvRow } from "../components/ui";
import type { Tag } from "../types";
import { OI, hex } from "./legends";
import { Legend } from "./maps";
import "./gridCorridor.css";

export type CorridorCommunity = {
  id: string;
  name?: string | null;
  lon: number;
  lat: number;
  population?: number | null;
  connections?: number | null;
  demand_kwh_day?: number | null;
  demand_estimated?: boolean;
  mv_km?: number | null;
  lit?: boolean;
};

type N = number | null | undefined;

export type CorridorComputed = {
  status: "computed";
  lens?: string;
  route: { key: string; label?: string; route_km: number; keys?: string[]; priced_by_block9?: string | null };
  band: { km: number; choices?: number[]; rule?: string; inside?: string };
  geometry: { line: GeoJSON.Geometry; band: GeoJSON.Geometry };
  study?: CorridorCommunity[];
  study_rule?: string;
  // communities already at the grid, shown apart and not counted
  at_grid?: { count?: N; population?: N; rule?: string; communities?: CorridorCommunity[] } | null;
  communities?: CorridorCommunity[];
  truncated?: boolean;
  totals: {
    communities?: N; population?: N; area_km2?: N; density_per_km2?: N; people_per_km?: N; connections?: N;
    demand_kwh_day?: N; demand_estimated_communities?: N; lit_share?: N; served_share?: N;
    communities_with_night_light?: N; mv_km?: { median?: N; min?: N; max?: N } | null;
  };
  cost?: { per_km_usd?: N; route_km?: N; priced_km?: N; line_usd?: N; per_person_usd?: N; per_community_usd?: N } | null;
  shared?: {
    study_share?: N; study_connections?: N; per_connection_usd?: N;
    block9_grid_per_connection_usd?: N; block9_minigrid_per_connection_usd?: N; label?: string;
  } | null;
  facilities?: { health?: N; schools?: N; productive_places?: N } | null;
  estimates?: string;
  partial?: string[];
};

export type CorridorAnswer =
  | CorridorComputed
  | { status: "no_route"; message?: string; keys?: string[] }
  | { status: "unavailable"; message?: string };

/** The band choices, the default an assumption. */
export const BANDS = [1, 2, 5] as const;
export const DEFAULT_BAND = 2;

// The framing, one line each, word for word
export const FRAMING = {
  screen: "This is an indicative screen, not a network plan. The least-cost network is a full planning problem that GISEle-L does not solve here.",
  planner: "For a planner: a dense corridor strengthens the case for extending the grid this way.",
  developer: "For a mini-grid developer: a dense corridor raises the risk the grid arrives at this site.",
  reliability: "Grid cost advantage does not account for grid reliability.",
  facilities: "Schools and health facilities from the national lists; businesses from Overture.",
};
// the trunk share's label: no figure may stand against the like-for-like answer, so the share is
// never a whole grid cost
export const TRUNK_LABEL =
  "trunk line only; no spurs, transformers or low-voltage network; not a whole grid cost, so not to be set against the mini-grid's";
// the study's own pair, on the route block 9 prices only
export const STUDY_PAIR_LABEL = "grid side before the like-for-like adjustment: it takes the village network at hardware cost only";
// under the shared break-even
export const SHARES_LINE =
  "Shares use the DRE Atlas's demand estimate for every community, the study included. The study's own figures beside it come from its run.";
const ATLAS = "the settlement atlas (VIDA for ESMAP, the World Bank and IFC, CC BY 4.0)";

/** The corridor's answer for a run, read on request; held per run, route, band and lens. */
export function useGridCorridor(runId: string | null, route: string | null, band: number, lens: string) {
  const [state, setState] = useState<{ key: string; answer?: CorridorAnswer; error?: string } | null>(null);
  const [attempt, setAttempt] = useState(0);
  const key = runId ? `${runId}|${route ?? ""}|${band}|${lens}|${attempt}` : "";
  useEffect(() => {
    if (!runId) return;
    const ctl = new AbortController();
    api
      .gridCorridor(runId, { route, band, lens }, ctl.signal)
      .then((answer) => !ctl.signal.aborted && setState({ key, answer }))
      .catch((e: unknown) => !ctl.signal.aborted && setState({ key, error: e instanceof Error ? e.message : String(e) }));
    return () => ctl.abort();
    // the key carries every input
  }, [key]);
  const now = state?.key === key ? state : null;
  return {
    answer: now?.answer ?? null,
    error: now?.error ?? null,
    loading: !!runId && !now,
    retry: () => setAttempt((a) => a + 1),
  };
}

export const computed = (a: CorridorAnswer | null): CorridorComputed | null => (a?.status === "computed" ? a : null);

const radius = (people: N) => Math.min(18, Math.max(3, Math.sqrt(Math.max(0, people ?? 0)) / 9));

/** The band, the route and the communities on the map, the study's own apart. */
export function corridorLayers(a: CorridorComputed | null) {
  if (!a) return [];
  return [
    new GeoJsonLayer({
      id: "corridor-band",
      data: { type: "Feature", geometry: a.geometry.band, properties: {} } as GeoJSON.Feature,
      filled: true,
      stroked: true,
      getFillColor: [...OI.orange, 38],
      getLineColor: [...OI.orange, 210],
      getLineWidth: 1.5,
      lineWidthUnits: "pixels",
    }),
    new GeoJsonLayer({
      id: "corridor-line",
      data: { type: "Feature", geometry: a.geometry.line, properties: {} } as GeoJSON.Feature,
      stroked: true,
      getLineColor: OI.ink,
      getLineWidth: 2,
      lineWidthUnits: "pixels",
      pickable: true,
    }),
    new ScatterplotLayer<CorridorCommunity>({
      id: "corridor-communities",
      data: a.communities ?? [],
      getPosition: (c) => [c.lon, c.lat],
      getRadius: (c) => radius(c.population),
      radiusUnits: "pixels",
      getFillColor: [...OI.orange, 225],
      stroked: true,
      getLineColor: [255, 255, 255, 230],
      lineWidthUnits: "pixels",
      getLineWidth: 1,
      pickable: true,
    }),
    new ScatterplotLayer<CorridorCommunity>({
      id: "corridor-at-grid",
      data: a.at_grid?.communities ?? [],
      getPosition: (c) => [c.lon, c.lat],
      getRadius: (c) => radius(c.population),
      radiusUnits: "pixels",
      getFillColor: [...OI.grey, 170],
      stroked: true,
      getLineColor: OI.ink,
      lineWidthUnits: "pixels",
      getLineWidth: 1,
      pickable: true,
    }),
    new ScatterplotLayer<CorridorCommunity>({
      id: "corridor-study",
      data: a.study ?? [],
      getPosition: (c) => [c.lon, c.lat],
      getRadius: (c) => radius(c.population) + 2,
      radiusUnits: "pixels",
      getFillColor: [...OI.blue, 235],
      stroked: true,
      getLineColor: OI.ink,
      lineWidthUnits: "pixels",
      getLineWidth: 2,
      pickable: true,
    }),
  ];
}

// one view per answer: a fresh array each render would set the map again on every render, which
// renders the page again, without end
const VIEWS = new WeakMap<CorridorComputed, [number, number, number, number] | null>();

/** The map's view of the band: its bounds, [west, south, east, north], the same array for the
 * same answer. */
export function corridorBounds(a: CorridorComputed | null): [number, number, number, number] | null {
  if (!a) return null;
  if (!VIEWS.has(a)) VIEWS.set(a, boundsOf(a));
  return VIEWS.get(a) ?? null;
}

function boundsOf(a: CorridorComputed): [number, number, number, number] | null {
  const xs: number[] = [];
  const ys: number[] = [];
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number" && typeof c[1] === "number") {
      xs.push(c[0]);
      ys.push(c[1]);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  walk((a.geometry.band as { coordinates?: unknown }).coordinates);
  return xs.length ? [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] : null;
}

/** What "already at the grid" means on a route: on the predicted line's route a community next to
 * the predicted line is set apart too. */
export const atGridLine = (route?: string | null) =>
  route === "gridfinder" ? "a mapped or predicted MV line within the band's width" : "a mapped MV line within the band's width";

/** A community's line on hover: its people, connections, energy and light, never a household. */
export function corridorTip(info: PickingInfo, route?: string | null): string | null {
  const id = info.layer?.id;
  if (id === "corridor-line") return "The MV route the corridor follows";
  if (id !== "corridor-communities" && id !== "corridor-study" && id !== "corridor-at-grid") return null;
  const c = info.object as CorridorCommunity | undefined;
  if (!c) return null;
  const name = c.name || "A community";
  if (id === "corridor-study") return `${name}: the study's own community, not counted in the corridor`;
  if (id === "corridor-at-grid") return `${name}: already at the grid, ${atGridLine(route)}; not counted`;
  const parts = [
    `${name}`,
    c.population != null ? `${fmtGrouped(c.population)} people` : null,
    c.connections != null ? `${fmtGrouped(c.connections)} connections` : null,
    c.demand_kwh_day != null ? `${fmt(c.demand_kwh_day, 0)} kWh a day${c.demand_estimated ? " (estimated)" : ""}` : null,
    c.lit ? "lit at night" : null,
    c.mv_km != null ? `${fmt(c.mv_km, 1)} km to the nearest MV line` : null,
  ];
  return parts.filter(Boolean).join(" · ");
}

export function CorridorLegend({ band }: { band: number }) {
  return (
    <Legend
      title="Grid corridor"
      items={[
        [`the band, ${band} km either side of the route`, hex(OI.orange), "box"],
        ["the MV route it follows", hex(OI.ink), "line"],
        ["a community, sized by its people", hex(OI.orange), "dot"],
        ["the study's own community, not counted", hex(OI.blue), "dot"],
        ["a community already at the grid, not counted", hex(OI.grey), "dot"],
      ]}
    />
  );
}

const usd = (v: N) => (v == null ? "not available" : `USD ${fmtGrouped(v)}`);
const count = (v: N) => (v == null ? "not available" : fmtGrouped(v));
const communities = (v: N) => (v == null ? "not available" : `${fmtGrouped(v)} ${v === 1 ? "community" : "communities"}`);
const row = (label: string, value: ReactNode, tag: Tag, source: string, field: string): KvRow => [
  label,
  <span key={field} data-testid={`corridor-${field}`}>
    {/* the chip names its source on every tag, a proxy's as well as an assumption's */}
    {value} <TagChip tag={tag} source={source} hover={`${TAG_TEXT[tag]}. Source: ${source}`} />
  </span>,
  field,
];

/** The panel: the band control, the figures with their sources, and the framing. */
export function GridCorridorPanel({
  answer,
  error,
  loading,
  retry,
  band,
  setBand,
  route,
  setRoute,
  routeName,
  tariff,
  pricedKm,
  onShow,
}: {
  answer: CorridorAnswer | null;
  error: string | null;
  loading: boolean;
  retry: () => void;
  band: number;
  setBand: (km: number) => void;
  route: string | null;
  setRoute: (key: string | null) => void;
  routeName: (key: string) => string;
  tariff: string;
  // the length the business model prices this route at, as the page reads block 9
  pricedKm?: (route: string) => number | null;
  onShow: () => void;
}) {
  // opening the part draws the corridor on the map; its chip can take it off again
  useEffect(() => {
    onShow();
  }, []);
  const a = computed(answer);
  const control = (
    <span className="seg" role="group" aria-label="Band either side of the route" data-testid="corridor-band">
      {BANDS.map((km) => (
        <button key={km} className={band === km ? "on" : ""} aria-pressed={band === km} onClick={() => setBand(km)}>
          {km === DEFAULT_BAND ? `${km} km (assumption)` : `${km} km`}
        </button>
      ))}
    </span>
  );
  const how = a ? (
    <>
      <p>{a.band.rule ? `The band: ${a.band.rule}.` : null} {a.band.inside ? `A community is in it when ${a.band.inside.replace(/^a community is in the band when /, "")}.` : null}</p>
      {a.study_rule && <p>Kept apart: {a.study_rule}.</p>}
      {a.at_grid?.rule && <p>Also apart: {a.at_grid.rule}.</p>}
      {a.estimates && <p>{a.estimates}</p>}
    </>
  ) : undefined;
  return (
    <Block title="The grid corridor" aside={control} how={how}>
      <div className="corridor-panel">
      <p className="note" data-testid="corridor-screen">{FRAMING.screen}</p>
      {error ? (
        <div className="note" role="alert" data-testid="corridor-error">
          The corridor could not be read. <button className="link" onClick={retry}>Try again</button>
        </div>
      ) : loading || !answer ? (
        <p className="muted" role="status" data-testid="corridor-loading">Reading the corridor around the MV route, a few seconds the first time.</p>
      ) : answer.status === "no_route" ? (
        <p data-testid="corridor-none">This run stores no MV route{route ? ` to the ${routeName(route).toLowerCase()}` : ""} to the grid, so there is no corridor to screen.</p>
      ) : answer.status === "unavailable" ? (
        <p data-testid="corridor-none">The communities this screen counts are built for Mozambique so far, so this country&apos;s corridor cannot be screened yet.</p>
      ) : a ? (
        <CorridorFigures a={a} route={route} setRoute={setRoute} routeName={routeName} tariff={tariff} pricedKm={pricedKm} />
      ) : null}
      <p className="note" data-testid="corridor-framing">
        {FRAMING.planner} {FRAMING.developer} {FRAMING.reliability}
      </p>
      </div>
    </Block>
  );
}

function CorridorFigures({
  a,
  route,
  setRoute,
  routeName,
  tariff,
  pricedKm,
}: {
  a: CorridorComputed;
  route: string | null;
  setRoute: (key: string | null) => void;
  routeName: (key: string) => string;
  tariff: string;
  pricedKm?: (route: string) => number | null;
}) {
  const t = a.totals;
  const keys = a.route.keys ?? [a.route.key];
  const priced = a.route.priced_by_block9 ?? null;
  const estimated = t.demand_estimated_communities ?? 0;
  const lineSource = "the business model's MV line cost a km, operation included, on this view";
  // the line priced on block 9's length with both lengths shown; where the route does not carry it,
  // the two lengths side by side, never both
  const routeKm = fmt(a.route.route_km, 1);
  const pricedRoute = a.cost?.priced_km;
  const pricedPage = pricedRoute == null ? pricedKm?.(a.route.key) ?? null : null;
  const length = pricedRoute != null
    ? `, over ${fmt(pricedRoute, 1)} km priced (${routeKm} km along the roads, off-road stretches weighted)`
    : pricedPage != null ? `; line length: road route, ${routeKm} km; Summary prices ${fmt(pricedPage, 1)} km` : "";
  const studyPair = priced !== null && a.route.key === priced;
  const rows: KvRow[] = [
    [
      "Route",
      <span key="route" data-testid="corridor-route">
        to the{" "}
        {keys.length > 1 ? (
          <select className="corridor-pick" aria-label="The route the corridor follows" value={route ?? a.route.key} onChange={(e) => setRoute(e.target.value === priced ? null : e.target.value)}>
            {keys.map((k) => (
              <option key={k} value={k}>{routeName(k).toLowerCase()}{k === priced ? " (priced)" : ""}</option>
            ))}
          </select>
        ) : (
          routeName(a.route.key).toLowerCase()
        )}
        , {fmt(a.route.route_km, 1)} km along the roads <TagChip tag="proxy" source="the run's MV route, along mapped roads" />
      </span>,
      "route",
    ],
    row(
      "In the band, the study apart",
      <>{communities(t.communities)}{a.truncated ? " (the map draws 2,000)" : ""}, {count(t.population)} people: {count(t.density_per_km2)} a km² over {t.area_km2 == null ? "–" : fmt(t.area_km2, 1)} km², {count(t.people_per_km)} a km of line</>,
      "proxy", ATLAS, "communities",
    ),
    row(
      "Energy needs",
      <>{count(t.demand_kwh_day)} kWh a day, {count(t.connections)} connections{estimated > 0 ? `; ${estimated} ${estimated === 1 ? "community" : "communities"} estimated` : ""}</>,
      estimated > 0 ? "default" : "proxy", estimated > 0 ? `${ATLAS}; where it gives none, ${a.estimates ?? "an estimate"}` : ATLAS, "energy",
    ),
    row(
      "Lit at night",
      <>{communities(t.communities_with_night_light)}; {t.lit_share == null ? "–" : fmtShare(t.lit_share)} of buildings in lit areas, {t.served_share == null ? "–" : fmtShare(t.served_share)} served by a mapped line</>,
      "proxy", "HREA 2020 for the shares; the settlement atlas's night-light flag for the communities", "lit",
    ),
    row(
      "To the nearest MV line",
      <>
        {t.mv_km?.median == null ? "not available" : <>median {fmt(t.mv_km.median, 1)} km, {fmt(t.mv_km.min ?? 0, 1)} to {fmt(t.mv_km.max ?? 0, 1)} km</>}
        {a.at_grid && (a.at_grid.count ?? 0) > 0 && <>; {communities(a.at_grid.count)} already at the grid, apart ({count(a.at_grid.population)} people)</>}
      </>,
      "proxy", `each community's nearest MV line, mapped or predicted; already at the grid with ${atGridLine(a.route.key)}`, "mv",
    ),
    row(
      "Facilities in the band",
      <>{count(a.facilities?.health)} health facilities, {count(a.facilities?.schools)} schools, {count(a.facilities?.productive_places)} businesses</>,
      "proxy", FRAMING.facilities, "facilities",
    ),
    row(
      "Indicative line cost",
      <>{usd(a.cost?.line_usd)} at {usd(a.cost?.per_km_usd)} a km{length}: {usd(a.cost?.per_person_usd)} a person, {usd(a.cost?.per_community_usd)} a community</>,
      "default", lineSource, "cost",
    ),
    row(
      "Shared break-even",
      <>{usd(a.shared?.per_connection_usd)} per study connection, its {a.shared?.study_share == null ? "–" : fmtShare(a.shared.study_share)} share of the corridor&apos;s demand ({TRUNK_LABEL})</>,
      "default", `${lineSource}, shared by the atlas's demand`, "shared",
    ),
    // the study's own pair on the route block 9 prices its verdict on only
    ...(studyPair
      ? [row(
          "This study, per connection",
          <>grid {usd(a.shared?.block9_grid_per_connection_usd)}, mini-grid {usd(a.shared?.block9_minigrid_per_connection_usd)}, for {count(a.shared?.study_connections)} connections {tariff}; {STUDY_PAIR_LABEL}</>,
          "default", "the business model's grid and mini-grid comparison for this run, on this view", "study",
        )]
      : []),
  ];
  return (
    <>
      {a.partial && a.partial.length > 0 && (
        <p className="note" data-testid="corridor-partial">Some figures could not be read this time and show as not available.</p>
      )}
      <KV rows={rows} />
      <p className="note" data-testid="corridor-sources">
        <span data-testid="corridor-shares">{SHARES_LINE}</span> {FRAMING.facilities} Communities: {ATLAS}, joined within 500 m as Find sites joins them.
      </p>
    </>
  );
}
