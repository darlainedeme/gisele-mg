// The solar year beside its years: on the Supply page, the typical year the PV is sized on, the
// mean of PVGIS's years and SD_y, and the one-year yields exceeded in 50, 90, 95 and 99% of years,
// empirical from the years, normal from SD_y and, labelled apart, the combined stack. Reports only:
// block 6 sizes on the typical year whatever the switch says. The Study options switch "Solar yield
// P50 to P99" (block5.solar_uncertainty, on by default) takes the P values off; NASA POWER's one
// year gives none, said so, never zero.

import { Num } from "../components/Num";
import { Block } from "../components/ui";
import { recordWords } from "../components/SolarLine";
import type { Value } from "../types";
import { at, num, val, type Rec } from "./common";

export const LEVELS = ["P50", "P90", "P95", "P99"] as const;

const ROWS: [string, string, string][] = [
  ["empirical", "From the years", "the years' own yields, the 10th percentile for P90"],
  ["normal", "Normal, from the spread between years", "the mean less 1.28, 1.64 and 2.33 SD_y"],
  ["combined", "With the estimate's uncertainty", "SD_y with 5% satellite, 2% model and 2% loss, root-sum-square"],
];

export function rangeOf(b5: unknown): Rec | null {
  const r = at(b5, "resource", "yield_range");
  return r && typeof r === "object" ? (r as Rec) : null;
}

/** The line above the table: the typical year beside the mean, and why there are no P values
 * when there are none. */
export function rangeLine(r: Rec): string {
  const typ = num(r, "typical_year");
  const mean = num(r, "mean");
  const ratio = num(r, "typical_over_mean");
  const db = recordWords(String(r.database ?? "")) ?? "solar record";
  const years = (r.years as number[] | undefined) ?? [];
  const parts: string[] = [];
  if (typ !== null) parts.push(`typical year ${Math.round(typ).toLocaleString("en-GB")} kWh/kWp, the year the PV is sized on`);
  if (mean !== null && years.length === 2)
    parts.push(`mean of ${String(r.n_years)} years of the ${db} (${years[0]} to ${years[1]}) ${Math.round(mean).toLocaleString("en-GB")}`);
  if (ratio !== null) parts.push(`the typical year is ${((ratio - 1) * 100).toFixed(1)}% ${ratio >= 1 ? "above" : "below"} it, not the P50`);
  if (r.status === "off") parts.push("P values off in Study options (Solar yield P50 to P99)");
  if (r.status === "not_available") parts.push(String(r.note ?? "no P values"));
  return parts.join(" · ");
}

export function SolarRange({ b5 }: { b5: unknown }) {
  const r = rangeOf(b5);
  if (!r) return null;
  const shown = r.status === "computed";
  const sets = ROWS.filter(([k]) => Object.keys((at(r, k) ?? {}) as Rec).length > 0);
  return (
    <Block
      title="The solar year beside its years"
      how={
        <>
          P90 is the yield exceeded in 9 years out of 10 (the 10th percentile), the solar convention, not the high end of a P10 to P90 band.{" "}
          {String(r.method ?? "")}. Reports only: the quick sizing sizes the PV on the typical year.
        </>
      }
    >
      <div className="note" data-testid="solar-range-line">
        {rangeLine(r)}
        {val(r, "sd_y")?.status === "computed" && (
          <>
            {" "}
            · SD_y <Num v={val(r, "sd_y")} digits={1} />
          </>
        )}
      </div>
      {shown && sets.length > 0 && (
        <div className="tw">
          <table className="t" data-testid="solar-range">
            <thead>
              <tr>
                <th>One year, exceeded in</th>
                {LEVELS.map((p) => (
                  <th key={p} className="n">
                    {p}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {sets.map(([k, label, how]) => (
                <tr key={k} data-set={k}>
                  <td title={how}>{label}</td>
                  {LEVELS.map((p) => (
                    <td key={p} className="n">
                      <Num v={val(r, k, p) as Value<unknown> | undefined} digits={0} bare />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Block>
  );
}
