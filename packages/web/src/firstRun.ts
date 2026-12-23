// The first run of a study waits for a press. A place picked on the Site page fixes the site and
// starts nothing, so the reader can set what the first run uses before it starts. The Assumptions
// list reads a run, so before the first one the page offers these switches itself: each is the
// Assumptions row of the same key, held as a pending change like any other edit, and the first run
// takes every held change. Pure, so the card, the top bar and their tests share it.

import type { PendingChange } from "./pending";

/** A switch the Site page offers before the first run: an Assumptions row and the value it
 * takes when on. Off is the row's default, which the run uses when nothing is held. */
export interface FirstSwitch {
  key: string;
  value: unknown;
  // the value as the Assumptions list shows it
  shown: string;
  label: string;
  note: string;
}

export const FIRST_SWITCHES: FirstSwitch[] = [
  {
    key: "mgpy.sources",
    value: "held",
    shown: "held",
    label: "Hold wind, biomass and hydro in the detailed sizing",
    note: "The detailed sizing works out the PV, the battery and the generator, and keeps the other sources at the quick sizing's sizes. Left unticked, it works them all out together.",
  },
  {
    key: "ws05.asset_ageing_enabled",
    value: false,
    shown: "No",
    label: "Asset ageing off",
    note: "No PV fade and no battery replacement on its state of health. Left unticked, both are counted.",
  },
];

/** The pending change's id for a switch: the id the Assumptions list gives the same row, so an
 * edit there after the run replaces it and never doubles it. */
export function firstId(s: FirstSwitch): string {
  return `assumptions.${s.key}`;
}

/** A switch turned on, as a change held for the first run. */
export function firstChange(s: FirstSwitch): PendingChange {
  return {
    id: firstId(s),
    label: `${s.label} (${s.key}: ${String(s.value)})`,
    page: "settings",
    keys: [s.key],
    apply: (base) => ({ assumptions: { ...(base.assumptions ?? {}), [s.key]: s.value } }),
    value: s.value,
  };
}

/** Whether a first run can start here: the site's country is one the server holds data for. */
export function canRunHere(country: unknown, withData: readonly string[] | undefined): boolean {
  return typeof country === "string" && (withData ?? []).includes(country);
}
