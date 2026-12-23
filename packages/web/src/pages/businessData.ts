import type { Annual } from "../narrativeSystem";

/** A partial or absent column is not evidence of a zero payment. */
export function annualTotal(annual: Annual | null, key: string, afterBuild = false): number | null {
  const years = annual?.year;
  const xs = annual?.[key];
  if (!years?.length || years.some((x) => typeof x !== "number" || !Number.isFinite(x)) || !xs || xs.length !== years.length) return null;
  const chosen = xs.filter((_, i) => !afterBuild || Number(years[i]) > 0);
  if (!chosen.length || chosen.some((x) => typeof x !== "number" || !Number.isFinite(x))) return null;
  return (chosen as number[]).reduce((a, b) => a + b, 0);
}

