// The generator in whole units on Supply: the units bought and their D prices with their South
// African provenance, the label a bank of more than one unit carries, the winner against the
// runner-up with the margin and the close-call label, and the final replay's unserved energy
// against the cap with its tolerance.

import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import { at, type Rec } from "./common";

/** Block 6's whole-unit record when the switch is on, or null (off, or an older run). */
export function gensetUnitsOf(b6: unknown): Rec | null {
  const r = at(b6, "genset_units");
  if (!r || typeof r !== "object") return null;
  const on = (r as Rec).on;
  const value = on && typeof on === "object" ? (on as Rec).value : on;
  return value === true ? (r as Rec) : null;
}

const value = (v: unknown): unknown => (v && typeof v === "object" && "value" in (v as Rec) ? (v as Rec).value : v);
const n = (v: unknown, digits = 1): string => (typeof value(v) === "number" ? fmt(value(v) as number, digits) : "–");
const usd = (v: unknown): string => (typeof value(v) === "number" ? `USD ${fmt(value(v) as number, 0)}` : "–");
const recs = (v: unknown): Rec[] => (Array.isArray(v) ? (v.filter((x) => x && typeof x === "object") as Rec[]) : []);

/** The units bought, as "1 × Perkins XL10P package (9 kVA, 7.2 kW)", or null for none. */
export function unitsLine(r: Rec): string | null {
  const units = recs(r.combination);
  if (!units.length) return null;
  return units.map((u) => `${String(u.count)} × ${String(u.name)} (${n(u.kva, 0)} kVA, ${n(u.kw)} kW)`).join(" and ");
}

/** The per-kW sensitivity's rate as the run applied it: block 6's record, or for a run saved
 * before it was recorded, the first unit's price over its kW; never a fixed USD 400, since the
 * catalogue's line can be edited. */
export function perKwRate(r: Rec): string {
  const rate = value(r.usd_per_kw);
  if (typeof rate === "number") return `USD ${fmt(rate, 0)} a kW`;
  const u = recs(r.combination)[0];
  const kw = value(u?.kw);
  const price = value(u?.usd_per_unit);
  if (typeof kw === "number" && kw > 0 && typeof price === "number") return `USD ${fmt(price / kw, 0)} a kW`;
  return "per-kW price";
}

/** The winner against the runner-up on the replayed cost they were ranked on. */
export function closeCallLine(r: Rec): string | null {
  const c = r.close_call as Rec | null | undefined;
  if (!c || typeof c !== "object") return null;
  const pct = typeof c.margin_share === "number" ? fmt(100 * c.margin_share, 2) : "–";
  const runner = Number(c.runner_up_kw) > 0 ? `${n(c.runner_up_kw)} kW` : "no generator";
  const head =
    `Chosen over the runner-up, ${runner}, by ${usd(c.margin_usd)} (${pct}%) of replayed net present cost on ${String(c.basis ?? "")}: ` +
    `${usd(c.winner_replayed_npc_usd)} against ${usd(c.runner_up_replayed_npc_usd)}.`;
  return c.sensitive ? `${head} The choice is ${String(c.label ?? "sensitive to D equipment costs and fuel")}.` : head;
}

/** The final replay's unserved energy against the cap, with its tolerance. */
export function capLine(r: Rec): string | null {
  const c = r.cap as Rec | undefined;
  if (!c || typeof c !== "object") return null;
  const share = typeof c.cap_share === "number" ? `${(100 * c.cap_share).toFixed(2)}% ` : "";
  const head = `The final replay, at full precision, leaves ${n(c.unserved_kwh)} kWh a year unserved against the ${share}cap's ${n(c.cap_kwh)} kWh`;
  if (c.within === false) {
    return `${head}: no option meets the cap within its ${n(c.tolerance_kwh, 2)} kWh tolerance, so this is the one with the least shortfall.`;
  }
  return `${head}, ${n(c.residual_kwh)} kWh to spare (tolerance ${n(c.tolerance_kwh, 2)} kWh).`;
}

export function GensetUnits({ b }: { b: unknown }) {
  const r = gensetUnitsOf(b);
  if (!r) return null;
  const units = unitsLine(r);
  const bank = r.bank as Rec | undefined;
  const perKw = value(r.price_basis) === "per_kw";
  const close = closeCallLine(r);
  const cap = capLine(r);
  return (
    <Block title="The generator in whole units">
      <p data-testid="genset-units-summary">
        {units
          ? `The generator is ${units}: ${n(r.kw)} kW, ${usd(r.equipment_usd)} of equipment, provisional.`
          : "No generator: the whole-unit search chose none."}
      </p>
      {bank?.label ? (
        <p data-testid="genset-units-bank">
          {String(bank.label)[0].toUpperCase() + String(bank.label).slice(1)} ({String(bank.units)} units).
        </p>
      ) : null}
      <p data-testid="genset-units-price">
        {perKw
          ? `Priced at the catalogue's ${perKwRate(r)}, the sensitivity, in place of the provisional installed cost estimates for commercial unit sizes.`
          : `Prices: ${String(value(r.provenance) ?? "")}.`}
      </p>
      {close ? <p data-testid="genset-units-close-call">{close}</p> : null}
      {cap ? <p data-testid="genset-units-cap">{cap}</p> : null}
    </Block>
  );
}
