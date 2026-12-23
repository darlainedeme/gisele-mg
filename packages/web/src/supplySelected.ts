// Supply's figures as the server selects them. `GET /api/runs/{id}/supply/selected?lens=` answers
// the sizing the page shows, the detailed sizing once it is ready for the lens, else block 6's,
// else the quick one, with a `supply` member naming the engine (preview or detailed), the stored
// file read and the state, and the week split by customer class where the sizing carries one. The
// run's own answer says the same choice per lens (`supply[lens]`), so the page asks again only when
// it changes.
//
// The page keeps every figure from one sizing: Costs and the Business model read the study's
// own swap of the detailed sizing (study.ts), so Supply takes the selected answer only where it
// names the sizing the study shows. Where they differ, for the poll between the server's switch
// and the page's, the page shows the study's sizing as before and reads the server's again on
// its next answer.

import type { SupplySelected } from "./api";
import { splitBranch } from "./lens";

export type SupplyChoice = Pick<SupplySelected, "engine" | "state"> & { source: string | null };
export type Selected = Record<string, unknown> & { supply: SupplySelected };

/** The key a lens's selection is fetched under: it changes when the selected sizing or its
 * state does, and only then. Null while no sizing is ready to serve. */
export function selectedKey(runId: string | null, lens: string, choice: SupplyChoice | undefined): string | null {
  return runId && choice?.source ? `${runId}/${lens}/${choice.source}/${choice.state}` : null;
}

/** The step the page's figures come from: the detailed sizing swapped in, block 6's full
 * sizing, or the quick one on the meters alone. */
export function shownStep(swapped: boolean, isPreview: boolean): "block6_mgpy" | "block6" | "block6_preview" {
  return isPreview ? "block6_preview" : swapped ? "block6_mgpy" : "block6";
}

/** The selected answer where it names the step the page shows, else null. */
export function agreeing(sel: Selected | null | undefined, step: string): Selected | null {
  return sel && typeof sel.supply?.source === "string" && splitBranch(sel.supply.source)[0] === step ? sel : null;
}

/** What the figures on screen are, in the page's own words (no engine named): a first estimate
 * while the final sizing is still to come, the final sizing year by year, or block 6's sizing of
 * the year of largest demand where no final sizing comes (it failed, or the run sizes with the
 * quick engine only). Null without the server's word. */
export type SizingKind = "first" | "steps" | "once";

export function sizingKind(sel: Selected | null): SizingKind | null {
  if (!sel) return null;
  const { engine, state } = sel.supply;
  if (engine === "detailed") return "steps";
  if (splitBranch(sel.supply.source)[0] === "block6_preview") return "first";
  return state === "pending" || state === "running" ? "first" : "once";
}
