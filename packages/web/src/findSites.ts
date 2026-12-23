// Find sites: the shapes the API answers with, the words the tab shows, and the hand-off that opens
// Site on a settlement with its estimate. Screening only: nothing here starts a study; Site's own
// button does, as for any atlas pick.

import { MAX_PICKS } from "./pages/atlasCombine";
import type { FlyTo } from "./map/MapView";

export interface ParamInfo {
  key: string;
  value: number | boolean | null;
  unit: string | null;
  tag: string; // "D" for a placeholder, else the source's tag
  basis: string;
  sources: string[];
}

export interface ScreenInfo {
  key: string;
  label: string;
  kind: "min" | "max" | "range" | "unserved";
  unit: string | null;
  on: boolean;
  value: number | null;
  value2: number | null;
  param: ParamInfo | null;
  param2: ParamInfo | null;
}

export interface ScreenSetting {
  on: boolean;
  value: number | null;
  value2: number | null;
}

export interface Settings {
  screens: Record<string, ScreenSetting>;
  weights: Record<string, number>;
}

export interface PresetInfo {
  key: string;
  label: string;
  summary: string;
  notes: string[];
  settings: Settings;
}

export interface SourceInfo {
  dataset: string;
  version: string;
  licence: string | null;
  attribution: string | null;
}

/** What a row is: a community merged within 500 m or 1,000 m, or the atlas's outline as it is. The
 * API lists a country's built units, the default first. */
export type Unit = "communities-500m" | "communities-1000m" | "outlines";

export interface UnitInfo {
  key: Unit;
  words: string;
  merge_m: number | null;
  rows: number | null;
}

export interface CountryTable {
  iso3: string;
  version: string;
  rows: number;
  sources: SourceInfo[];
  coverage: Record<string, number>;
  units: UnitInfo[];
}

export interface FindConfig {
  version: string;
  screens: ScreenInfo[];
  terms: { key: string; label: string; weight: number }[];
  presets: PresetInfo[];
  wealth: { note: string; tension: string; terms: string };
  unserved_parts: (ParamInfo | null)[];
  countries: CountryTable[];
}

export interface Province {
  name: string;
  count: number;
  districts: { name: string; count: number }[];
}

export interface FindRow {
  rank: number;
  dre_id: string;
  members: number;
  member_ids: string[];
  member_names: string[];
  name: string | null;
  admin1: string | null;
  admin2: string | null;
  admin3: string | null;
  lon: number | null;
  lat: number | null;
  score: number | null;
  terms: Record<string, number | null>;
  wealth_pct: number | null;
  rwi: number | null;
  values: Record<string, number | null>;
  sources: Record<string, string | null>;
  radiance_year: number | null;
  reasons: string[];
}

export interface FindAnswer {
  iso3: string;
  unit: Unit;
  unit_words: string;
  version: string;
  region: { admin1: string | null; admin2: string | null; name: string; count: number };
  passed: number;
  removed: Record<string, number>;
  near_line: number;
  settings: Settings;
  rows: FindRow[];
  notes: string[];
  sources: SourceInfo[];
}

export interface FindQuery {
  iso3: string;
  unit?: Unit | null;
  admin1: string | null;
  admin2: string | null;
  preset: string | null;
  settings: Settings;
  limit?: number;
  offset?: number;
}

export interface StudyEstimate {
  dre_id: string;
  status: "estimate" | "unavailable";
  minutes?: number;
  samples?: number;
  area_km2: number | null;
  basis?: string;
  note?: string;
}

/** The settings the config's defaults give: every screen as declared, the declared weights. */
export function defaultSettings(cfg: FindConfig): Settings {
  return {
    screens: Object.fromEntries(cfg.screens.map((s) => [s.key, { on: s.on, value: s.value, value2: s.value2 }])),
    weights: Object.fromEntries(cfg.terms.map((t) => [t.key, t.weight])),
  };
}

/** A candidate's score, saying how it is computed today: the ranking's weighted mean of its
 * percentiles within the region picked. */
export function scoreText(score: number | null): string {
  return score === null
    ? "score n/a"
    : `score ${Math.round(score)} of 100, the weighted mean of the percentiles within the region`;
}

/** The productive-use ranking weight's name, and its three parts by name. */
export const PRODUCTIVE_LABEL = "Productive use potential";
export const PRODUCTIVE_PARTS =
  "Productive use potential: cropland near year-round water, travel time to a town of 50,000, and economic mass within 25 km.";

/** The served credit of the flood layer (JRC), when the table reads it. */
export function floodCredit(sources: SourceInfo[] | null | undefined): string | null {
  return sources?.find((s) => s.dataset === "jrc-flood-rp100")?.attribution ?? null;
}

/** A deep copy, so an edit never reaches a preset's own settings. */
export function copySettings(s: Settings): Settings {
  return {
    screens: Object.fromEntries(Object.entries(s.screens).map(([k, v]) => [k, { ...v }])),
    weights: { ...s.weights },
  };
}

// The settlement atlas draws some cities as small outlines at their edge (Quelimane's nearest entry
// is a 45-building outline 1.7 km out reading 1.2 nW/cm2/sr against 44 at the centre)
export const EDGE_OUTLINES =
  "Some cities appear in the settlement atlas as small outlines at their edge, so a city can show low night light. The distance-to-grid filters keep them out of “Likely unserved”.";

// what merging does, under the switch
export const COMMUNITY_NOTE =
  "The settlement atlas often draws one village as several outlines. Merging joins every outline within the distance of a larger outline's edge into one community, named for its largest outline, and “Run a study here” opens all its outlines as one study.";

const SOURCE_WORDS: Record<string, string> = {
  // plain words first, the source's name kept for its hover
  osm: "mapped line (OpenStreetMap)",
  gridfinder: "predicted line (gridfinder)",
  "worldbank-2017": "World Bank grid map, 2017",
  "dre-atlas": "settlement atlas",
};

export function sourceWords(src: string | null | undefined): string {
  if (!src) return "no reading";
  return SOURCE_WORDS[src] ?? src;
}

export function km(v: number | null | undefined): string {
  return v === null || v === undefined ? "n/a" : `${v.toLocaleString("en-GB", { maximumFractionDigits: 1, minimumFractionDigits: 1 })} km`;
}

export function whole(v: number | null | undefined): string {
  return v === null || v === undefined ? "n/a" : Math.round(v).toLocaleString("en-GB");
}

export function share(v: number | null | undefined): string {
  if (v === null || v === undefined) return "n/a";
  if (v <= 0) return "none";
  if (v < 0.01) return "under 1%";
  return `${Math.round(v * 100)}%`;
}

/** A threshold as the filter shows it: a share as a percentage, else the number. */
export function shownValue(s: ScreenInfo, v: number | null): string {
  if (v === null) return "";
  return s.unit ? String(v) : String(Math.round(v * 100));
}

/** A typed threshold back to the API's value: a percentage as a share, blank as none. */
export function parsedValue(s: ScreenInfo, text: string): number | null {
  const t = text.trim();
  if (!t) return null;
  const n = Number(t);
  if (!Number.isFinite(n)) return null;
  return s.unit ? n : n / 100;
}

/** Where the map goes for a page of candidates: the box around them, or the point of a lone one, no
 * closer than a district's, a province's or the country's scale. The key changes with the region,
 * the unit and the open study's site, so the map goes back to the candidates after a study's site
 * has drawn it to itself. A new filter keeps the key, so the map stays where the reader left it. */
export function candidatesView(a: FindAnswer | null, siteKey: string): FlyTo | null {
  if (!a) return null;
  const pts = a.rows.filter((r) => r.lon !== null && r.lat !== null);
  if (!pts.length) return null;
  const lons = pts.map((r) => r.lon as number);
  const lats = pts.map((r) => r.lat as number);
  const zoom = a.region.admin2 ? 11 : a.region.admin1 ? 9 : 7;
  const key = `find:${a.iso3}:${a.unit}:${a.region.admin1 ?? ""}:${a.region.admin2 ?? ""}:${siteKey}`;
  const [w, e, s, n] = [Math.min(...lons), Math.max(...lons), Math.min(...lats), Math.max(...lats)];
  if (pts.length === 1) return { lon: w, lat: s, zoom, key };
  return { lon: (w + e) / 2, lat: (s + n) / 2, zoom, key, bounds: [w, s, e, n], maxZoom: zoom };
}

/** Whether a unit's rows are communities. */
export function isCommunity(unit: Unit | null | undefined): boolean {
  return unit === "communities-500m" || unit === "communities-1000m";
}

/** The switch's words for a unit. */
export function unitLabel(u: UnitInfo): string {
  // the distance and its unit kept on one line on a phone
  return u.merge_m === null ? "Don't merge" : `Merge within ${u.merge_m.toLocaleString("en-GB")}\u00a0m`;
}

/** "312 of 1,712 settlements in Lago pass." (or communities) */
export function passLine(a: FindAnswer): string {
  const things = isCommunity(a.unit) ? "communities" : "settlements";
  return `${a.passed.toLocaleString("en-GB")} of ${a.region.count.toLocaleString("en-GB")} ${things} in ${a.region.name} pass.`;
}

// the most settlements one study combines (`gisele.api.dre.MAX_PICKS`), Site's own figure
export const STUDY_PICKS = MAX_PICKS;

/** What "Run a study here" opens for a row: every member as one study through Site's
 * combine step when there are two to twenty, else the row's largest outline alone, saying why. */
export function studyPicks(r: FindRow): { members: { id: string; name: string }[]; note: string | null } {
  const named = r.member_ids.map((id, i) => ({ id, name: (r.member_names[i] ?? "").trim() || `Settlement ${id}` }));
  if (named.length <= 1) return { members: [], note: null };
  if (named.length > STUDY_PICKS) {
    return {
      members: [],
      note: `This community has ${named.length} outlines, more than the ${STUDY_PICKS} a study can combine, so Site opens on its largest outline.`,
    };
  }
  return { members: named, note: null };
}

/** The count each screen removed, in the screens' order, those that removed any. */
export function removedLines(a: FindAnswer, screens: ScreenInfo[]): string[] {
  return screens
    .filter((s) => (a.removed[s.key] ?? 0) > 0)
    .map((s) => `${s.label}: ${a.removed[s.key].toLocaleString("en-GB")} fail`);
}

export function estimateLine(e: StudyEstimate | null): string | null {
  if (!e) return null;
  if (e.status !== "estimate" || e.minutes === undefined) {
    return "No estimate yet: no finished study to estimate from.";
  }
  return `About ${e.minutes.toLocaleString("en-GB")} minutes of compute: ${e.basis ?? "an estimate"}.`;
}

// ------------------------------------------------------------ the hand-off to Site

/** A settlement picked on Find sites, for Site to open on: its outline proposed, its name
 * suggested, the map flown to it and the estimate shown. Site starts nothing by itself. */
export interface SitePick {
  dreId: string;
  name: string | null;
  lon: number;
  lat: number;
  estimate: StudyEstimate | null;
  // a community's members, the largest first, for Site's combine step
  members?: { id: string; name: string }[];
  // why Site opens on one outline of a community, where it does
  note?: string | null;
}

let pending: SitePick | null = null;

export function handOff(pick: SitePick): void {
  pending = pick;
}

/** The pick waiting for Site, left waiting: Site reads it while it first renders, which
 * React's development mode does twice, so the read must not consume it. */
export function peekPick(): SitePick | null {
  return pending;
}

/** Site has the pick: clear it, unless a newer one replaced it meanwhile. */
export function clearPick(p: SitePick): void {
  if (pending === p) pending = null;
}

/** Whether Site proposes the picked settlement's own outline: a pick of one settlement, once, and
 * never while several are being combined. A community opens in the combine step instead, and a
 * proposal there would put a one-outline "Use this outline" above it: pressed, it starts a study
 * of the largest outline alone. */
export function proposesPick(pick: SitePick | null, proposedAlready: boolean, combining: boolean): boolean {
  if (!pick || proposedAlready || combining) return false;
  return (pick.members?.length ?? 0) < 2;
}

/** The pick waiting for Site, once: a second read gives nothing. */
export function takePick(): SitePick | null {
  const p = pending;
  pending = null;
  return p;
}
