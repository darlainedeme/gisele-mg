// Productive use, What kind of place this is ("community type"): which community types the site
// fits, the evidence for each condition, how strongly it meets them, and where the run stored one,
// its place among the country's comparable settlements. All of it is the run's stored record
// (`community_type`, the population plan's record of productive use v2's archetypes); nothing is computed here.
// A run made before the population plan stores none, and the page says so.

import type { ReactNode } from "react";
import { fmt, fmtGrouped } from "../components/Num";

type Rec = Record<string, unknown>;

export interface Clause {
  feature: string;
  holds: boolean | null;
  value: unknown;
  op: string;
  threshold: unknown;
  source?: string;
  quality?: string;
}

export interface CommunityType {
  id: string;
  name: string;
  fits: boolean;
  fitsAt: { low: boolean; central: boolean; high: boolean } | null;
  clauses: Clause[];
  members: string[];
  strength: number | null;
  strengthBasis: string | null;
  national: { band: string; n: number; shareBelow: number; source: string } | null;
  note: string | null;
}

const rec = (x: unknown): Rec => (x && typeof x === "object" && !Array.isArray(x) ? (x as Rec) : {});
const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
const str = (x: unknown): string | null => (typeof x === "string" && x.trim() ? x : null);

/** The stored community types, the ones the site fits first, then by strength; null where the
 * run stores none (a run made before the population plan). */
export function communityTypes(record: unknown): CommunityType[] | null {
  const list = rec(record).community_type;
  if (!Array.isArray(list) || list.length === 0) return null;
  const out = list.map((x): CommunityType => {
    const a = rec(x);
    const at = rec(a.triggered_at);
    const nat = rec(a.national);
    return {
      id: String(a.archetype_id ?? ""),
      name: str(a.name) ?? String(a.archetype_id ?? ""),
      fits: a.triggered === true,
      fitsAt: Object.keys(at).length ? { low: at.low === true, central: at.central === true, high: at.high === true } : null,
      clauses: (Array.isArray(a.clauses) ? a.clauses : []).map((c) => {
        const r = rec(c);
        return {
          feature: String(r.feature ?? ""),
          holds: r.holds === true ? true : r.holds === false ? false : null,
          value: r.value,
          op: String(r.op ?? ""),
          threshold: r.threshold,
          source: str(r.source) ?? undefined,
          quality: str(r.quality) ?? undefined,
        };
      }),
      members: (Array.isArray(a.members) ? a.members : []).map((m) => String(m)),
      strength: num(a.strength),
      strengthBasis: str(a.strength_basis),
      national: str(nat.band) && num(nat.n) !== null
        ? { band: String(nat.band), n: num(nat.n) as number, shareBelow: num(nat.share_below) ?? 0, source: str(nat.source) ?? "" }
        : null,
      note: str(a.note),
    };
  });
  return out.sort((a, b) => Number(b.fits) - Number(a.fits) || (b.strength ?? -1) - (a.strength ?? -1));
}

// each condition in plain words, with its unit; the stored codes never reach the page
const FEATURE: Record<string, { words: string; unit: "km" | "h" | "t" | "share" | "count" | "pct" | "yes" | "score" | "pctile" | "per_km2" }> = {
  fishable_water_km: { words: "Distance to the sea, a lake or a large river", unit: "km" },
  tt_50k_h: { words: "Travel time to a town of 50,000", unit: "h" },
  tt_20k_h: { words: "Travel time to a town of 20,000", unit: "h" },
  tt_10k_h: { words: "Travel time to a town of 10,000", unit: "h" },
  staple_processed_t: { words: "Staple crops to process a year", unit: "t" },
  cropland_share_5km: { words: "Cropland within 5 km", unit: "share" },
  cropland_share_near_water: { words: "Cropland within 1 km of year-round water", unit: "share" },
  households: { words: "Households", unit: "count" },
  marketplace: { words: "A mapped marketplace", unit: "yes" },
  commercial_buildings: { words: "Commercial buildings", unit: "count" },
  road_class_score: { words: "Road access (primary, secondary or tertiary)", unit: "score" },
  cattle_per_km2_5km: { words: "Cattle within 5 km", unit: "per_km2" },
  groundwater_ok: { words: "Groundwater within 25 m", unit: "yes" },
  slope_pct: { words: "Slope", unit: "pct" },
  building_density_pctile: { words: "Building density among the country's settlements", unit: "pctile" },
  industrial_mine_km: { words: "Distance to an industrial mine", unit: "km" },
};

const featureOf = (f: string) => FEATURE[f] ?? { words: f.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()), unit: "score" as const };

/** A condition's figure in its unit; the engine's stand-ins for "none" in words. */
export function figure(feature: string, x: unknown): string {
  const u = featureOf(feature).unit;
  if (x === null || x === undefined) return "not known";
  if (typeof x === "boolean") return x ? "yes" : "no";
  const v = num(x);
  if (v === null) return String(x);
  if (feature === "fishable_water_km" && v >= 99) return "none found";
  if (feature === "industrial_mine_km" && v >= 999) return "none confirmed";
  switch (u) {
    case "km":
      return `${fmt(v, v < 10 ? 1 : 0)} km`;
    case "h":
      return v < 1 ? `${fmt(v * 60, 0)} min` : `${fmt(v, 1)} h`;
    case "t":
      return `${fmt(v, 0)} t`;
    case "share":
    case "pctile":
      return `${fmt(v * 100, 0)}%`;
    case "pct":
      return `${fmt(v, 1)}%`;
    case "per_km2":
      return `${fmt(v, 1)} per km²`;
    case "count":
      return fmt(v, 0);
    default:
      return fmt(v, 2);
  }
}

/** A condition in words: the site's figure against the rule, and whether it holds. */
export function clauseWords(c: Clause): string {
  const f = featureOf(c.feature);
  const rule = c.op === "max" ? `at most ${figure(c.feature, c.threshold)}` : c.op === "min" ? `at least ${figure(c.feature, c.threshold)}` : "needed";
  const verdict = c.holds === true ? "met" : c.holds === false ? "not met" : "not known";
  return `${f.words}: ${figure(c.feature, c.value)}, ${rule} (${verdict})`;
}

/** A condition the site meets, as a reason in a sentence: "cropland within 5 km is 40%", "1,195
 * households", "a mapped marketplace". */
export function reasonWords(c: Clause): string | null {
  const f = featureOf(c.feature);
  const words = f.words.charAt(0).toLowerCase() + f.words.slice(1);
  if (f.unit === "yes") return c.value === true ? words : null;
  if (c.value === null || c.value === undefined) return null;
  if (f.unit === "count") return typeof c.value === "number" ? `${fmtGrouped(c.value)} ${words}` : null;
  return `${words} is ${figure(c.feature, c.value)}`;
}

/** The type the site most closely matches (the first that fits, the strongest first) and the
 * conditions it meets, two at most, for the tab's finding sentence; null where none is met. */
export function closestType(types: CommunityType[] | null): { name: string; reasons: string } | null {
  const t = types?.[0];
  if (!t) return null;
  const reasons = t.clauses.filter((c) => c.holds === true).map(reasonWords).filter((x): x is string => Boolean(x)).slice(0, 2);
  if (!reasons.length) return null;
  return { name: `the ${t.name.charAt(0).toLowerCase()}${t.name.slice(1)} type`, reasons: reasons.join(" and ") };
}

/** Where the site fits beyond the central case, in words. */
export function fitWords(t: CommunityType): string {
  if (!t.fitsAt) return t.fits ? "Fits" : "Does not fit";
  const others = (["low", "high"] as const).filter((k) => t.fitsAt?.[k]);
  if (t.fitsAt.central) return others.length === 2 ? "Fits in every case" : `Fits${others.length ? ` (and in the ${others[0]} case)` : ""}`;
  return others.length ? `Fits only in the ${others.join(" and ")} case` : "Does not fit";
}

/** The national band, where the run stored one: where the site's strength sits among the
 * country's comparable settlements. */
export function nationalWords(t: CommunityType): string | null {
  if (!t.national) return null;
  return `${t.national.band}, above ${fmt(t.national.shareBelow * 100, 0)}% of ${fmt(t.national.n, 0)}`;
}

/** The tab's finding: how many types the site fits at the central case, and which. */
export function typesStory(types: CommunityType[]): string {
  const fit = types.filter((t) => t.fits);
  if (!fit.length) return `The site fits none of the ${types.length} community types at the central case. Each type is a set of conditions that points to activities that may find customers here.`;
  const names = fit.map((t) => t.name);
  const list = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0];
  return `The site fits ${fit.length} of ${types.length} community types at the central case: ${list}. Fitting a type means the activities it points to may find customers here, not that a business will succeed.`;
}

const verdictMark = (c: Clause): ReactNode => (c.holds === true ? "✓" : c.holds === false ? "✗" : "?");

/** A type's conditions in one line: how many hold, each in words on hover. */
export function metWords(t: CommunityType): string {
  const met = t.clauses.filter((c) => c.holds === true).length;
  const unknown = t.clauses.filter((c) => c.holds === null).length;
  return `${met} of ${t.clauses.length} conditions met${unknown ? `, ${unknown} not known` : ""}`;
}

/** The types as a table, one screen at 1440: whether the site fits, the evidence for each
 * condition of the types it fits (the others' on hover), the strength and the national band
 * where stored. */
export function CommunityTypes({ types }: { types: CommunityType[] }) {
  return (
    <div className="tw">
      <table className="t community-types" data-testid="community-types">
        <thead>
          <tr>
            <th>Community type</th>
            <th>At the central case</th>
            <th>Conditions</th>
            <th className="n">Strength</th>
            <th title="Where the run ranks a type: its strength among the country's comparable settlements">Nationally</th>
          </tr>
        </thead>
        <tbody>
          {types.map((t) => (
            <tr key={t.id} data-fits={t.fits ? "yes" : "no"}>
              <td title={[t.note ? `Activities it points to: ${t.note}` : null, t.members.length ? `(${t.members.map((m) => m.replace(/_/g, " ")).join(", ")})` : null].filter(Boolean).join(" ")}>
                <b>{t.name}</b>
              </td>
              <td>{fitWords(t)}</td>
              {t.fits ? (
                <td>
                  {t.clauses.map((c, k) => (
                    <div key={k} title={[c.source, c.quality ? `(${c.quality.toLowerCase()})` : null].filter(Boolean).join(" ")}>
                      <span aria-hidden="true">{verdictMark(c)} </span>
                      {clauseWords(c)}
                    </div>
                  ))}
                </td>
              ) : (
                <td title={t.clauses.map((c) => clauseWords(c)).join("; ")}>{metWords(t)}</td>
              )}
              <td className="n" title={t.strengthBasis ?? undefined}>
                {t.strength !== null ? `${fmt(t.strength * 100, 0)}%` : "–"}
              </td>
              <td title={t.national ? `Among ${fmt(t.national.n, 0)} comparable settlements in the country: ${t.national.source}` : "The run stores no national rank for this type"}>
                {nationalWords(t) ?? "–"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
