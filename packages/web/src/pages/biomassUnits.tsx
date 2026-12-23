// Biomass in whole units: on Supply, inside "Biomass beside the PV", block 6's whole-unit search.
// Each route the reading found is bought as none or one unit from the table, every size solved, and
// on the full year the leading candidates' own dispatch prices the seasonal store loose (the
// default), baled (the sensitivity) and with none. Each route carries one of five labels, and the
// store the chosen gasifier buys is the one billed. Provisional: the LP dispatches before the store
// is priced.

import { fmt } from "../components/Num";
import { type Rec } from "./common";

const GENSET: Record<string, string> = {
  residues: "gasifier genset",
  dung: "biogas genset",
};
const n = (v: unknown, digits = 0): string =>
  typeof v === "number" ? fmt(v, digits) : "–";
const usd = (v: unknown): string =>
  typeof v === "number" ? `USD ${fmt(v, 0)}` : "not evaluated";

/** Block 6's whole-unit search record, or null when the run has none (the switch off, or older). */
export function unitsOf(biomass: Rec | null): Rec | null {
  const u = biomass?.units;
  return u && typeof u === "object" ? (u as Rec) : null;
}

function capital(s: string): string {
  return s.length > 0 ? s[0].toUpperCase() + s.slice(1) : s;
}

/** The summary line: what was bought, unit by unit, and for a route not built, its label. */
export function unitsSummary(u: Rec): string {
  const chosen = (u.chosen ?? {}) as Record<string, number>;
  const labels = (u.labels ?? {}) as Record<string, Rec>;
  const parts = Object.keys(chosen).map((pool) => {
    const kw = chosen[pool];
    const name = GENSET[pool] ?? pool;
    if (typeof kw === "number" && kw > 0) return `one ${n(kw)} kWe ${name}`;
    const label = String(labels[pool]?.label ?? "");
    return `no ${name} (${label.replace(/_/g, " ") || "none built"})`;
  });
  return `Biomass in commercial unit sizes, provisional: ${parts.join(", ") || "none"}.`;
}

/** A route built at none leaves its fuel's year unused: the MWh a year its genset row says it could
 * burn and does not. */
function leftUnused(pool: string, chosen: Record<string, number>, gensets: Rec[]): string {
  if ((chosen[pool] ?? 0) > 0) return "";
  const g = gensets.find((r) => r.pool === pool && r.status === "computed");
  if (!g || typeof g.budget_kwh !== "number") return "";
  const left = g.budget_kwh - (typeof g.used_kwh === "number" ? g.used_kwh : 0);
  return left > 0 ? ` ${fmt(left / 1000, 1)} MWh of its fuel a year is left unused.` : "";
}

function Labels({
  labels,
  chosen,
  gensets,
}: {
  labels: Record<string, Rec>;
  chosen: Record<string, number>;
  gensets: Rec[];
}) {
  const pools = Object.keys(labels).filter((p) => labels[p]);
  if (pools.length === 0) return null;
  return (
    <ul className="note" data-testid="biomass-labels">
      {pools.map((pool) => {
        const l = labels[pool];
        const lpZero =
          l.lp_zero === true
            ? ` The LP alone left the route at zero (${n(l.relaxed_kw, 1)} kW relaxed).`
            : "";
        return (
          <li key={pool}>
            {capital(GENSET[pool] ?? pool)}: {String(l.text ?? l.label)}
            {l.reason_text ? `: ${String(l.reason_text)}` : ""}. On{" "}
            {String(l.basis ?? "")}.{lpZero}
            {l.caveat ? ` ${capital(String(l.caveat))}.` : ""}
            {leftUnused(pool, chosen, gensets)}
          </li>
        );
      })}
    </ul>
  );
}

function Candidates({
  rows,
  chosen,
}: {
  rows: Rec[];
  chosen: Record<string, number>;
}) {
  if (rows.length === 0) return null;
  const same = (kw: Rec) =>
    Object.keys(chosen).every(
      (p) => Number(kw[p] ?? 0) === Number(chosen[p] ?? 0),
    );
  return (
    <div className="tw">
      <table className="t" data-testid="biomass-candidates">
        <thead>
          <tr>
            <th className="n">Gasifier, kWe</th>
            <th className="n">Biogas, kWe</th>
            <th className="n">No store</th>
            <th className="n">Baled store</th>
            <th className="n">Loose store</th>
            <th className="n">Loose shed</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const kw = (r.kw ?? {}) as Rec;
            const loose = (r.loose ?? {}) as Rec;
            const area = ((loose.area_m2 ?? {}) as Rec).shed;
            return (
              <tr key={i} className={same(kw) ? "chosen" : undefined}>
                <td className="n">{n(kw.residues)}</td>
                <td className="n">{n(kw.dung)}</td>
                <td className="n">{usd(r.no_store_usd)}</td>
                <td className="n">{usd(r.baled_usd)}</td>
                <td className="n">{usd(r.loose_usd)}</td>
                <td className="n">
                  {typeof area === "number"
                    ? `${n(area)} m²`
                    : String(r.store_reason ?? "–")}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export function BiomassUnits({ u, gensets = [] }: { u: Rec; gensets?: Rec[] }) {
  const chosen = (u.chosen ?? {}) as Record<string, number>;
  const labels = (u.labels ?? {}) as Record<string, Rec>;
  const rows = ((u.full_year as Rec[] | undefined) ?? []).filter(Boolean);
  const bought = (u.store_bought ?? null) as Rec | null;
  const basis = (u.store_basis ?? {}) as Rec;
  return (
    <>
      <Labels labels={labels} chosen={chosen} gensets={gensets} />
      <Candidates rows={rows} chosen={chosen} />
      <div className="note" data-testid="biomass-store">
        {bought
          ? `The store: ${n(bought.area_m2)} m² of open-sided roofed shed at USD ${n(bought.usd_m2)} a m², USD ${n(bought.usd)} before installation labour and tax, bought once with no O&M (USD ${n(bought.npc_usd)} of net present cost with the soft costs${typeof bought.markup === "number" ? `, a markup of ${bought.markup.toFixed(3)}` : ""}). The project cost includes the fuel store.`
          : typeof u.store === "string"
            ? `The store is ${u.store}.`
            : "No store is bought: no gasifier genset is built."}{" "}
        {u.full_year_after_pages === true
          ? "These pages chose the units on representative days with no store and priced the store from the run's own full-year dispatch; the full year's candidates, each with its loose store, are compared after these pages."
          : "Costs are net present cost, ranked on the full year with the loose store; the baled store is the sensitivity and adds USD 30 a dry tonne of baling."}{" "}
        {capital(String(basis.lp ?? ""))}.
        {u.held ? ` ${capital(String(u.held))}.` : ""}
      </div>
      {u.search === "limited" && (
        <div className="note" data-testid="biomass-search-limited">
          {LIMITED_SEARCH}
        </div>
      )}
    </>
  );
}

export const LIMITED_SEARCH =
  "These units come from a limited search: with the diesel generator's units chosen again for each combination, the two rules it skips sizes on (a cost bound and convexity) are not proved, so a size it skipped could cost less. The smallest unit of each route that runs on the representative days is always priced on the full year.";
