// Saved studies as Home's cards: the ones a search finds, the most recently run first, six to a
// page. Pure, so the page and its test share it.

import type { Study } from "../types";

export const CARDS_PER_PAGE = 6;

/** The saved studies a search finds, the most recently run first: every word searched for
 * in the name, the country, the province or the district; a study never run sorts by when
 * it was made. */
export function recentStudies(rows: Study[], q: string): Study[] {
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const text = (s: Study) => [s.name, s.iso3, s.admin1, s.admin2, s.admin3].filter(Boolean).join(" ").toLowerCase();
  const when = (s: Study) => s.last_run_at ?? s.created_at ?? "";
  return rows.filter((s) => words.every((w) => text(s).includes(w))).sort((a, b) => when(b).localeCompare(when(a)));
}

/** One page of cards: the page number kept within the pages there are, and the first and
 * last card's place (1-based) for the pager. */
export function cardPage<T>(rows: T[], n: number, per = CARDS_PER_PAGE): { page: number; pages: number; rows: T[]; from: number; to: number } {
  const pages = Math.max(1, Math.ceil(rows.length / per));
  const page = Math.min(Math.max(0, n), pages - 1);
  const slice = rows.slice(page * per, page * per + per);
  return { page, pages, rows: slice, from: slice.length ? page * per + 1 : 0, to: page * per + slice.length };
}

/** Home's filters: a country, a province and a district, each "" for any. */
export interface StudyFilter {
  country: string;
  province: string;
  district: string;
}
export const NO_FILTER: StudyFilter = { country: "", province: "", district: "" };

/** The studies a filter keeps: each part that is set must match. */
export function filterStudies(rows: Study[], f: StudyFilter): Study[] {
  return rows.filter(
    (s) => (!f.country || s.iso3 === f.country) && (!f.province || s.admin1 === f.province) && (!f.district || s.admin2 === f.district),
  );
}

/** Each menu's choices, sorted: the countries of every study, the provinces of the country
 * chosen, the districts of the province chosen, so a menu never offers what finds nothing. */
export function filterChoices(rows: Study[], f: StudyFilter): { countries: string[]; provinces: string[]; districts: string[] } {
  const uniq = (xs: (string | null | undefined)[]) => [...new Set(xs.filter((x): x is string => Boolean(x)))].sort((a, b) => a.localeCompare(b));
  const inCountry = rows.filter((s) => !f.country || s.iso3 === f.country);
  const inProvince = inCountry.filter((s) => !f.province || s.admin1 === f.province);
  return {
    countries: uniq(rows.map((s) => s.iso3)),
    provinces: uniq(inCountry.map((s) => s.admin1)),
    districts: uniq(inProvince.map((s) => s.admin2)),
  };
}
