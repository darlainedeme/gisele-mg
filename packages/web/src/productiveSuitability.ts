import type { Rec } from "./pages/common";
import { combine, type PendingChange } from "./pending";
import { numberOf, rowsOf, words } from "./productiveView";
import type { RunParams, Tag } from "./types";

export const DROPPED_PLACEMENTS = "block4.productive_dropped_placements";

type Position = [number, number];

interface Placement {
  id: string;
  position: Position;
  score: number | null;
  kept: boolean;
}

export interface ActivitySuitability {
  id: string;
  name: string;
  scores: unknown[];
  placements: Placement[];
  // how the site's score is built, where the run stores it
  build?: ScoreBuild | null;
}

/** One criterion an activity is scored on, as productive use v2 stores it on its candidate. */
export interface Criterion {
  component: string;
  id: string;
  feature: string | null;
  value: number | null;
  threshold: number | null;
  gate: string | null;
  passed: boolean | null;
  score: number | null;
  weight: number | null;
  source: string | null;
  quality: string | null;
}

/** An activity's site score: each component's weight and score, their weighted sum, the criteria
 * behind each component. */
export interface ScoreBuild {
  score: number | null;
  components: { name: string; weight: number; score: number | null }[];
  criteria: Criterion[];
}

/** The build of a candidate's score from its stored components, weights and criteria, or null
 * where the run stores none. */
export function scoreBuild(row: Rec): ScoreBuild | null {
  const weights = (row.weights ?? {}) as Record<string, unknown>;
  const comps = (row.components ?? {}) as Record<string, unknown>;
  const names = Object.keys(weights).filter((k) => numberOf(weights[k]) !== null);
  if (!names.length) return null;
  const components = names
    .map((name) => ({ name, weight: numberOf(weights[name])!, score: numberOf(comps[name]) }))
    .sort((a, b) => b.weight - a.weight);
  const criteria = rowsOf(row.criteria).map((c) => ({
    component: typeof c.component === "string" ? c.component : "other",
    id: typeof c.criterion_id === "string" ? c.criterion_id : "",
    feature: typeof c.feature === "string" ? c.feature : null,
    value: numberOf(c.value),
    threshold: numberOf(c.threshold),
    gate: typeof c.gate === "string" ? c.gate : null,
    passed: typeof c.passed === "boolean" ? c.passed : null,
    score: numberOf(c.score),
    weight: numberOf(c.weight),
    source: typeof c.source === "string" ? c.source : null,
    quality: typeof c.quality === "string" ? c.quality : null,
  }));
  return { score: numberOf(row.score), components, criteria };
}

/** The weights in a line, for a square's hover: "resource 45%, market 35%, demand 20%". */
export function weightsLine(b: ScoreBuild | null | undefined): string | null {
  return b?.components.length ? b.components.map((c) => `${c.name} ${Math.round(c.weight * 100)}%`).join(", ") : null;
}

interface SavedSuitability {
  cellM: number;
  centers: unknown[];
  tag: Tag | null;
  activities: ActivitySuitability[];
}

export interface SuitabilityCell {
  position: Position;
  score: number;
  // the activity's weights, for the square's hover: per-square factor parts are not stored
  weights?: string | null;
}

function positionOf(lon: unknown, lat: unknown): Position | null {
  const x = numberOf(lon);
  const y = numberOf(lat);
  return x !== null && y !== null && Math.abs(x) <= 180 && Math.abs(y) <= 90 ? [x, y] : null;
}

/** Join the saved grid and placements to the catalogue names by activity ID. */
export function savedSuitability(record: Rec | null): SavedSuitability | null {
  const surface = record?.surface as Rec | undefined;
  const cellM = numberOf(surface?.cell_m);
  if (cellM === null || cellM <= 0 || !Array.isArray(surface?.cells)) return null;
  const scores = (surface.activities ?? {}) as Record<string, Rec | undefined>;
  const placements = new Map<string, Placement[]>();
  for (const row of rowsOf(record?.placements)) {
    const position = positionOf(row.lon, row.lat);
    if (!position || typeof row.id !== "string" || typeof row.activity_id !== "string" || typeof row.kept !== "boolean") continue;
    const list = placements.get(row.activity_id) ?? [];
    list.push({ id: row.id, position, score: numberOf(row.score), kept: row.kept });
    placements.set(row.activity_id, list);
  }
  const activities = rowsOf((record?.v2 as Rec | undefined)?.candidates).flatMap((row) => {
    if (typeof row.activity_id !== "string") return [];
    const name = words(row.name);
    const score = Object.hasOwn(scores, row.activity_id) ? scores[row.activity_id]?.score : undefined;
    if (!name || !Array.isArray(score)) return [];
    // the score's build only where the run stores its weights
    const build = scoreBuild(row);
    return [{ id: row.activity_id, name, scores: score, placements: placements.get(row.activity_id) ?? [], ...(build ? { build } : {}) }];
  });
  const tag = surface.tag === "default" || surface.tag === "proxy" ? surface.tag : null;
  return { cellM, centers: surface.cells, tag, activities: activities.sort((a, b) => a.name.localeCompare(b.name)) };
}

/** Each score uses the same index as its centre, including where a cell is missing. */
export function suitabilityCells(centers: unknown[], scores: unknown[], weights: string | null = null): SuitabilityCell[] {
  return centers.flatMap((center, i) => {
    const position = Array.isArray(center) ? positionOf(center[0], center[1]) : null;
    const score = numberOf(scores[i]);
    return position && score !== null && score >= 0 && score <= 1 ? [{ position, score, ...(weights ? { weights } : {}) }] : [];
  });
}

export function assumptionValue(raw: unknown): unknown {
  return raw && typeof raw === "object" && "value" in raw ? raw.value : raw;
}

function droppedIds(raw: unknown): Set<string> {
  const value = assumptionValue(raw);
  return new Set(Array.isArray(value) ? value.filter((id): id is string => typeof id === "string") : []);
}

const placementChangeId = (id: string) => `productive.placement.${id}`;

/** One user edit per placement, composed with every earlier edit to the run's assumptions. */
export function placementChange(placementId: string, label: string, keep: boolean): PendingChange {
  return {
    id: placementChangeId(placementId),
    label: `${keep ? "Keep" : "Drop"} ${label}`,
    page: "productive",
    keys: [DROPPED_PLACEMENTS],
    apply: ({ assumptions }) => {
      const dropped = droppedIds(assumptions?.[DROPPED_PLACEMENTS]);
      if (keep) dropped.delete(placementId);
      else dropped.add(placementId);
      return { assumptions: { ...assumptions, [DROPPED_PLACEMENTS]: [...dropped].sort() } };
    },
  };
}

export interface PlacementReview extends Placement {
  number: number;
  nextKept: boolean;
  queued: boolean;
}

export function reviewPlacements(
  placements: Placement[], params: Partial<RunParams>, pending: PendingChange[],
): PlacementReview[] {
  // The same drop list can also be edited in Assumptions, so show the choice Run will use.
  const changes = pending.filter((c) => c.keys.includes(DROPPED_PLACEMENTS));
  const next = combine(params, changes).assumptions;
  const dropped = droppedIds(next?.[DROPPED_PLACEMENTS]);
  const queued = new Set(changes.map((c) => c.id));
  return placements.map((row, i) => {
    const nextKept = next ? !dropped.has(row.id) : row.kept;
    return { ...row, number: i + 1, nextKept, queued: nextKept !== row.kept || queued.has(placementChangeId(row.id)) };
  });
}
