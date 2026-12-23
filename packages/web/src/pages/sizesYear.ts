// The year the stored system sizes stand for (every size says its year, and Summary and Supply
// lead with the same year). Both pages read the same stored sizes; this says which year they are.
// - Otherwise they are the sizes for the year the system is sized for, the year of largest demand
//   (`design_year`).
// Nothing is computed here but finding that step.

import type { Study } from "../study";
import { at, num, type Rec } from "./common";

export interface SizesYear {
  year: number;
  // in a sentence: "from year 6", or "for year 6, the year of largest demand"
  words: string;
  // in a card with no room to spare: "from year 6", or "for year 6", the rest on hover
  brief: string;
  // on a chart: "from year 6", or "year 6"
  short: string;
}

const SIZES = ["pv_kwp", "battery_kwh", "genset_kw", "gasifier_kw", "biogas_kw", "wind_kw", "hydro_kw"];

/** The year the stored sizes stand for; null where the run says neither. */
export function sizesYear(study: Pick<Study, "swapped" | "blocks">, b: unknown): SizesYear | null {
  const steps = study.swapped ? ((at(study.blocks.block6_mgpy, "sizes_by_step") ?? []) as Rec[]) : [];
  if (Array.isArray(steps) && steps.length > 0) {
    const last = steps[steps.length - 1];
    const same = (s: Rec) => SIZES.every((k) => Math.abs((Number(s[k]) || 0) - (Number(last[k]) || 0)) < 0.05);
    const first = steps.find(same) ?? last;
    const y = Number(first.from_year);
    if (Number.isFinite(y) && y >= 1) return { year: y, words: `from year ${y}`, brief: `from year ${y}`, short: `from year ${y}` };
  }
  const d = num(b, "design_year");
  return d !== null ? { year: d, words: `for year ${d}, the year of largest demand`, brief: `for year ${d}`, short: `year ${d}` } : null;
}
