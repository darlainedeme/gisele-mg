// Demand's Households by type: block 3's stored households summed by type, from GET
// /api/runs/{id}/households/by-type (`gisele.api.household_types`). One request per run, bundle and
// year, shared by the tab and its narrative sentence. No household appears in it, only each type's
// count, connected households, kWh and the RAMP tier's appliances, and a type of fewer than 3
// households comes with no connected households or kWh.

import { useEffect, useState } from "react";
import { api } from "./api";
import { fmt } from "./components/Num";
import type { Values } from "./narrative";

export type Appliance = { appliance: string; units: number; rated_w: number; note?: string };

export type HouseholdType = {
  type: string;
  power_w: number;
  households: number;
  // Fewer than 3 households, or held back with such a type (the guard), so no figures
  few_households: boolean;
  connected: number | null;
  kwh_year: number | null;
  kwh_year_per_connected: number | null;
  kwh_year_by_year: number[] | null;
  ramp_tier: number;
  ramp_archetype: string | null;
  appliances: Appliance[];
  cooling_appliances: Appliance[];
};

export type HouseholdTypes = {
  status: "stored" | "unavailable";
  version: number;
  basis: string;
  rule?: string;
  source?: string;
  bundle?: string;
  // the stored draw the summary sums (the bundle's median) and how many the run holds
  draw?: number;
  draws?: number;
  year?: number;
  years?: number;
  cooling_regime?: string | null;
  cooling_months?: boolean;
  types?: HouseholdType[];
  totals?: { households: number; few_households: boolean; connected: number | null; kwh_year: number | null };
};

/** Fewer households than this in a type and it shows no figures. */
export const FEW = 3;

const pending = new Map<string, Promise<HouseholdTypes>>();

export function loadHouseholdTypes(runId: string, bundle: string, year: number): Promise<HouseholdTypes> {
  const key = `${runId}/${bundle}/${year}`;
  let p = pending.get(key);
  if (!p) {
    p = api.householdsByType(runId, bundle, year);
    // a failure is not kept, so the tab can ask again
    p.catch(() => pending.delete(key));
    pending.set(key, p);
  }
  return p;
}

export type TypesState = { data: HouseholdTypes } | { error: string } | null;

/** The run's households by type for `year`, null while it is read or for no run. */
export function useHouseholdTypes(runId: string | null, bundle: string, year: number, retry = 0): TypesState {
  const [state, setState] = useState<{ key: string; got: TypesState } | null>(null);
  const key = `${runId}/${bundle}/${year}/${retry}`;
  useEffect(() => {
    if (!runId) return;
    let live = true;
    loadHouseholdTypes(runId, bundle, year).then(
      (data) => live && setState({ key, got: { data } }),
      (e: unknown) => live && setState({ key, got: { error: e instanceof Error ? e.message : String(e) } }),
    );
    return () => {
      live = false;
    };
  }, [runId, bundle, year, key]);
  return state?.key === key ? state.got : null;
}

/** A type's kWh a month for each connected household, or null where it shows none. */
export function kwhMonth(t: HouseholdType): number | null {
  return t.few_households || t.kwh_year_per_connected === null ? null : t.kwh_year_per_connected / 12;
}

const plural = (name: string, n: number) => (n === 1 ? name : /(s|sh|ch|x)$/.test(name) ? `${name}es` : `${name}s`);

/** One appliance, short: "light bulbs 3 × 20 W", "radio 10 W", "iron 1000 W (weekends)". */
export function applianceText(a: Appliance): string {
  const w = `${fmt(a.rated_w, 0)} W`;
  return `${plural(a.appliance, a.units)} ${a.units === 1 ? w : `${a.units} × ${w}`}${a.note ? ` (${a.note})` : ""}`;
}

/** Why a type shows no figures: its own few households, or held back with a smaller type. */
export function blankWhy(t: HouseholdType): string | null {
  if (!t.few_households) return null;
  return t.households < FEW ? `Not shown: fewer than ${FEW} households` : `Not shown, so the smaller type's can't be worked out from the total`;
}

/** The narrative's figures (Demand, Households by type): how many types, and the lowest and
 * highest use a month of the types that show it. */
export function typesValues(d: HouseholdTypes | null): Values {
  const types = d?.status === "stored" ? (d.types ?? []) : [];
  const shown = types.filter((t) => kwhMonth(t) !== null);
  const low = shown[0];
  const high = shown[shown.length - 1];
  const month = (t: HouseholdType | undefined) => (t ? fmt(kwhMonth(t) as number, 1) : null);
  return {
    n_types: types.length ? String(types.length) : null,
    low_type: low ? low.type : null,
    low_kwh_month: month(low),
    high_type: high && high !== low ? high.type : null,
    high_kwh_month: high && high !== low ? month(high) : null,
  };
}
