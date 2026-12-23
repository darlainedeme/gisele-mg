// MicroGridsPy carrying biomass: on the MicroGridsPy tab, a run with the Study options switch "Biomass reading"
// (block5.biomass_option) on. Each fuel's genset is a generator of its own beside the diesel one, at most its fuel's
// year of net electricity every year (the yearly fuel constraint) and block 6's cap on its kW.

import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import { at, type Rec } from "./common";

/** MicroGridsPy's biomass gensets, or null on a run with no biomass fuel (or an older run). */
export function mgpyBiomassOf(b: unknown): Rec | null {
  const r = at(b, "biomass");
  return r && typeof r === "object" ? (r as Rec) : null;
}

/** The gensets' kW together, for the tab's tile; null with no biomass genset. */
export function mgpyBiomassKw(b: unknown): number | null {
  const r = mgpyBiomassOf(b);
  if (!r) return null;
  return ((r.gensets as Rec[] | undefined) ?? []).reduce((s, g) => s + (typeof g.kw === "number" ? g.kw : 0), 0);
}

/** What MicroGridsPy's biomass leaves out. */
export const MGPY_NO_SEASONS =
  "MicroGridsPy's biomass has a yearly limit and no seasons: each genset may burn its fuel's year in any hour, so it never sees the months a seasonal residue leaves empty, and with the seasonal residue limit on only the quick sizing has the seasons";

const n = (v: unknown, digits = 1): string => (typeof v === "number" ? fmt(v, digits) : "–");
const mwh = (v: unknown): string => (typeof v === "number" ? `${fmt(v / 1000, 1)} MWh` : "–");
const pct = (v: unknown): string => (typeof v === "number" ? `${fmt(v * 100, 1)}%` : "–");

export function MgpyBiomass({ b }: { b: unknown }) {
  const r = mgpyBiomassOf(b);
  if (!r) return null;
  const rows = ((r.gensets as Rec[] | undefined) ?? []).filter(Boolean);
  const basis = String(r.basis ?? "");
  return (
    <Block
      title="Biomass gensets (provisional)"
      how={
        <>
          Each fuel the Resource page&apos;s reading found is a generator of its own beside the diesel one: at most its fuel&apos;s year of
          net electricity every year, and at most {n(r.max_kw, 0)} kW, at the quick sizing&apos;s price, O&amp;M and life. Its fuel is the
          collection only. Prices, O&amp;M shares and lives are placeholders until they are validated.
        </>
      }
    >
      <div className="tw">
        <table className="t" data-testid="mgpy-biomass">
          <thead>
            <tr>
              <th>Genset</th>
              <th className="n">Sized</th>
              <th className="n">Fuel&apos;s year</th>
              <th className="n">Burnt, final year</th>
              <th className="n">Fuel burnt</th>
              <th className="n">Its collection</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((g) => (
              <tr key={String(g.pool)}>
                <td>
                  {String(g.genset)} ({String(g.fuel)})
                </td>
                <td className="n">{n(g.kw)} kW</td>
                <td className="n">{mwh(g.budget_kwh)}</td>
                <td className="n">
                  {mwh(g.used_kwh)} ({pct(g.budget_used_share)})
                </td>
                <td className="n">
                  {n(g.fuel_burnt_t, 1)} t {String(g.mass_basis)}
                </td>
                <td className="n">USD {n(g.consumed_usd_year, 0)} a year</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="note">{`${basis.charAt(0).toUpperCase()}${basis.slice(1)}. ${String(r.firm ?? "")}.`}</div>
      <div className="note" data-testid="mgpy-biomass-seasons">
        {MGPY_NO_SEASONS}.
        {rows.some((g) => typeof g.held_kw === "number")
          ? " Each genset is held at the whole units the quick sizing chose, so both engines size the same choice."
          : ""}
      </div>
    </Block>
  );
}
