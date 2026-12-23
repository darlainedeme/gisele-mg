// Context, Land cover: how the land around the site has changed and what is grown near it. Read on
// request by GET /api/runs/{run_id}/land-change, never part of the run: no number of the study
// moves.

import { useEffect, useState } from "react";
import { api } from "../api";
import { Sankey } from "../charts/kit";
import { ChartFrame } from "../charts/frame";
import { YearChart, type YearSeries } from "../components/charts";
import { TagChip, fmt } from "../components/Num";
import { Block } from "../components/ui";
import { MapspamLicence } from "../components/MapspamLicence";
import { cropFeeds } from "./cropFeeds";
import { CropsChart } from "./CropsChart";
import { datasetReaderName } from "./biomassReading";
import { useNarrativeExtra } from "../narrativeExtra";

/** What became what between the first year and the last, in hectares. */
export interface Transition {
  from: string;
  to: string;
  area_ha: number;
}

export interface LandUse {
  available: boolean;
  note: string | null;
  years?: number[];
  polygon?: Record<string, Record<string, number>>;
  ring?: Record<string, Record<string, number>>;
  // the rings at 2, 5 and 10 km, by their reader names ("0 to 2 km", "2 to 5 km", "5 to 10 km")
  rings?: Record<string, Record<string, Record<string, number>>>;
  transitions?: { first_year: number | null; last_year: number | null; polygon: Transition[]; rings: Record<string, Transition[]> };
  dataset: { id: string; version: string };
  attribution: string;
}

export interface LandUseSince2000 {
  available: boolean;
  note: string | null;
  years?: number[];
  polygon?: Record<string, Record<string, number>>;
  ring?: Record<string, Record<string, number>>;
  dataset: { id: string; version: string };
  attribution: string;
}

export interface MapsDisagree {
  year: number;
  threshold_pp: number;
  classes: { io_class: string; glad_class: string; io: number; glad: number; gap_pp: number }[];
}

export interface TreeLossArea {
  tree_cover_2000_ha: number;
  loss_ha: Record<string, number>;
  loss_total_ha: number;
  canopy_pct: number;
}

export interface TreeLoss {
  available: boolean;
  note: string | null;
  tile?: string;
  polygon?: TreeLossArea;
  ring?: TreeLossArea;
  dataset: { id: string; version: string };
  attribution: string;
}

export interface Crops {
  available: boolean;
  note: string | null;
  radius_km?: number;
  catchment_km?: number;
  rows?: { crop: string; t_yr: number }[];
  total_t_yr?: number;
  source?: string;
  // MapSPAM's licence and IFPRI's attribution, from the server
  licence?: string;
  attribution?: string;
  // MapSPAM's cells around the site, as the map draws them (`runLayers.cropLayer`)
  layer?: GeoJSON.FeatureCollection;
}

export interface LandChange {
  land_use: LandUse;
  land_use_since_2000?: LandUseSince2000;
  maps_disagree?: MapsDisagree | null;
  tree_loss: TreeLoss;
  crops: Crops;
  ring_m: number;
  rings_m?: number[];
}

// one colour one class, the Okabe-Ito palette the WorldCover stack uses
export const LAND_USE_COLORS: Record<string, string> = {
  water: "--oi-blue",
  trees: "--oi-green",
  "flooded vegetation": "--oi-sky",
  crops: "--oi-orange",
  "built area": "--oi-grey",
  "bare ground": "--line",
  "snow and ice": "--ink-3",
  rangeland: "--oi-purple",
};

// GLAD's general classes, each in the colour of Impact Observatory's nearest one
export const GLAD_COLORS: Record<string, string> = {
  water: "--oi-blue",
  trees: "--oi-green",
  wetland: "--oi-sky",
  cropland: "--oi-orange",
  "built-up": "--oi-grey",
  "bare and sparse vegetation": "--line",
  "snow and ice": "--ink-3",
  "dense short vegetation": "--oi-purple",
};

const pct = (v: number) => `${fmt(v * 100, v * 100 < 10 ? 1 : 0)}%`;

/** The shares by year where the reader looks: inside the outline, the 2 km ring of older runs,
 * or one of the rings at 2, 5 and 10 km by its name. */
function sharesAt(lu: LandUse | LandUseSince2000, where: string): Record<string, Record<string, number>> {
  if (where === "polygon" || where === "ring") return lu[where] ?? {};
  return (lu as LandUse).rings?.[where] ?? {};
}

/** The classes worth a line: those reaching half a per cent of the outline or ring in any year. */
export function landUseSeries(
  lu: LandUse | LandUseSince2000,
  where: string,
  colors: Record<string, string> = LAND_USE_COLORS,
): YearSeries[] {
  const by = sharesAt(lu, where);
  const years = lu.years ?? [];
  const names = Object.keys(colors).filter((n) => years.some((y) => (by[String(y)]?.[n] ?? 0) >= 0.005));
  return names.map((n) => ({
    label: n,
    color: colors[n],
    dots: true,
    points: years.map((y) => ({ year: y, value: by[String(y)]?.[n] ?? null })),
  }));
}

export function lossSeries(tl: TreeLoss): YearSeries[] {
  const out: YearSeries[] = [];
  for (const [where, color, dashed] of [
    ["polygon", "--oi-vermillion", false],
    ["ring", "--oi-green", true],
  ] as const) {
    const a = tl[where];
    if (!a) continue;
    out.push({
      label: where === "polygon" ? "inside the outline" : "in the 2 km ring",
      color,
      dashed,
      dots: true,
      points: Object.entries(a.loss_ha)
        .map(([y, v]) => ({ year: Number(y), value: v }))
        .sort((p, q) => p.year - q.year),
    });
  }
  return out;
}

/** Where the yearly land use and the Sankey can be read: inside the outline, then each ring the run
 * stores (the 2 km ring alone before). */
export function landWheres(lu: LandUse): { key: string; label: string }[] {
  const rings = Object.keys(lu.rings ?? {});
  return [
    { key: "polygon", label: "Inside the outline" },
    ...(rings.length ? rings.map((k) => ({ key: k, label: k })) : lu.ring ? [{ key: "ring", label: "0 to 2 km" }] : []),
  ];
}

/** Every place's land use in the first and the last year, inside the outline then each ring
 * outward, with the classes that reach half a per cent of any of them (every radius in one view). */
export function landEveryPlace(lu: LandUse): {
  first: number;
  last: number;
  classes: string[];
  rows: { key: string; label: string; first: Record<string, number>; last: Record<string, number> }[];
} | null {
  const years = lu.years ?? [];
  if (!lu.available || years.length < 1) return null;
  const first = years[0];
  const last = years[years.length - 1];
  const rows = landWheres(lu)
    .map((w) => {
      const by = sharesAt(lu, w.key);
      return { key: w.key, label: w.label, first: by[String(first)] ?? {}, last: by[String(last)] ?? {} };
    })
    .filter((r) => Object.keys(r.first).length || Object.keys(r.last).length);
  if (!rows.length) return null;
  const classes = Object.keys(LAND_USE_COLORS).filter((n) =>
    rows.some((r) => (r.first[n] ?? 0) >= 0.005 || (r.last[n] ?? 0) >= 0.005),
  );
  return { first, last, classes, rows };
}

/** One view of every distance: for each place, its land use in the first year and the last as two
 * thin stacked bars, one key for all. The Sankey below keeps its own choice of place. */
export function LandEveryPlace({ lu }: { lu: LandUse }) {
  const v = landEveryPlace(lu);
  if (!v || v.rows.length < 2) return null;
  const years = v.first === v.last ? [v.last] : [v.first, v.last];
  const title = `Land use at every distance, ${years.join(" and ")}`;
  return (
    <div data-testid="land-every-place">
      <ChartFrame
        compact
        title={title}
        legend={v.classes.map((n) => ({ label: n, color: `var(${LAND_USE_COLORS[n]})` }))}
        data={{
          name: "land-use-every-distance",
          header: ["Place", "Year", ...v.classes.map((n) => `${n} (share)`)],
          rows: v.rows.flatMap((r) =>
            years.map((y) => {
              const s = y === v.first ? r.first : r.last;
              return [r.label, y, ...v.classes.map((n) => s[n] ?? 0)];
            }),
          ),
        }}
      >
        {(bind) => (
          <div className="land-places">
            {v.rows.map((r) => (
              <div className="land-place" key={r.key}>
                <div className="land-place-label">{r.label}</div>
                {years.map((y) => {
                  const s = y === v.first ? r.first : r.last;
                  return (
                    <div className="land-place-bar" key={y}>
                      <span className="note num">{y}</span>
                      <div className="stack">
                        {v.classes
                          .filter((n) => (s[n] ?? 0) > 0)
                          .map((n) => (
                            <span
                              key={n}
                              {...bind(`${r.label}, ${y}: ${n} ${pct(s[n])}`)}
                              style={{ width: `${(s[n] ?? 0) * 100}%`, background: `var(${LAND_USE_COLORS[n]})` }}
                            />
                          ))}
                      </div>
                    </div>
                  );
                })}
              </div>
            ))}
          </div>
        )}
      </ChartFrame>
    </div>
  );
}

/** What became what where the reader looks, first year to last, for the Sankey. */
export function landFlows(lu: LandUse, where: string): { from: string; to: string; value: number }[] {
  const t = lu.transitions;
  const rows = where === "polygon" ? t?.polygon : t?.rings?.[where];
  return (rows ?? []).map((r) => ({ from: r.from, to: r.to, value: r.area_ha }));
}

/** The ring's shares in the last year, in words, for the line under the chart. */
export function ringLine(lu: LandUse | LandUseSince2000): string | null {
  const y = lu.years?.[lu.years.length - 1];
  const r = y !== undefined ? lu.ring?.[String(y)] : undefined;
  if (!r) return null;
  const parts = Object.entries(r)
    .filter(([, v]) => v >= 0.005)
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `${k} ${pct(v)}`);
  return parts.length ? `In the 2 km ring in ${y}: ${parts.join(", ")}.` : null;
}

/** The finding sentence's figures on Trees and crops; the ring's width is not stored, so its
 * clause drops (a radius is the run's own, never written in by hand). */
export function treeFigures(tl: TreeLoss | undefined): Record<string, string> | null {
  if (!tl?.available || !tl.polygon) return null;
  const out: Record<string, string> = { tree_ha_in: fmt(tl.polygon.tree_cover_2000_ha, 0), loss_ha_in: fmt(tl.polygon.loss_total_ha, 1) };
  if (tl.ring) Object.assign(out, { tree_ha_ring: fmt(tl.ring.tree_cover_2000_ha, 0), loss_ha_ring: fmt(tl.ring.loss_total_ha, 1) });
  return out;
}

const READS = new Map<string, Promise<LandChange>>();

/** A run's land-cover change, read once for the page's figures and its map. */
export function readLandChange(runId: string): Promise<LandChange> {
  let got = READS.get(runId);
  if (!got) {
    got = api.landChange(runId);
    READS.set(runId, got);
    // a read that failed is asked again the next time the page opens
    got.catch(() => READS.delete(runId));
  }
  return got;
}

export function LandChangeBlocks({ runId, part = "all" }: { runId: string | null; part?: LandPart }) {
  const [data, setData] = useState<{ runId: string; body: LandChange } | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setError(null);
    if (runId) {
      readLandChange(runId)
        .then((body) => live && setData({ runId, body }))
        .catch((e: unknown) => live && setError(e instanceof Error ? e.message : String(e)));
    }
    return () => {
      live = false;
    };
  }, [runId]);
  const body = data?.runId === runId ? data.body : null;
  // Trees and crops: the tree cover in 2000 and what has gone since, inside the outline and in the
  // ring around it, for the tab's finding
  useNarrativeExtra("context/trees-and-crops", part === "trees" ? treeFigures(body?.tree_loss) : null);
  if (error) return <div className="note">Land-cover change not reached: {error}</div>;
  if (!body) return <div className="note">Reading land-cover change for this place…</div>;
  return <LandChangeView body={body} part={part} />;
}

/** Where the two maps disagree over the polygon, in words, or null when they don't. */
export function disagreeLine(d: MapsDisagree | null | undefined): string | null {
  if (!d?.classes.length) return null;
  const parts = d.classes.map((c) => `${c.glad_class} on ${pct(c.glad)} of the outline by the 2000 to 2020 map, ${c.io_class} on ${pct(c.io)} by the yearly map`);
  return `The two maps disagree here in ${d.year}: ${parts.join("; ")} (a gap of ${fmt(d.threshold_pp, 0)} points or more). Both are models of satellite imagery; a field visit settles which is right.`;
}

/** The blocks for one answer of the endpoint. Each names its map in its source line only; the
 * method is in the methodology, not under the charts. */
/** Which of the view's blocks a sub-page shows: Land cover the two land-use maps, Trees and crops
 * the tree cover lost and the crops grown nearby. */
export type LandPart = "use" | "trees" | "all";

export function LandChangeView({ body, part = "all" }: { body: LandChange; part?: LandPart }) {
  const { land_use: lu, land_use_since_2000: g, tree_loss: tl, crops } = body;
  const feeds = cropFeeds(crops);
  const gRing = g ? ringLine(g) : null;
  const disagree = disagreeLine(body.maps_disagree);
  const wheres = landWheres(lu);
  const [where, setWhere] = useState("polygon");
  const at = wheres.find((w) => w.key === where) ?? wheres[0];
  const flows = landFlows(lu, at.key);
  const t = lu.transitions;
  return (
    <div data-testid="land-change">
      {part !== "trees" && g && (
        <Block title="How the land is used, 2000 to 2020">
          {g.available ? (
            <>
              <YearChart
                series={landUseSeries(g, "polygon", GLAD_COLORS)}
                yLabel="share of the outline"
                yMax={1}
                yFormat={pct}
                height={170}
              />
              {gRing && <div className="note">{gRing}</div>}
              {/* a citation keeps its source's name, as the licence asks */}
              <div className="note" data-reader-keep>
                <TagChip tag="proxy" /> {g.attribution}
              </div>
            </>
          ) : (
            <div className="note">{g.note}</div>
          )}
        </Block>
      )}
      {part !== "trees" && (
        <Block title={`How the land is used, ${lu.years?.[0] ?? 2017} to ${lu.years?.[lu.years.length - 1] ?? 2024}`}>
          {lu.available ? (
            <>
              {/* every distance in one view, where the rings are stored; an older run's outline and
                 its 2 km ring keep the yearly lines */}
              {wheres.length > 2 ? (
                <LandEveryPlace lu={lu} />
              ) : (
                <YearChart
                  series={landUseSeries(lu, at.key)}
                  yLabel={at.key === "polygon" ? "share of the outline" : `share of the ring, ${at.label}`}
                  yMax={1}
                  yFormat={pct}
                  height={170}
                />
              )}
              {/* inside the outline, then the rings at 2, 5 and 10 km around it: the place the
                 Sankey reads */}
              {wheres.length > 1 && (
                <div className="row" role="group" aria-label="Where" data-testid="land-where">
                  {wheres.map((w) => (
                    <button key={w.key} className={w.key === at.key ? "on" : ""} aria-pressed={w.key === at.key} onClick={() => setWhere(w.key)}>
                      {w.label}
                    </button>
                  ))}
                </div>
              )}
              {t?.first_year != null && t.last_year != null && flows.length > 0 && (
                <div data-testid="land-sankey">
                  <Sankey
                    title={`What became what, ${t.first_year} to ${t.last_year}, ${at.key === "polygon" ? "inside the outline" : at.label}`}
                    flows={flows}
                    left={String(t.first_year)}
                    right={String(t.last_year)}
                    unit="ha"
                    colors={LAND_USE_COLORS}
                    digits={1}
                  />
                </div>
              )}
              {disagree && (
                <div className="note" data-testid="maps-disagree">
                  {disagree}
                </div>
              )}
              <div className="note" data-reader-keep>
                <TagChip tag="proxy" /> {lu.attribution}
              </div>
            </>
          ) : (
            <div className="note">{lu.note}</div>
          )}
        </Block>
      )}
      {part !== "use" && (
        <>
          <Block title="Tree cover lost, 2001 to 2023">
            {tl.available && tl.polygon && tl.ring ? (
              <>
                <YearChart series={lossSeries(tl)} yLabel="hectares lost" height={150} />
                <div className="note" data-testid="tree-loss-line">
                  Tree cover in 2000: {fmt(tl.polygon.tree_cover_2000_ha, 0)} ha inside the outline, {fmt(tl.ring.tree_cover_2000_ha, 0)} ha
                  in the 2 km ring; lost since: {fmt(tl.polygon.loss_total_ha, 1)} ha and {fmt(tl.ring.loss_total_ha, 1)} ha.{" "}
                  <TagChip tag="proxy" />
                </div>
                <div className="note" data-reader-keep>Source: {tl.attribution}</div>
              </>
            ) : (
              <div className="note">{tl.note}</div>
            )}
          </Block>
          <Block title={`Crops grown within ${crops.radius_km ?? 10} km`}>
            {feeds ? (
              <>
                {/* Every crop the run holds, each under the machine that processes it, with the
                   finding as the chart's title */}
                <CropsChart feeds={feeds} />
                <div className="note">
                  <TagChip tag="proxy" /> Source: {datasetReaderName(crops.source ?? "mapspam-2020")}
                  {crops.source?.includes("@") ? `, version ${crops.source.split("@")[1]}` : ""}, the same figures productive use reads.
                </div>
                <MapspamLicence />
              </>
            ) : (
              <div className="note">{crops.note ?? "No crop recorded within the catchment."}</div>
            )}
          </Block>
        </>
      )}
    </div>
  );
}
