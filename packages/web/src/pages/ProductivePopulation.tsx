import type { Rec } from "./common";
import { BarChart, LineChart } from "../charts/kit";
import { useEffect, useState } from "react";
import { api } from "../api";
import { pollProductive, type PollClock } from "../productivePoll";

const ENTREPRENEURS = "Household entrepreneurs";
export const ENERGY_WAITING = "Productive energy by year shows here once the study has saved it.";

export interface StoredState {
  record: Rec | null;
  message: string | null;
  // the message comes with Try again: an error, or a minute without the saved results
  retry: boolean;
}

export type StoredProductive = StoredState & { again: () => void };

const WAITING: StoredState = { record: null, message: ENERGY_WAITING, retry: false };

/** Asks for the run's saved productive-use results until they are ready, asking again while the
 * study has not saved them ("pending"), and stops after a minute with a message and Try again.
 * Returns the stop function. */
export function watchStored(runId: string, set: (s: StoredState) => void, clock?: PollClock): () => void {
  set(WAITING);
  return pollProductive(
    () => api.productiveStored(runId),
    (r) => set(r.status === "ready"
      ? { record: r, message: null, retry: false }
      : { record: null, message: String(r.message ?? ENERGY_WAITING), retry: false }),
    (message) => set({ record: null, message, retry: true }),
    clock,
  );
}

/** The saved results of a run with productive users from population; nothing is asked for
 * another run (`runId` null). */
export function useStoredProductive(runId: string | null): StoredProductive {
  const [state, setState] = useState<StoredState>(WAITING);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => (runId ? watchStored(runId, setState) : undefined), [runId, attempt]);
  return { ...state, again: () => setAttempt((n) => n + 1) };
}

export function ProductiveEnergy({ stored }: { stored: StoredProductive }) {
  const record = stored.record;
  if (!record) {
    return <p className="note" role="status">{stored.message ?? ENERGY_WAITING}
      {stored.retry && <> <button onClick={stored.again}>Try again</button></>}</p>;
  }
  const years = Object.entries(record.by_year as Record<string, Rec>).sort(([a], [b]) => Number(a) - Number(b));
  const classes = [
    ["found", "Found businesses", "--oi-blue"], ["candidates", "Placed businesses", "--oi-green"],
    ["household_entrepreneurs", ENTREPRENEURS, "--oi-purple"], ["appliance_finance", "Extra use from financed appliances", "--oi-grey"],
  ];
  return <BarChart title="Productive energy by year" categories={years.map(([y]) => y)}
    series={classes.filter(([key]) => key !== "appliance_finance" || years.some(([, r]) => key in (r.kwh_by_class as Rec)))
      .map(([key, label, color]) => ({ label, color, values: years.map(([, r]) => Number((r.kwh_by_class as Rec)[key] ?? 0) / 1000) }))}
    unit="MWh" stacked vertical digits={2} />;
}

export function ProductiveYears({ years }: { years: Rec[] }) {
  const entrepreneurs = years.map((y) => Number((y.new_entrepreneurs as Rec)?.p50 ?? 0));
  return <BarChart title="Active productive users by year" categories={years.map((y) => String(y.year))}
    series={[
      { label: "Found and placed businesses", color: "--oi-blue", values: years.map((y, i) => Number((y.users as Rec)?.p50 ?? 0) - entrepreneurs[i]) },
      { label: ENTREPRENEURS, color: "--oi-purple", values: entrepreneurs },
    ]} unit="users" stacked vertical digits={0} />;
}

export function ProductiveDay({ total, entrepreneurs }: { total: number[]; entrepreneurs: number[] }) {
  return <LineChart title="The site's day, year 5, with household entrepreneurs shown separately"
    x={total.map((_, h) => `${String(h).padStart(2, "0")}:00`)}
    series={[
      { label: "Other customers", color: "--oi-blue", values: total.map((v, h) => Math.max(0, v - (entrepreneurs[h] ?? 0))) },
      { label: ENTREPRENEURS, color: "--oi-purple", values: entrepreneurs },
    ]} unit="kW" area digits={2} />;
}

// low, central and high, as the parameter holds them
function range(r: Rec): string {
  return `low ${String(r.low)}, central ${String(r.central)}, high ${String(r.high)}`;
}

/** The population envelope is a sourced proxy, with three different evidence denominators.
 * The reference range is the parameter's sourced default, as the run saved it, and the
 * entered range the run's own values where the user edited them. */
export function ProductivePopulation({ data, record: saved }: { data: Rec | null | undefined; record?: Rec | null }) {
  const params = data?.parameters as Rec | undefined;
  const enabled = (params?.population_productive as Rec | undefined)?.value === true;
  const record = saved ?? (data?.population_productive as Rec | undefined);
  if (!enabled && !record) return null;
  const parameter = params?.productive_users_per_100_households as Rec | undefined;
  const rate = record?.rate ?? (params?.productive_users_rate as Rec | undefined)?.value;
  const rates = record?.rates as Rec | undefined;
  const reference = record?.reference_rates as Rec | undefined;
  const edited = [record?.tag, parameter?.tag].some((tag) => tag === "user" || tag === "measured");
  return <p className="note" data-testid="productive-population-basis">
    Productive users include the businesses found and household entrepreneurs, within one total.
    {rate !== undefined ? ` This run uses ${String(rate)} per 100 households.` : " This run uses the population-based household share in Assumptions."}
    {reference ? ` Reference range: ${range(reference)} per 100 households (proxy).` : ""}
    {edited && rates ? ` Entered range: ${range(rates)} per 100 households; the edited source and tag are recorded in Assumptions.` : ""}
    {" "}Sources: Tanzania Building Census 2022 (NBS and OCGS, March 2024, tables 2.4 and 2.5; buildings used as a household proxy),
    Come Zebra et al. 2026 (sections 2.1 and 2.2), and AMDA 2024 (p. 61; commercial users per household).
    {" "}The same at every settlement size: no study gives a share by size. Count the businesses on the field visit.
  </p>;
}
