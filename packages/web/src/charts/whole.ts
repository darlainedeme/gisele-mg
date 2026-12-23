// People are counted whole: a chart of people writes whole numbers to its CSV, never half a person.
// Where the cells are parts of one total (the age pyramid's bands of men and women), rounding each
// on its own would not add up to the total the page shows (2,212 against 2,209 on one study), so
// the parts are rounded together: largest remainder, the method seats are shared out by. Pure, so
// the charts and their tests share it.

/** Whole numbers that add up to the total's own rounding: each value's floor, then one more for
 * the values with the largest fractions, the earlier value first on a tie. A list with a
 * negative or a non-finite value has no such total, and each value is rounded on its own. */
export function wholeParts(values: number[]): number[] {
  if (!values.every((v) => Number.isFinite(v) && v >= 0)) return values.map((v) => Math.round(v));
  const floors = values.map(Math.floor);
  let left = Math.round(values.reduce((a, b) => a + b, 0)) - floors.reduce((a, b) => a + b, 0);
  const byFraction = values.map((v, i) => [v - floors[i], i] as const).sort((a, b) => b[0] - a[0] || a[1] - b[1]);
  const out = [...floors];
  for (const [, i] of byFraction) {
    if (left <= 0) break;
    out[i] += 1;
    left -= 1;
  }
  return out;
}

/** The age pyramid's bands in whole people: men and women of every band rounded together, so
 * all the cells add up to the rounded total. */
export function wholeGroups<T extends { male: number; female: number }>(groups: T[]): T[] {
  const parts = wholeParts(groups.flatMap((g) => [g.male, g.female]));
  return groups.map((g, i) => ({ ...g, male: parts[2 * i], female: parts[2 * i + 1] }));
}

/** A value in whole units, null kept as it is. */
export function wholeValue(v: number | null | undefined): number | null {
  return v === null || v === undefined || !Number.isFinite(v) ? null : Math.round(v);
}
