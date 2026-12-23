// The map draws the same year's placements, coloured by the activity's sector where the answer
// names it (else by where it comes from), with a legend matching the table, so the table, the map
// and the cards show the same activities and the same counts. Household businesses are counted, not
// placed on a building, so they are in the table and not on the map. Nothing is computed here but
// picking the year's placements and counting them.

import { useEffect, useState } from "react";
import { api } from "../api";
import { fmt, fmtGrouped } from "../components/Num";
import { readerTracked, tracked } from "../readerMode";
import type { FC } from "../types";
import { OI, hex, type RGB } from "./legends";

type Rec = Record<string, unknown>;
export type Origin = "found" | "screen" | "plan" | "households";

export interface ActivityRow {
  activity: string;
  name: string | null;
  origin: Origin;
  origin_words: string;
  count: number | null;
  kwh_year: number;
  source: string;
  rules: string[];
  found_from: { status: string; words: string; count: number }[] | null;
  card: { in_run: number | null; year: number | null; note?: string };
  // the catalogue's sector, where the answer names it
  sector?: string | null;
}

export interface ActivitiesAnswer {
  stored: true;
  year: number;
  years: number[];
  cards_year: number;
  item12: boolean;
  rows: ActivityRow[];
  by_origin: Partial<Record<Origin, { count: number; kwh_year: number }>>;
  total: { count: number; kwh_year: number };
  origins: Record<Origin, string>;
  note: string;
}

/** The run's table while `on`, for `year` (the cards' year when none is chosen); null while the
 * run's first answer is read, where the run keeps no cases file, or where the server has no such
 * route. While another year is read, the year before stays, so the page does not blank; its `year`
 * says which year it is. */
export function useProductiveActivities(runId: string | null, on: boolean, year: number | null = null): ActivitiesAnswer | null {
  const [got, setGot] = useState<{ runId: string; year: number | null; data: ActivitiesAnswer | null } | null>(null);
  const [kept, setKept] = useState<{ runId: string; data: ActivitiesAnswer } | null>(null);
  useEffect(() => {
    if (!on || !runId || (got?.runId === runId && got.year === year)) return;
    let live = true;
    api
      .productiveActivities(runId, year ?? undefined)
      .then((d) => {
        if (!live) return;
        const data = d && (d as Rec).stored === true && Array.isArray((d as Rec).rows) ? (d as ActivitiesAnswer) : null;
        setGot({ runId, year, data });
        if (data) setKept({ runId, data });
      })
      .catch(() => live && setGot({ runId, year, data: null }));
    return () => {
      live = false;
    };
  }, [on, runId, year, got?.runId, got?.year]);
  if (got?.runId === runId && got.year === year) return got.data ?? (kept?.runId === runId ? kept.data : null);
  return kept?.runId === runId ? kept.data : null;
}

// the route's own words, with an engine's name in a reader's words ("block 4's share" reads
// "the Productive use step's share")
const plain = (t: string): string => readerTracked(tracked(t), true).text;

/** An activity's name as the table says it. */
export const rowName = (r: ActivityRow): string => r.name ?? r.activity.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());

// where each comes from, in the order the answer sorts them, each in its colour on the map
export const ORIGIN_COLOUR: Record<Exclude<Origin, "households">, RGB> = { found: OI.blue, screen: OI.green, plan: OI.orange };

export const SECTOR_COLOUR: Record<string, RGB> = {
  hospitality: OI.orange,
  "trade and services": OI.blue,
  digital: OI.green,
  "livestock and dairy": OI.vermillion,
  "agro-processing": OI.purple,
  // ochre, not sky: beside trade's blue the two read as one
  manufacturing: [166, 118, 29],
  water: OI.sand,
  "fishing and cold chain": OI.ink,
  irrigation: [117, 112, 179],
  "public and community": [102, 166, 30],
  mining: [110, 70, 40],
};
const SECTOR_ORDER = Object.keys(SECTOR_COLOUR);
const sectorRank = (s: string) => (SECTOR_ORDER.includes(s) ? SECTOR_ORDER.indexOf(s) : SECTOR_ORDER.length);

/** Found on the map, or placed by the tool (the resource screen or the household density). */
export const isFound = (origin: unknown): boolean => origin === "found";

/** Whether the answer names each activity's sector; the map colours by it where it does. */
export const bySector = (a: ActivitiesAnswer | null): boolean => Boolean(a?.rows.some((r) => r.sector));

/** The key a placement is coloured by: its sector where the answer names them, else its origin. */
export function colourKeys(a: ActivitiesAnswer): { key: string; words: string; colour: RGB }[] {
  if (bySector(a)) {
    const sectors = [...new Set(a.rows.filter((r) => r.origin !== "households").map((r) => r.sector ?? "other"))]
      .sort((x, y) => sectorRank(x) - sectorRank(y));
    return sectors.map((s) => ({ key: s, words: s.charAt(0).toUpperCase() + s.slice(1), colour: SECTOR_COLOUR[s] ?? OI.grey }));
  }
  return (["found", "screen", "plan"] as const)
    .filter((o) => a.rows.some((r) => r.origin === o))
    .map((o) => ({ key: o, words: (a.origins[o] ?? o).replace(/^./, (c) => c.toUpperCase()), colour: ORIGIN_COLOUR[o] }));
}

/** The year's placements as map points: the population plan's placements active that year (`/productive`'s
 * `by_year[year].active_ids`), the resource screen's machines (`machines.ids`, in block 4's loads)
 * and the businesses found on the map; without the population plan, block 4's loads as they are. Each names
 * its activity, where it comes from and the key it is coloured by. */
export function yearPlacements(a: ActivitiesAnswer, record: Rec | null, loads: FC | undefined): FC {
  const sectorOf = new Map(a.rows.map((r) => [`${r.origin}|${r.activity}`, r.sector ?? null]));
  const nameOf = new Map(a.rows.map((r) => [r.activity, rowName(r)]));
  const keyOf = (origin: Origin, activity: string) => (bySector(a) ? sectorOf.get(`${origin}|${activity}`) ?? "other" : origin);
  const features: GeoJSON.Feature[] = [];
  const add = (lon: unknown, lat: unknown, activity: string, origin: Origin) => {
    if (typeof lon !== "number" || typeof lat !== "number") return;
    features.push({
      type: "Feature",
      properties: { activity, name: nameOf.get(activity) ?? activity, origin, key: keyOf(origin, activity) },
      geometry: { type: "Point", coordinates: [lon, lat] },
    });
  };
  const loadRows = (loads?.features ?? []).map((f) => ({ p: (f.properties ?? {}) as Rec, g: f.geometry as GeoJSON.Point | null }));
  const v2ActivityOf = new Map(a.rows.filter((r) => r.origin === "found").map((r) => [r.activity, r.activity]));
  // found on the map: block 4's loads that are not candidates, by their activity in the table
  for (const { p, g } of loadRows) {
    if (String(p.status ?? "").startsWith("candidate") || !g || g.type !== "Point") continue;
    const act = foundActivity(String(p.type_id ?? ""), v2ActivityOf, a);
    add(g.coordinates[0], g.coordinates[1], act, "found");
  }
  const byYear = ((record?.by_year as Rec | undefined) ?? {})[String(a.year)] as Rec | undefined;
  if (a.item12 && record && byYear) {
    const active = new Set(((byYear.active_ids as unknown[]) ?? []).map(String));
    for (const pl of ((record.placements as Rec[] | undefined) ?? [])) {
      if (!active.has(String(pl.id))) continue;
      add(pl.lon, pl.lat, String(pl.activity_id ?? ""), "plan");
    }
    const machines = new Set((((record.machines as Rec | undefined)?.ids as unknown[]) ?? []).map(String));
    for (const { p, g } of loadRows) {
      if (!machines.has(String(p.id)) || !g || g.type !== "Point") continue;
      add(g.coordinates[0], g.coordinates[1], String(p.type_id ?? ""), "screen");
    }
  } else if (!a.item12) {
    // no plan: every candidate is the resource screen's
    for (const { p, g } of loadRows) {
      if (!String(p.status ?? "").startsWith("candidate") || !g || g.type !== "Point") continue;
      add(g.coordinates[0], g.coordinates[1], String(p.type_id ?? ""), "screen");
    }
  }
  return { type: "FeatureCollection", features } as FC;
}

// block 4's sixteen older types to the catalogue's activities, as the engine maps them
// (core/block4/v2/engine.py, V0_TO_V2)
export const V0_TO_V2: Record<string, string> = {
  retail_shop: "shop",
  bar_restaurant: "bar_restaurant",
  phone_charging: "phone_charging",
  tailoring: "tailoring",
  hair_salon: "hair_salon",
  carpentry: "carpentry",
  welding: "welding",
  milling: "hammer_mill",
  oil_pressing: "oil_expeller",
  drying_threshing: "thresher_sheller",
  cold_storage: "cold_room",
  milk_chilling: "milk_chiller",
  irrigation_pumping: "irrigation_pump",
  water_pumping: "water_kiosk",
  guest_house: "guest_house",
  small_manufacturing: "bakery",
};

// a found load's activity: block 4 stores the older ids for some (`retail_shop`), the table the
// catalogue's (`shop`): the engine's own mapping first, then the one found row of the table where
// there is only one (at one site 21 found shops were drawn in no type's colour)
function foundActivity(typeId: string, known: Map<string, string>, a: ActivitiesAnswer): string {
  if (known.has(typeId)) return typeId;
  const mapped = V0_TO_V2[typeId];
  if (mapped && known.has(mapped)) return mapped;
  const found = a.rows.filter((r) => r.origin === "found");
  return found.length === 1 ? found[0].activity : mapped ?? typeId;
}

/** How many of the year's placements the map draws, by the key they are coloured by. */
export function mapCounts(fc: FC): Map<string, number> {
  const out = new Map<string, number>();
  for (const f of fc.features) {
    const k = String((f.properties as Rec).key);
    out.set(k, (out.get(k) ?? 0) + 1);
  }
  return out;
}

/** The same, found apart from placed: `${key}|found` and `${key}|placed`. */
export function mapCountsByOrigin(fc: FC): Map<string, number> {
  const out = new Map<string, number>();
  for (const f of fc.features) {
    const p = f.properties as Rec;
    const k = `${String(p.key)}|${isFound(p.origin) ? "found" : "placed"}`;
    out.set(k, (out.get(k) ?? 0) + 1);
  }
  return out;
}

/** The Business cases card's count beside the table's, in words. */
export function cardWords(r: ActivityRow): string {
  if (r.card.in_run === null) return r.origin === "households" ? "counted, not costed one by one" : "no card";
  return r.card.in_run === r.count ? `the same, ${fmt(r.card.in_run, 0)}` : `the card says ${fmt(r.card.in_run, 0)}`;
}

/** The table: one row per activity and origin for the cards' year, the sector where the answer
 * names it, the source on the activity's hover, and the total. */
export function ActivitiesTable({ a }: { a: ActivitiesAnswer }) {
  const sector = bySector(a);
  const keys = new Map(colourKeys(a).map((k) => [k.key, k]));
  const swatch = (r: ActivityRow) => {
    if (r.origin === "households") return null;
    const k = keys.get(sector ? r.sector ?? "other" : r.origin);
    return k ? <span className="swatch" style={{ background: hex(k.colour) }} aria-hidden="true" /> : null;
  };
  return (
    <div className="tw" data-testid="productive-activities">
      <table className="t productive-activities">
        <thead>
          <tr>
            <th>Activity</th>
            {sector && <th>Type</th>}
            <th>Where it comes from</th>
            <th className="n">How many</th>
            <th className="n">kWh in year {a.year}</th>
            <th title="The count each Business cases card shows for the same year">Business cases card</th>
          </tr>
        </thead>
        <tbody>
          {a.rows.map((r) => (
            <tr key={`${r.origin}|${r.activity}`} data-origin={r.origin} data-activity={r.activity}>
              <td title={plain(`Source: ${r.source}.${r.found_from?.length ? ` Found as: ${r.found_from.map((f) => `${f.words} (${f.count})`).join("; ")}.` : ""}`)}>
                {swatch(r)} {rowName(r)}
              </td>
              {sector && <td>{r.sector ?? "–"}</td>}
              <td>{r.origin_words}</td>
              <td className="n">{r.count === null ? "–" : fmtGrouped(r.count)}</td>
              <td className="n">{fmtGrouped(r.kwh_year)}</td>
              <td>{cardWords(r)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row" colSpan={sector ? 3 : 2}>
              All of them, year {a.year}
            </th>
            <td className="n">{fmtGrouped(a.total.count)}</td>
            <td className="n">{fmtGrouped(a.total.kwh_year)}</td>
            <td />
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

/** The table's finding in one sentence: how many start, from where, and what the map draws. */
export function activitiesStory(a: ActivitiesAnswer, onMap: number): string {
  const parts = (["found", "screen", "plan", "households"] as const)
    .filter((o) => a.by_origin[o])
    .map((o) => `${fmt(a.by_origin[o]!.count, 0)} ${a.origins[o]}`);
  const list = parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0] ?? "none";
  const households = a.by_origin.households?.count ?? 0;
  return `In year ${a.year}, the run counts ${fmt(a.total.count, 0)} productive users: ${list}, using ${fmt(a.total.kwh_year, 0)} kWh. The map draws the ${fmt(onMap, 0)} placed or found${households ? `; household businesses are counted, not placed on a building` : ""}.`;
}
