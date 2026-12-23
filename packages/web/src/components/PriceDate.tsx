import { createContext, useContext } from "react";
import type { PriceSource } from "../types";

export const PriceDatesContext = createContext<{
  runDate?: string;
  sources?: Record<string, PriceSource>;
}>({});

// A partial date retains its precision. Only call it old once every possible day
// in that month/year is over 90 days old. UTC calendar days ignore browser timezone.
function lastDay(date: string | null | undefined): number | null {
  if (!date || !/^\d{4}(-\d{2}){0,2}$/.test(date)) return null;
  const [y, m, d] = date.split("-").map(Number);
  const t = d === undefined ? Date.UTC(y, m ?? 12, 0) : Date.UTC(y, m - 1, d);
  const check = new Date(t).toISOString().slice(0, date.length);
  return check === date ? t : null;
}

/** Whether a dated price is more than 90 calendar days older than the run. */
export function priceDateStale(source: PriceSource | undefined, runDate?: string): boolean {
  const day = lastDay(source?.date);
  const run = lastDay(runDate?.slice(0, 10));
  return day !== null && run !== null && run - day > 90 * 86400000;
}

// The source's own date, or its label when it has one ("tariff schedule of 2022"). An old price
// says how old it is by its date alone, which the lexicon asks for in place of the word "stale",
// and the date is set in bold with the age in its tooltip.
export function priceDateText(source: PriceSource | undefined): string {
  if (lastDay(source?.date) === null) return "date unknown";
  return `source ${source?.label || source?.date}`;
}

export const OLD_PRICE = "more than 90 days older than the run";

export function usePriceDateText() {
  const { sources } = useContext(PriceDatesContext);
  return (price: string) => priceDateText(sources?.[price]);
}

export function PriceDate({ price, unknown = false }: { price: string; unknown?: boolean }) {
  const { sources, runDate } = useContext(PriceDatesContext);
  const source = unknown ? undefined : sources?.[price];
  const old = priceDateStale(source, runDate);
  const title = [sources?.[price]?.source, old ? OLD_PRICE : ""].filter(Boolean).join(", ");
  return (
    <small className={old ? "price-date old" : "price-date"} title={title || undefined}>
      {priceDateText(source)}
    </small>
  );
}

// Source prices only. Computed tariffs and forecast exchange rates have no source date.
export function priceKey(key: string): string | null {
  const k = key.replace(/^country\./, "");
  return ({
    "regulation.diesel": "diesel_usd_l",
    "regulation.petrol": "petrol_usd_l",
    "regulation.utility_tariff": "utility_standard_usd_kwh",
    "regulation.utility_tariff_local": "utility_standard_usd_kwh",
    "regulation.utility_lifeline": "utility_lifeline_usd_kwh",
    "regulation.utility_lifeline_local": "utility_lifeline_usd_kwh",
    "regulation.minigrid_tariff": "minigrid_tariff_usd_kwh",
    "regulation.minigrid_tariff_local": "minigrid_tariff_usd_kwh",
    utility_standard_local_kwh: "utility_standard_usd_kwh",
    utility_lifeline_local_kwh: "utility_lifeline_usd_kwh",
    minigrid_tariff_local_kwh: "minigrid_tariff_usd_kwh",
    diesel_usd_l: "diesel_usd_l",
    petrol_usd_l: "petrol_usd_l",
    fx_per_usd: "fx_per_usd",
    fx0: "fx_per_usd",
    utility_standard_usd_kwh: "utility_standard_usd_kwh",
    utility_lifeline_usd_kwh: "utility_lifeline_usd_kwh",
    minigrid_tariff_usd_kwh: "minigrid_tariff_usd_kwh",
    tariff_cap_usd_kwh: "tariff_cap_usd_kwh",
    "block6.diesel_usd_l": "block6.diesel_usd_l",
    "block9.public_tariff_usd_kwh": "block9.public_tariff_usd_kwh",
    public_tariff_usd_kwh: "block9.public_tariff_usd_kwh",
    "offer.public_billing.tariff_usd_kwh": "block9.public_tariff_usd_kwh",
    "offer.public_billing.tariff_local_kwh": "block9.public_tariff_usd_kwh",
  } as Record<string, string>)[k] ?? null;
}

export function benchmarkPriceKey(key: string): string | null {
  return key === "cap" ? "cap" : priceKey(key);
}
