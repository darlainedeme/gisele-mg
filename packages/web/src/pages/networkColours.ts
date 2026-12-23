// The Network map's colours: each legend entry's own, and the feeders', which take none of them, so
// a feeder never reads as the MV line, a transformer, a line the loop cut or added, a building's
// status, a homestead's outline or the base map under it. The report's network map draws its LV
// lines in the first feeder colour (`gisele.api.report_figs.LV_LINE`).
//
// Each is at least 20 in CIEDE2000 colour difference from every colour below that can share the
// map, and at least 15 from each other: they mean one thing, a feeder, and the colour only tells
// neighbours apart. A design with more feeders takes the colours again in this order (the seventh
// feeder the first's), and the feeder table and each feeder's tooltip give its number. The tests
// check all three (`homesteads.test.tsx`).

import { OTHER, REACH } from "./homesteads";
import { OI, hex, type RGB } from "./legends";

export const FEEDER: RGB[] = [
  [64, 24, 248], // ultramarine
  [0, 128, 200], // azure
  [184, 48, 248], // violet
  [112, 64, 136], // plum
  [0, 80, 168], // cobalt
  [120, 112, 192], // periwinkle
];

export const MOST_FEEDERS = 6;

export const feederColour = (feeder: number): RGB => FEEDER[feeder % FEEDER.length];

export const DROP: RGB = [138, 125, 113];

/** The legend's swatch for the feeders: one segment for each feeder the map draws. */
export function feederSwatch(feeders: number[]): string {
  const used = [...new Set(feeders)].sort((a, b) => a - b);
  if (used.length < 2) return hex(feederColour(used[0] ?? 0));
  const w = 100 / used.length;
  const stops = used.map((f, i) => `${hex(feederColour(f))} ${(i * w).toFixed(2)}% ${((i + 1) * w).toFixed(2)}%`);
  return `linear-gradient(90deg, ${stops.join(", ")})`;
}

/** Every other colour the Network map draws, by what it is. */
export function legendColours(): Record<string, RGB> {
  const out: Record<string, RGB> = {
    "service drops": DROP,
    "MV line, the power house, a homestead under the pointer": OI.ink,
    "pole transformers": OI.purple,
    "cut at the cost-covering tariff, beyond reach": OI.vermillion,
    "added at the cost-covering tariff, homestead outlines": OI.green,
    "a homestead the census calibration drops, outlined": [120, 120, 120],
    "a building's edge": [60, 60, 60],
    "the study polygon, a building under the pointer": OI.orange,
  };
  for (const v of Object.values(REACH)) out[v.label] = v.fill;
  for (const v of Object.values(OTHER)) {
    out[v.label] = v.fill;
    if (v.line) out[`${v.label} (edge)`] = [v.line[0], v.line[1], v.line[2]];
  }
  return out;
}

/** The base map's areas and lines a feeder can cross: OpenFreeMap's "liberty" style as the API
 * serves it.
 *
 * Its label text is left out of the check: labels are small glyphs, not lines or fills, and the
 * only six colours that also clear them take hues the legend already uses. The cobalt stays,
 * though it is 5.9 in CIEDE2000 from the water labels' blue (#2e5a80), and 8.0 from the blue-grey
 * of other labels (#495e91). */
export const BASEMAP: Record<string, RGB> = {
  background: [248, 244, 240],
  water: [160, 200, 240],
  "water, second fill": [158, 189, 255],
  road: [255, 255, 255],
  "minor road": [255, 238, 170],
  "major road": [255, 204, 136],
  "road casing": [233, 172, 119],
  "grey road": [187, 187, 187],
  path: [207, 205, 202],
  "rail and boundary": [104, 104, 106],
  grass: [216, 232, 200],
  park: [176, 213, 154],
  wood: [172, 227, 140],
  landuse: [222, 227, 205],
  building: [220, 217, 214],
  sand: [247, 239, 195],
  pitch: [95, 208, 100],
};
