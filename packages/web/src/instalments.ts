// Instalments carry the fee and the house wiring: the household pays the upfront share at
// connection and the rest in equal months, and the operator fronts what is not paid yet, the
// financing gap, carried at block 9's rate for the lens. Both lines show only when the offer has
// instalments; with none, the default, nothing changes on the page.

import { fmt } from "./components/Num";
import type { DemandResult } from "./types";

type Annual = Record<string, unknown>;

const sum = (a: Annual | null | undefined, key: string): number =>
  ((a?.[key] ?? []) as (number | null)[]).reduce<number>((t, x) => t + Number(x ?? 0), 0);

/** The household's side: what it pays at connection and each month, or null without
 * instalments (or on a run from before). */
export function householdLine(offer: DemandResult["offer"]): string | null {
  const months = Number(offer.instalment_months.value ?? 0);
  const monthly = offer.monthly_payment_usd?.value;
  const upfront = offer.upfront_usd?.value;
  const share = offer.upfront_share?.value;
  if (!months || monthly == null || upfront == null || share == null) return null;
  return (
    `With ${months} instalments the household pays USD ${fmt(upfront, 2)} at connection, ` +
    `${fmt(share * 100, 0)}% of the fee and its wiring, then USD ${fmt(monthly, 2)} a month for ${months} months.`
  );
}

/** The operator's side, from block 9's annual table: the gap it fronts, the cost of carrying
 * it at the lens's rate and the payments never made, over the project; null without any. */
export function operatorLine(annual: Annual | null | undefined, rate: number | null | undefined): string | null {
  const gap = sum(annual, "instalment_gap_real_usd");
  if (!(gap > 0)) return null;
  const financing = sum(annual, "instalment_financing_real_usd");
  const defaults = sum(annual, "instalment_defaults_real_usd");
  const at = typeof rate === "number" ? ` at ${fmt(rate * 100, 1)}% real` : "";
  return (
    `With instalments the operator fronts USD ${fmt(gap, 0)} over the project, what households owe after paying at connection, ` +
    `and carries it${at}: USD ${fmt(financing, 0)}, with USD ${fmt(defaults, 0)} of payments never made.`
  );
}
