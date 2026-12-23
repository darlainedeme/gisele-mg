// The monthly payment per connected household beside the cost per kWh: the tariff's bill of the
// households' monthly kWh, the upfront payment on its own line, and the payment's share of the
// site's consumption at matched quantiles, against the report's 5% and 10% normative lines (a
// reference, never a gate). One sentence shared by the Business page and the Report tab.

type Rec = Record<string, unknown>;

function n(o: unknown, ...path: string[]): number | null {
  let x: unknown = o;
  for (const k of path) x = x && typeof x === "object" ? (x as Rec)[k] : undefined;
  return typeof x === "number" && Number.isFinite(x) ? x : null;
}

const usd = (x: number) => (x >= 10 ? x.toFixed(0) : x.toFixed(2));
const pc = (x: number) => `${(x * 100).toFixed(1)}%`;

/** The payment's sentences, or null for a run that stored none. */
export function paymentLines(p: unknown): string[] | null {
  if (!p || typeof p !== "object") return null;
  const r = p as Rec;
  const t = n(r, "tariff_usd_kwh");
  const p50 = n(r, "usd_month", "p50");
  if (t === null || p50 === null) return null;
  const p10 = n(r, "usd_month", "p10");
  const p90 = n(r, "usd_month", "p90");
  const fixed = n(r, "fixed_charge_usd_month") ?? 0;
  const lines = [
    `A connected household pays USD ${usd(p50)} a month at USD ${t.toFixed(3)}/kWh` +
      (p10 !== null && p90 !== null ? ` (P10 USD ${usd(p10)} to P90 USD ${usd(p90)})` : "") +
      (fixed > 0 ? `, the energy charge plus a fixed charge of USD ${usd(fixed)}` : ", the energy charge alone") +
      ", in the year it connects.",
  ];
  const up = n(r, "upfront", "upfront_usd");
  if (up !== null) {
    const fee = n(r, "upfront", "connection_fee_usd") ?? 0;
    const wiring = n(r, "upfront", "wiring_household_usd") ?? 0;
    const inst = n(r, "upfront", "instalment_usd_month") ?? 0;
    const months = n(r, "upfront", "instalment_months") ?? 0;
    lines.push(
      `Upfront, on its own line: USD ${usd(up)} at connection (fee USD ${usd(fee)}, wiring USD ${usd(wiring)})` +
        (months > 0 && inst > 0 ? `, then USD ${usd(inst)} a month for ${months} months` : "") +
        ".",
    );
  }
  const s = (r.share_of_consumption ?? {}) as Rec;
  if (s.available === true) {
    const sh = (s.shares ?? {}) as Rec;
    const mid = n(sh, "p50");
    const lo = n(sh, "p20");
    const hi = n(sh, "p80");
    if (mid !== null) {
      lines.push(
        `That is ${pc(mid)} of the median household's consumption` +
          (lo !== null && hi !== null ? ` (${pc(lo)} at the 20th percentile, ${pc(hi)} at the 80th, matched quantiles)` : "") +
          `, against 5% and 10%, the ${String(s.lines_label ?? "normative thresholds")}. ` +
          // the levels are the national survey's, placed at the site's wealth ranks
          "The consumption is not measured here: the site's households are placed on the national consumption distribution by the relative wealth index. " +
          "The share of households above each line is not available: no household-level pairing.",
      );
    }
  } else {
    lines.push("Its share of household spending is not available: the run holds no household consumption.");
  }
  return lines;
}
