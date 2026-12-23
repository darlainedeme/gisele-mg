// A new study's name and its options. A study cannot start without a
// name: the one the user types, else the one a place search or the DRE Atlas suggests. The answers
// behind "As of" are in the options below.

/** The name a new study starts with: the one typed, else the one suggested; null when
 * there is neither, and the study waits for one. */
export function studyName(typed: string, suggested: string | null): string | null {
  return typed.trim() || suggested?.trim() || null;
}

/** A search hit's own name: the place's name, else the first part of its full address. */
export function hitName(h: { name?: string | null; display_name?: string | null }): string | null {
  const own = h.name?.trim();
  if (own) return own;
  const first = h.display_name?.split(",")[0]?.trim();
  return first || null;
}

/** What a study's name falls back to on Home while it has none: its district, else its
 * province, as a suggestion the reader can see is one. */
export function suggestedName(s: { name?: string | null; admin2?: string | null; admin1?: string | null }): string | null {
  if (s.name?.trim()) return null;
  return s.admin2?.trim() || s.admin1?.trim() || null;
}

/** What "As of" does, in a reader's words: only the sources that keep their years
 * follow it, and a year before 2013 reads 2013's night lights. */
export const AS_OF_NOTE =
  "Runs the study on the data as they stood in a past year, where a source keeps its years: night lights (2013 to 2020), the power lines mapped by then, and the detailed sizing's calendar. Every other layer is read as it is today. A year before 2013 reads the 2013 night lights.";

/** The first year "As of" accepts, the first year of night lights. */
export const AS_OF_MIN = 2013;
