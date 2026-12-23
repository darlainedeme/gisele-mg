import { Fragment } from "react";
import type { Layer, PickingInfo } from "@deck.gl/core";
import { MaskExtension, type MaskExtensionProps } from "@deck.gl/extensions";
import { ColumnLayer, GeoJsonLayer, ScatterplotLayer, TextLayer } from "@deck.gl/layers";
import type { ActivitySuitability, PlacementReview, ScoreBuild, SuitabilityCell } from "../productiveSuitability";
import type { Tag } from "../types";
import { fmt, TagChip } from "../components/Num";
import { Block } from "../components/ui";
import { heatColor } from "./demandHeat";
import { hex, OI } from "./legends";
import { tooltip, type RGBA } from "./maps";

const HEAT = "productive-suitability";
const PLACEMENTS = "productive-placements";
const MASK = "productive-suitability-outline";
const SCORE_SOURCE = "Productive use activity criteria and placement rules";

/** Draw the saved scores on square cells centred at the locations returned by the API. */
export function suitabilityLayers(cells: SuitabilityCell[], cellM: number, outline: GeoJSON.Geometry | null): Layer[] {
  if (!cells.length) return [];
  const mask = outline && new GeoJsonLayer({
    id: MASK,
    data: { type: "Feature", geometry: outline, properties: {} } as GeoJSON.Feature,
    operation: "mask",
    stroked: false,
  });
  const grid = new ColumnLayer<SuitabilityCell, MaskExtensionProps>({
    id: HEAT,
    data: cells,
    diskResolution: 4,
    angle: 45,
    radius: cellM / Math.SQRT2,
    extruded: false,
    getPosition: (cell) => cell.position,
    getFillColor: (cell) => [...heatColor(cell.score), 220] as RGBA,
    pickable: true,
    autoHighlight: true,
    ...(mask ? { extensions: [new MaskExtension()], maskId: MASK, maskByInstance: false } : {}),
  });
  return mask ? [mask, grid] : [grid];
}

export function placementLayers(
  rows: PlacementReview[], selectedId: string | undefined, select: (id: string) => void,
): Layer[] {
  if (!rows.length) return [];
  return [
    new ScatterplotLayer<PlacementReview>({
      id: PLACEMENTS,
      data: rows,
      getPosition: (row) => row.position,
      radiusUnits: "pixels",
      getRadius: (row) => row.id === selectedId ? 13 : 10,
      getFillColor: (row) => row.nextKept ? OI.orange : OI.grey,
      stroked: true,
      lineWidthUnits: "pixels",
      getLineWidth: (row) => row.id === selectedId ? 2.5 : 1,
      getLineColor: (row) => row.id === selectedId ? OI.ink : [255, 253, 249],
      pickable: true,
      updateTriggers: { getRadius: [selectedId], getLineWidth: [selectedId], getLineColor: [selectedId] },
      onClick: ({ object }) => {
        if (object) select(object.id);
      },
    }),
    new TextLayer<PlacementReview>({
      id: `${PLACEMENTS}-labels`,
      data: rows,
      getPosition: (row) => row.position,
      getText: (row) => String(row.number),
      getColor: OI.ink,
      getSize: 12,
    }),
  ];
}

function statusOf(row: PlacementReview): string {
  if (row.queued) return row.nextKept ? "Keep queued for Run" : "Drop queued for Run";
  return row.kept ? "Kept in the saved run" : "Dropped in the saved run";
}

export function suitabilityTooltip(info: PickingInfo): string | null {
  if (info.layer?.id === HEAT && info.object) {
    const cell = info.object as SuitabilityCell;
    // the square's score and the activity's weights: the factors' parts per square are not stored,
    // so the hover gives no square's breakdown
    return `Suitability ${fmt(cell.score, 4)} out of 1${cell.weights ? `\nWeights: ${cell.weights}` : ""}`;
  }
  if (info.layer?.id === PLACEMENTS && info.object) {
    const row = info.object as PlacementReview;
    return `Placement ${row.number}\n${statusOf(row)}`;
  }
  return tooltip(info);
}

const QUALITY_TAG = (q: string | null): Tag | null => (!q ? null : /assum|placeholder/i.test(q) ? "default" : /measur/i.test(q) ? "measured" : "proxy");
const said = (id: string) => id.replaceAll("_", " ");

/** How an activity's site score is built: each component's weight and score and what it adds, the
 * criteria behind each with their tags and sources on hover, the gates apart, and the weighted
 * sum, the site's score. A weight the run gives no source for reads "placeholder, not yet
 * sourced". */
export function ScoreBuildTable({ build }: { build: ScoreBuild }) {
  const gates = build.criteria.filter((c) => !build.components.some((k) => k.name === c.component));
  return <table className="score-build" data-testid="score-build">
    <thead><tr><th scope="col">What it scores</th><th scope="col">Weight</th><th scope="col">Score</th><th scope="col">Adds</th></tr></thead>
    <tbody>
      {build.components.map((k) => <Fragment key={k.name}>
        <tr className="score-component">
          <th scope="row">{said(k.name)}</th>
          <td>{fmt(k.weight * 100, 0)}% <TagChip tag="default" hover="Placeholder, not yet sourced" /></td>
          <td>{k.score === null ? "–" : fmt(k.score, 3)}</td>
          <td>{k.score === null ? "–" : fmt(k.weight * k.score, 3)}</td>
        </tr>
        {build.criteria.filter((c) => c.component === k.name).map((c) => <tr key={`${k.name}/${c.id}`} className="score-criterion">
          <th scope="row" title={c.value !== null ? `${c.value}${c.threshold !== null ? ` against ${c.threshold}` : ""}` : undefined}>{said(c.id)}</th>
          <td></td>
          <td>{c.score === null ? "–" : fmt(c.score, 3)} <TagChip tag={QUALITY_TAG(c.quality)} hover={c.source ?? undefined} /></td>
          <td></td>
        </tr>)}
      </Fragment>)}
      {gates.map((c) => <tr key={`gate/${c.id}`} className="score-criterion">
        <th scope="row">{said(c.id)}, a condition</th>
        <td colSpan={2}>{c.passed === false ? "not met" : "met"} <TagChip tag={QUALITY_TAG(c.quality)} hover={c.source ?? undefined} /></td>
        <td></td>
      </tr>)}
    </tbody>
    <tfoot><tr><th scope="row">The site's score</th><td></td><td></td><td>{build.score === null ? "–" : fmt(build.score, 3)}</td></tr></tfoot>
  </table>;
}

export function SuitabilityKey({ name, cellM, tag }: { name: string; cellM: number; tag: Tag | null }) {
  return <div data-testid="productive-suitability-key">
    <b>Suitability for {name}</b>
    <div className="note">{fmt(cellM, 0)} m squares <TagChip tag={tag} source={SCORE_SOURCE} /></div>
    <div className="productive-suitability-ramp" style={{ background: `linear-gradient(90deg, ${[0, 0.5, 1].map((score) => hex(heatColor(score))).join(", ")})` }} />
    <div className="productive-suitability-scale note"><span>0 · Lower</span><span>1 · Higher</span></div>
  </div>;
}

export function SuitabilityReview({ activities, activity, selectActivity, hasCells, rows, placement, selectPlacement, choose }: {
  activities: ActivitySuitability[];
  activity: ActivitySuitability | undefined;
  selectActivity: (id: string) => void;
  hasCells: boolean;
  rows: PlacementReview[];
  placement: PlacementReview | undefined;
  selectPlacement: (id: string) => void;
  choose: (keep: boolean) => void;
}) {
  return <Block title="Suitability by activity">
    <label className="productive-select">Activity
      <select value={activity?.id ?? ""} onChange={(e) => selectActivity(e.target.value)}>
        <option value="">Choose an activity</option>
        {activities.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
      </select>
    </label>
    {activity && <>
      {activity.build && <ScoreBuildTable build={activity.build} />}
      {hasCells ? <>
        <p className="note">Darker squares score higher. Check promising locations on the field visit.</p>
        <button type="button" className="link productive-view-map"
          onClick={() => document.querySelector(".maplibregl-map")?.scrollIntoView({ block: "nearest" })}>
          View heat map
        </button>
      </> : <p className="note">This activity has no saved suitability cells.</p>}
      {placement ? <div className="productive-placement-review">
        <label className="productive-select">Suggested placement
          <select value={placement.id} onChange={(e) => selectPlacement(e.target.value)}>
            {rows.map((row) => <option key={row.id} value={row.id}>Placement {row.number}</option>)}
          </select>
        </label>
        {placement.score !== null && <p className="note">Suitability {fmt(placement.score, 4)} out of 1</p>}
        <p className="note" role="status">{statusOf(placement)} {placement.queued && <TagChip tag="user" />}</p>
        <div className="productive-placement-actions">
          <button type="button" aria-label={`Keep placement ${placement.number}`}
            aria-pressed={placement.queued && placement.nextKept} onClick={() => choose(true)}>Keep</button>
          <button type="button" aria-label={`Drop placement ${placement.number}`}
            aria-pressed={placement.queued && !placement.nextKept} onClick={() => choose(false)}>Drop</button>
        </div>
      </div> : <p className="note">This run suggests no placements for {activity.name}.</p>}
    </>}
  </Block>;
}
