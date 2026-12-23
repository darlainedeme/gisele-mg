// The route places the site as the DRE Atlas settlement it holds, among the Atlas's settlements, by
// the Atlas's own columns. This module is the pure part: which figures a sub-page places, and the
// words, so it tests without a browser. An API without the route gives nothing.

import { fmt } from "./components/Num";

export interface RankBin {
  from: number;
  to: number;
  count: number;
}

export interface RankLevel {
  level: "admin3" | "admin2" | "admin1" | "country" | string;
  name: string | null;
  set: string;
  n: number;
  percentile: number | null;
  tied: number | null;
  rank: number | null;
  shows: "percentile" | "rank" | null;
  words: string | null;
  bins: RankBin[];
  site_bin: number | null;
}

export interface RankIndicator {
  label: string;
  unit: string | null;
  value: number | null;
  higher: string;
  levels: RankLevel[];
  source?: string;
  figure_of?: string;
}

/** The second part: figures the atlas does not give per settlement, placed among the country's
 * populated cells, with or without a settlement. */
export interface CellRanks {
  status: "computed" | "unavailable" | string;
  note?: string;
  reference_version?: string;
  cells?: number;
  units?: { admin1?: string | null; admin2?: string | null; admin3?: string | null };
  indicators?: Record<string, RankIndicator>;
}

export interface RanksResponse {
  status: "computed" | "unavailable" | "no_settlement" | string;
  note?: string;
  reference_version?: string;
  settlement?: { dre_id?: string; name?: string | null };
  indicators?: Record<string, RankIndicator>;
  cells?: CellRanks;
}

/** The figures each sub-page places, by the route's indicator keys. A sub-page not here places
 * none. */
export const RANK_TABS: Record<string, string[]> = {
  "context/people": ["population"],
  "context/growth": ["buildings"],
  "community/buildings-by-type": ["buildings"],
  "context/night-lights": ["lit_share"],
  "context/served-today": ["lit_share"],
  "context/the-grid": ["grid_km", "planned_grid_km"],
  "context/wealth": ["rwi"],
  "context/around-the-site": ["town_km"],
  "demand/baseline": ["demand_kwh_day"],
  "demand/who-connects": ["connections"],
  "resource/sun": ["pv"],
};

/** The cell figures each sub-page places, by the route's keys under `cells`: the figures the ranks
 * names that the atlas gives no settlement value for, on the sub-page that shows them. */
export const CELL_TABS: Record<string, string[]> = {
  "context/people": ["population_density"],
  "community/buildings-by-type": ["building_density"],
  "context/growth": ["growth"],
  "context/night-lights": ["light_at_night", "radiance"],
  "context/served-today": ["light_at_night"],
  "resource/wind": ["wind"],
};

const pick = (keys: string[] | undefined, from: Record<string, RankIndicator> | undefined): [string, RankIndicator][] =>
  keys && from ? keys.flatMap((k) => (from[k] ? [[k, from[k]] as [string, RankIndicator]] : [])) : [];

/** Whether a sub-page places any figure, a settlement's or a cell's, so only those ask. */
export function placesFigures(scope: string): boolean {
  return scope in RANK_TABS || scope in CELL_TABS;
}

/** The indicators a sub-page places, in its order, those the route holds. */
export function ranksFor(ranks: RanksResponse | null | undefined, scope: string): [string, RankIndicator][] {
  if (ranks?.status !== "computed") return [];
  return pick(RANK_TABS[scope], ranks.indicators);
}

/** The cell figures a sub-page places, whether or not the site holds a settlement. */
export function cellsFor(ranks: RanksResponse | null | undefined, scope: string): [string, RankIndicator][] {
  if (ranks?.cells?.status !== "computed") return [];
  return pick(CELL_TABS[scope], ranks.cells.indicators);
}

/** A share given as a fraction (every bar ends at 1 or below) reads as a percentage. */
export function isFraction(ind: RankIndicator): boolean {
  if (ind.unit !== "%") return false;
  const ends = ind.levels.flatMap((l) => l.bins.map((b) => b.to));
  return ends.length > 0 && Math.max(...ends) <= 1;
}

/** The route's words for one level, with the share of the set at the site's very value where
 * that is most of it (a percentile among settlements mostly at 0 says little without it). The
 * route gives that share in percent, 0 to 100 (`gisele.core.compare.tied`). Kept for the
 * report's and the tests' full sentence; the block writes `rowWords`. */
export function levelWords(l: RankLevel): string {
  const base = plainSource(l.words ?? "no value to place");
  if (l.tied !== null && l.tied >= 50 && l.shows === "percentile") return `${base}, ${Math.round(l.tied)}% of them at the same value`;
  return base;
}

const NOUN: Record<string, string> = { admin3: "locality", admin2: "district", admin1: "province" };

function ordinal(n: number): string {
  const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th";
  return `${n}${s}`;
}

/** One level in one short row: where, by its name and kind, so a locality and a district of one
 * name read apart, then the standing, and the share at the same value where it is half the set or
 * more. The set itself is named once, above. */
export function rowWords(l: RankLevel): string {
  const where = l.level === "country" ? "The country" : l.name ? `${l.name} ${NOUN[l.level] ?? ""}`.trim() : `The ${NOUN[l.level] ?? l.level}`;
  let standing: string;
  if (l.shows === "percentile" && typeof l.percentile === "number") {
    const p = Math.round(l.percentile);
    standing = p >= 100 ? "at the top" : `above ${p}%`;
  } else if (l.shows === "rank" && typeof l.rank === "number") standing = `${ordinal(l.rank)} of ${l.n}`;
  else standing = "no value to place";
  const tie = l.tied !== null && l.tied >= 50 && l.shows === "percentile" ? `, ${Math.round(l.tied)}% at the same value` : "";
  return `${where}: ${standing}${tie}`;
}

// How each figure reads ("above 97%" or "at the top" means nothing to a new reader). `more` and
// `less` read "<more> than 97% of ..."; `most` and `least` name the place at either end, before the
// noun ("the largest atlas settlement") or, with `after`, after it ("the atlas settlement farthest
// from the grid"). Keyed by the route's keys, the settlement figures' and the cell figures'; a key
// not here reads "Higher" and "Lower".
type Words = { more: string; less: string; most: string; least: string; after?: true };
const WORDS: Record<string, Words> = {
  population: { more: "More populous", less: "Less populous", most: "most populous", least: "least populous" },
  buildings: { more: "Larger", less: "Smaller", most: "largest", least: "smallest" },
  lit_share: { more: "Better lit", less: "Less lit", most: "best lit", least: "least lit" },
  grid_km: { more: "Farther from the grid", less: "Closer to the grid", most: "farthest from the grid", least: "closest to the grid", after: true },
  planned_grid_km: { more: "Farther from a planned line", less: "Closer to a planned line", most: "farthest from a planned line", least: "closest to a planned line", after: true },
  rwi: { more: "Wealthier", less: "Poorer", most: "wealthiest", least: "poorest" },
  demand_kwh_day: { more: "Higher demand", less: "Lower demand", most: "with the highest demand", least: "with the lowest demand", after: true },
  connections: { more: "More potential connections", less: "Fewer potential connections", most: "with the most potential connections", least: "with the fewest potential connections", after: true },
  pv: { more: "Sunnier", less: "Less sunny", most: "sunniest", least: "least sunny" },
  town_km: { more: "Farther from a town", less: "Closer to a town", most: "farthest from a town", least: "closest to a town", after: true },
  population_density: { more: "More densely populated", less: "Less densely populated", most: "most densely populated", least: "least densely populated" },
  building_density: { more: "Denser", less: "Less dense", most: "densest", least: "least dense" },
  light_at_night: { more: "More likely lit at night", less: "Less likely lit at night", most: "most likely lit at night", least: "least likely lit at night", after: true },
  wind: { more: "Windier", less: "Less windy", most: "windiest", least: "least windy" },
  growth: { more: "Grew more", less: "Grew less", most: "that grew most", least: "that grew least", after: true },
  radiance: { more: "Brighter at night", less: "Darker at night", most: "brightest at night", least: "darkest at night", after: true },
};
const ANY: Words = { more: "Higher", less: "Lower", most: "with the highest value", least: "with the lowest value", after: true };

/** Where a level's set lies, as the route builds it: the locality, district or province by its
 * name and kind (a locality and a district of one name read apart), the country by its name. */
export function areaWords(l: Pick<RankLevel, "level" | "name">, country?: string | null): string {
  if (l.level === "country") return country || "the country";
  const kind = NOUN[l.level] ?? l.level;
  return l.name ? `${l.name} ${kind}` : `this ${kind}`;
}

/** What a level compares, as the route builds it: the set ("atlas settlements", "populated cells
 * of about 0.74 km²"), one of its members, and whether the place is one of them (a settlement is;
 * a site's cells taken together are not one cell). */
export function setOf(l: Pick<RankLevel, "set">): { set: string; one: string; member: boolean } {
  const set = plainSource(l.set.replace(/\s+in\s+.*$/, ""));
  if (/^populated cells/.test(set)) return { set, one: "populated cell", member: false };
  if (/settlements$/.test(set)) return { set, one: set.replace(/settlements$/, "settlement"), member: true };
  return { set, one: set.replace(/s$/, ""), member: true };
}

/** Where the place sits among a level's members, as counts: how many lie below it, share its
 * value and lie above it, from the route's mid-rank percentile and tie share (each rounded to 0.1,
 * `gisele.core.compare`), or from its rank on a small set. `slack` is how many members the
 * rounding can hide, so an end is claimed only where the counts prove it. */
export function placeOf(l: RankLevel): { pct: number; below: number; equal: number; above: number; slack: number } | null {
  const n = l.n;
  if (!n) return null;
  const equal = ((l.tied ?? 0) / 100) * n;
  if (l.shows === "rank" && typeof l.rank === "number") {
    const above = l.rank - 1;
    const below = Math.max(0, n - above - Math.max(equal, 1));
    return { pct: (100 * (below + Math.max(equal, 1) / 2)) / n, below, equal: Math.max(equal, 1), above, slack: 0.5 };
  }
  if (l.shows !== "percentile" || typeof l.percentile !== "number") return null;
  const below = Math.max(0, (l.percentile / 100) * n - equal / 2);
  return { pct: l.percentile, below, equal, above: Math.max(0, n - below - equal), slack: 0.0008 * n };
}

// the place's share of the set below it and the rest, as shown: whole numbers, or one decimal
// within 1 of either end where whole numbers would read 100% or 0%; the two always add to 100
function shares(pct: number): [string, string] {
  const fine = pct >= 99 || pct <= 1;
  const step = fine ? 10 : 1;
  const p = Math.min(100 - 1 / step, Math.max(1 / step, Math.round(pct * step) / step));
  const rest = Math.round((100 - p) * step) / step;
  return [p.toString(), rest.toString()];
}

/** A small set, placed by rank, reads in members ("Larger than 10 of the 12 ..."). Where half the
 * set or more shares the place's value, it says that instead. */
export function positionWords(key: string, l: RankLevel, country?: string | null): string {
  const where = areaWords(l, country);
  const at = placeOf(l);
  if (!at) return `${where}: ${plainSource(l.words ?? "no value to place")}`;
  const { set, one, member } = setOf(l);
  const w = WORDS[key] ?? ANY;
  if (l.tied !== null && l.tied >= 50) {
    return `The same value as ${l.tied >= 100 ? "all" : `${shares(l.tied)[0]}% of`} ${set} in ${where}.`;
  }
  const alone = at.equal - at.slack < (member ? 2 : 1);
  const end = (top: boolean) => {
    const word = top ? w.most : w.least;
    const named = w.after ? `${one} ${word}` : `${word} ${one}`;
    // more members than the place share the top or bottom value: tied for it, with their share
    if (!alone) return `Tied for ${named} in ${where}, with ${shares((100 * at.equal) / l.n)[0]}% of them.`;
    if (!member) return `${top ? w.more : w.less} than every ${one} in ${where}.`;
    return `The ${named} in ${where}.`;
  };
  if (at.above + at.slack < 1 && l.n > 1) return end(true);
  if (at.below + at.slack < 1 && l.n > 1) return end(false);
  if (l.shows === "rank") {
    const n = l.n;
    return at.pct >= 50
      ? `${w.more} than ${Math.round(at.below)} of the ${n} ${set} in ${where}.`
      : `${w.less} than ${Math.round(at.above)} of the ${n} ${set} in ${where}.`;
  }
  const [p, rest] = shares(at.pct);
  return at.pct >= 50
    ? `${w.more} than ${p}% of ${set} in ${where} (top ${rest}%).`
    : `${w.less} than ${rest}% of ${set} in ${where} (bottom ${p}%).`;
}

/** The one line under a figure: what is compared to what, in plain words. */
export function captionWords(ind: Pick<RankIndicator, "levels" | "figure_of">): string {
  const l = ind.levels[0];
  if (!l) return "";
  const { set, member } = setOf(l);
  const of = ind.figure_of ?? "";
  if (!member) {
    const cells = of.match(/(\d+) populated cells?/)?.[1];
    const who = cells ? `The site's ${cells} populated ${cells === "1" ? "cell" : "cells"} taken together` : "The site's populated cells taken together";
    return `${who}, compared with all ${set} in each area below.`;
  }
  return of ? `${plainSource(of)}, compared with the other ${set} in each area below.` : `Compared with the ${set} in each area below.`;
}

/** The set an indicator is placed in, named once: "atlas settlements", "populated cells of
 * about 0.74 km²", from its first level's set without the place. */
export function setWords(ind: Pick<RankIndicator, "levels">): string {
  const set = ind.levels[0]?.set ?? "";
  return plainSource(set.replace(/\s+in\s+.*$/, ""));
}

// the cell figures' units as a reader reads them
const UNIT_WORDS: Record<string, string> = {
  "people/km2": "people per km²",
  "buildings/km2": "buildings per km²",
  "nW/cm2/sr": "nW/cm²/sr",
};

/** A figure with its unit: a share as a percentage, a likelihood on its scale, a unit in words. */
export function valueWords(ind: Pick<RankIndicator, "value" | "unit" | "levels">): string {
  const v = ind.value;
  if (v === null || v === undefined) return "no value";
  if (isFraction(ind as RankIndicator)) return `${fmt(v * 100, 0)}%`;
  if (ind.unit === "%") return `${fmt(v)}%`;
  if (ind.unit === "0 to 1") return `${fmt(v, 2)} on a scale of 0 to 1`;
  const unit = ind.unit ? (UNIT_WORDS[ind.unit] ?? ind.unit) : "";
  return unit ? `${fmt(v)} ${unit}` : fmt(v);
}

/** The route's words as the app writes them: the atlas as the settlement atlas (as `plainAtlas` on
 * Built on the DRE Atlas), its settlements as atlas settlements, and no internal reference; the
 * words come from the server, and are asked for there too. */
export function plainSource(text: string | null | undefined): string {
  return String(text ?? "")
    // the cell figures' sources, each dataset by its reader name (the lexicon)
    .replace(/, from the national precompute\b/g, ", for every populated cell in the country")
    .replace(/\bWorldPop people per cell\b/g, "Population grid (WorldPop), people per cell")
    .replace(/\bOverture buildings per cell\b/g, "Building footprints (open maps) per cell")
    .replace(/\bHREA's probability that a home is lit\b/g, "Estimated share of homes with light")
    .replace(/\bHREA over\b/g, "Estimated share of homes with light over")
    .replace(/\bGlobal Wind Atlas mean speed\b/g, "Wind resource (Global Wind Atlas), mean speed")
    .replace(/\bGHSL built-up surface, 2010 and 2020 epochs\b/g, "Built-up area (EU global map), 2010 and 2020")
    .replace(/\bNASA Black Marble \(VNP46A4\) annual night-light radiance\b/g, "Night-time lights (NASA), annual radiance")
    .replace(/(\d) km2\b/g, "$1 km²")
    // a mid-rank percentile of 99.5 or more rounds to 100, and nothing sits above all of a set
    .replace(/\babove 100% of\b/g, "at the top of")
    .replace(/\s*\(row [\d.]+'s [^)]*\)/g, "")
    .replace(/as the settlements table measures it/g, "as the night-light reading measures it")
    .replace(/\bDRE Atlas settlements, /g, "the settlement atlas, ")
    .replace(/\bDRE Atlas settlements\b/g, "atlas settlements")
    .replace(/\b([Tt])he DRE Atlas\b/g, "$1he settlement atlas")
    .replace(/\bDRE Atlas\b/g, "settlement atlas")
    .trim();
}
