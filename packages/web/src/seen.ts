// Seen and said: what is written, photographed and reported about a site's place, from GET
// /api/runs/{id}/seen. Read on request and kept for the day; no step of the run reads it. News
// items are leads: headline, source, date and link, marked unverified.

export interface SeenWiki {
  lang: string;
  title: string;
  extract: string | null;
  link: string;
}

export interface SeenText {
  qid: string;
  level: "district" | "province";
  division: string;
  label: string | null;
  description: string | null;
  population: number | null;
  population_year: string | null;
  link: string;
  wikipedia: SeenWiki | null;
}

export interface SeenPhoto {
  title: string;
  thumb: string | null;
  link: string | null;
  author: string | null;
  licence: string | null;
  km: number | null;
}

/** Nearby results can include images with coordinates for the subject, taken from orbit or the air.
 * The saved response has no camera metadata, so a photo is left out when its title or credit names
 * an orbital or aerial source, or when it lies beyond the search radius; every other photo shows. */
export function groundPhotos(photos: SeenPhoto[], radius: number): SeenPhoto[] {
  return photos.filter((photo) => {
    if (!photo.thumb || (photo.km !== null && (photo.km < 0 || photo.km > radius || !Number.isFinite(photo.km)))) return false;
    const credit = `${photo.title} ${photo.author ?? ""}`;
    return !/\b(?:ISS\d+|STS\d+|astronaut|satellite|orbital|aerial|drone|space station|space center)\b/i.test(credit);
  });
}

export interface SeenLead {
  headline: string;
  source: string;
  via: string;
  date: string | null;
  link: string;
  unverified: true;
}

export interface SeenSource {
  available: boolean;
  note: string | null;
  count: number;
  window?: string;
}

interface Section<T> {
  available: boolean;
  items: T[];
  note: string | null;
  licence: string;
}

export interface Seen {
  text: Section<SeenText>;
  photos: Section<SeenPhoto>;
  news: Section<SeenLead> & { sources?: Record<string, SeenSource>; district?: string | null; since?: string };
  read_on: string;
  rule: Record<string, { value: unknown; unit: string | null; basis: string }>;
  note: string;
}

export const NOT_ANSWERED = "did not answer this time";

/** The same, for a reader: the section's own empty sentence where the source answered with nothing,
 * else that it could not be read; the server's words go on hover. */
export function plainEmpty(s: { available: boolean; note: string | null }, none: string): string {
  return s.available ? none : "Could not be read this time.";
}

/** A section's note under what it shows: a source that failed to answer, plainly. */
export function plainNote(note: string): string {
  return /not reached|HTTP \d{3}/i.test(note) ? "One of the sources did not answer this time, so what it holds is missing here." : note;
}

/** A news source's state on one line: its leads, or that it did not answer. */
export function sourceState(src: SeenSource): string {
  if (!src.available) return NOT_ANSWERED;
  return `${src.count} lead${src.count === 1 ? "" : "s"}${src.window ? ` (${src.window})` : ""}`;
}

// A hover says what a failure means, never a status code.

/** The news sources by their reader names (GDACS is the lexicon's; GDELT and ReliefWeb are
 * plain descriptions until the lexicon has rows for them). */
export const READER_SOURCE: Record<string, string> = {
  GDACS: "Disaster alerts",
  GDELT: "News reports",
  ReliefWeb: "Humanitarian reports",
};

export function readerSource(name: string): string {
  return READER_SOURCE[name] ?? name;
}

/** A headline as a reader reads it: a storm's alert code ("Tropical Cyclone CHIDO-25") as its
 * name and year ("Tropical Cyclone Chido (2025)"), so no code is left without its hover. */
export function plainHeadline(headline: string): string {
  return headline.replace(/\b([A-Z]{3,})-(\d{2})\b/g, (_, name: string, yy: string) => `${name[0]}${name.slice(1).toLowerCase()} (20${yy})`);
}

/** What a read that failed means to a reader, for a hover. */
export function plainReason(note: string | null | undefined): string | undefined {
  if (!note) return undefined;
  if (/\b429\b/.test(note)) return "The service was busy; try again later.";
  if (/\b404\b/.test(note)) return "The service has nothing for this place.";
  if (/for this country|mirror/i.test(note)) return "The tool has no copy of this source for this country yet.";
  if (/HTTP \d{3}|answered \d{3}|not reached|not read|timed? ?out|failed/i.test(note)) return "The service did not answer; try again later.";
  return note;
}

const LANGUAGE: Record<string, string> = {
  pt: "Portuguese",
  en: "English",
  fr: "French",
  sw: "Swahili",
  rw: "Kinyarwanda",
  ha: "Hausa",
  yo: "Yoruba",
  ig: "Igbo",
  lg: "Luganda",
};

/** A language by its name, for an article's link ("the article, in Portuguese"). */
export function languageName(code: string): string {
  return LANGUAGE[code] ?? code;
}
