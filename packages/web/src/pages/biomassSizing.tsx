// Biomass sized beside the PV: on Supply, block 6's biomass record with the Study options switch "Biomass reading"
// (block5.biomass_option) on. A gasifier genset burns the crop residues and a biogas genset the cattle dung, each
// at most its fuel's year of net electricity: an annual fuel budget, never a season, and a floor credit only as a
// labelled conditional case, never firm service. With the seasonal residue limit on the gasifier burns its residue
// cohorts by season, and a gasifier with no dated cohort reads not evaluated with its reason, never a fuel too
// small or too dear.

import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import { at, sentences, val, type Rec } from "./common";
import { BiomassUnits, unitsOf, unitsSummary } from "./biomassUnits";
import { MGPY_NO_SEASONS } from "./mgpyBiomass";
import { SeasonSizing } from "./residueSeason";

/** Block 6's biomass record, or null when the switch was off (or the run is older). */
export function biomassOf(b6: unknown): Rec | null {
  const r = at(b6, "biomass");
  return r && typeof r === "object" ? (r as Rec) : null;
}

/** The two gensets' kW together, as one value for the Supply page's tile; none with the
 * switch off. Its tag and note are the gasifier's (both are block 6's sizes). */
export function biomassKw(b: unknown): ReturnType<typeof val> {
  const g = val(b, "sizes", "gasifier_kw");
  if (!g) return undefined;
  const d = val(b, "sizes", "biogas_kw");
  const kw = (typeof g.value === "number" ? g.value : 0) + (d && typeof d.value === "number" ? d.value : 0);
  return { ...g, value: kw };
}

const n = (v: unknown, digits = 1): string => (typeof v === "number" ? fmt(v, digits) : "–");

/** The summary line with the seasonal residue limit on: what is modelled, and for a genset not
 * sized, why, a not-evaluated genset by its reason, never the fuel's price. */
function seasonalSummary(r: Rec, rows: Rec[], sized: boolean): string {
  const season = r.season as Rec;
  if (sized) {
    if (season.status === "computed") {
      return `${n(r.kw)} kW of biomass gensets: the gasifier genset on the seasonal residue limit, the biogas genset on its annual fuel budget.`;
    }
    const why = season.status === "failed" ? "is not shown as computed, its replay failed" : "is not evaluated";
    return `${n(r.kw)} kW of biomass gensets: the seasonal residue limit ${why} for the gasifier genset (below), and the biogas genset is on its annual fuel budget.`;
  }
  const parts = rows.map((g) =>
    g.status !== "computed"
      ? `the ${String(g.genset)} is not evaluated (${String(g.note ?? "")})`
      : g.pool === "residues"
        ? `the ${String(g.genset)}'s fuel by season is too small, or too dear beside the PV and the battery`
        : `the ${String(g.genset)}'s fuel year is too small, or too dear beside the PV and the battery`,
  );
  return parts.length > 0 ? `No biomass genset is sized: ${parts.join("; ")}.` : "No biomass genset is sized.";
}
const mwh = (v: unknown): string => (typeof v === "number" ? `${fmt(v / 1000, 1)} MWh` : "–");
const pct = (v: unknown): string => (typeof v === "number" ? `${fmt(v * 100, 1)}%` : "–");

function Gensets({ rows }: { rows: Rec[] }) {
  return (
    <div className="tw">
      <table className="t" data-testid="biomass-gensets">
        <thead>
          <tr>
            <th>Genset</th>
            <th className="n">Sized</th>
            <th className="n">Fuel's year</th>
            <th className="n">Burnt</th>
            <th className="n">Fuel burnt</th>
            <th className="n">Floor credit</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) =>
            r.status === "computed" ? (
              <tr key={String(r.pool)}>
                <td>
                  {String(r.genset)} ({String(r.fuel)})
                </td>
                <td className="n">{n(r.kw)} kW</td>
                <td className="n">{mwh(r.budget_kwh)}</td>
                <td className="n">
                  {mwh(r.used_kwh)} ({pct(r.budget_used_share)})
                </td>
                <td className="n">
                  {n(r.fuel_burnt_t, 1)} t {String(r.mass_basis)}
                </td>
                <td className="n">{n(r.firm_credit_kw, 2)} kW</td>
              </tr>
            ) : (
              <tr key={String(r.pool)}>
                <td>
                  {String(r.genset)} ({String(r.fuel)})
                </td>
                <td className="n" colSpan={5}>
                  not evaluated: {String(r.note ?? "")}
                </td>
              </tr>
            ),
          )}
        </tbody>
      </table>
    </div>
  );
}

/** The Study options switch that searches the biomass units with whole generator units: off, the pages size on the quick
 * search and the check runs after them; on, the pages run the whole-unit search themselves. */
export const WHOLE_UNITS_KEY = "block6.biomass_search_whole_units";

/** The background check's line, or null when it hasn't run, wasn't needed or holds nothing. */
export function biomassCheckLine(check: unknown): { text: string; agrees: boolean } | null {
  const c = check && typeof check === "object" ? (check as Rec) : null;
  if (!c || c.status !== "computed" || typeof c.note !== "string") return null;
  return { text: c.note, agrees: c.agrees === true };
}

export function BiomassSizing({ b, check, onWholeUnits }: { b: unknown; check?: unknown; onWholeUnits?: () => void }) {
  const r = biomassOf(b);
  const line = biomassCheckLine(check);
  if (!r) return null;
  const rows = ((r.gensets as Rec[] | undefined) ?? []).filter(Boolean);
  const proc = (r.procurement ?? {}) as Rec;
  const sized = typeof r.kw === "number" && r.kw > 0;
  // the seasonal residue limit on: block 6 writes its season, computed or not
  const seasonal = Boolean(r.season && typeof r.season === "object");
  // Bought in whole units, each route with its label
  const units = unitsOf(r);
  return (
    <Block
      title="Biomass beside the PV (provisional)"
      how={
        <>
          A gasifier genset on the crop residues and a biogas genset on the cattle dung around the site, each at most its fuel's year of
          net electricity from the Resource page's reading. {String(r.package ?? "")}. Prices, O&amp;M shares and lives are placeholders
          until they are validated.
        </>
      }
    >
      <div className="note" data-testid="biomass-summary">
        {units
          ? unitsSummary(units)
          : seasonal
            ? seasonalSummary(r, rows, sized)
            : sized
              ? `${n(r.kw)} kW of biomass gensets, on an annual fuel budget: seasonal availability is not modelled.`
              : "No biomass genset is sized: the fuel's year is too small, or too dear beside the PV and the battery."}
      </div>
      {rows.length > 0 && <Gensets rows={rows} />}
      {units && <BiomassUnits u={units} gensets={rows} />}
      {line && (
        <div className="note" data-testid="biomass-check">
          {line.text}
        </div>
      )}
      {line && !line.agrees && onWholeUnits && (
        <button onClick={onWholeUnits} data-testid="biomass-check-run">
          Add the whole-unit search to the run
        </button>
      )}
      <SeasonSizing season={r.season} />
      <div className="note" data-testid="biomass-engines">
        {sentences(r.firm, r.conversion, r.mgpy, MGPY_NO_SEASONS)}
      </div>
      <div className="note" data-testid="biomass-procurement">
        The fuel, {proc.case === "committed" ? "committed" : "consumed-only"}: USD {n(proc.consumed_usd_year, 0)} a year for what burns, USD{" "}
        {n(proc.committed_usd_year, 0)} a year to collect the whole year's fuel whether it burns or not (a named case beside the sizing,
        not sized again).
      </div>
    </Block>
  );
}
