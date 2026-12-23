// The other sources the run sizes, on the views that had shown only the PV, the battery and the
// generator. A column or a series appears only on a run that carries it, so a run with wind, hydro
// and biomass off shows what it showed.
import { fmt } from "../components/Num";

type Rec = Record<string, unknown>;

/** Which of the other sources' kW a table's rows carry. */
export function sourceColumns(rows: Rec[]): { wind: boolean; biomass: boolean } {
  return {
    wind: rows.some((r) => typeof r.wind_kw === "number"),
    biomass: rows.some((r) => typeof r.biomass_kw === "number"),
  };
}

/** One row's kW of a source, or a dash where the row has none or is infeasible. */
export function sourceCell(r: Rec, key: "wind_kw" | "biomass_kw", feasible = true): string {
  const v = r[key];
  return feasible && typeof v === "number" ? fmt(v, 1) : "–";
}

/** The first week's series for the other sources, as Month by month shows them. */
export function weekSources(week: Record<string, number[] | undefined>): { label: string; values: number[]; color: string }[] {
  return [
    ...(week.wind_used ? [{ label: "wind used", values: week.wind_used, color: "--oi-sky" }] : []),
    ...(week.biomass ? [{ label: "biomass", values: week.biomass, color: "--oi-green" }] : []),
    ...(week.hydro_used ? [{ label: "hydro used", values: week.hydro_used, color: "--oi-grey" }] : []),
  ];
}
