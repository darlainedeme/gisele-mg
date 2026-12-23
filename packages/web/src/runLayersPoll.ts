// When a run's map layers are asked for: a run's rasters are drawn by a background pass beside its
// steps, so a page opened while the run computes is answered "not stored yet", and asked once it
// stayed empty until it was opened again. The layers are asked for until they are there: again
// while the server says the pass is at work, again each time a step of the run finishes or the run
// ends, and not at all while the tab is hidden (as the run's own poll, `study.pollRun`: a tab left
// open never keeps the server awake).
//
// Free of React and of the map, so a test drives its clock.

import { ApiError } from "./api";
import type { RunLayerManifest } from "./runLayers";
import { browserPollEnv, type PollEnv } from "./study";

/** The wait before asking again while the pass is at work: what the server expects, kept
 * between these. */
export const WORKING_MS = [2000, 10_000] as const;
/** The waits after an answer that promises nothing (not stored, or no answer at all), then no
 * more until a step of the run finishes or a page opens. */
export const IDLE_WAITS_MS = [5000, 15_000, 30_000];
/** While the run itself computes its pass may not have started: asked again this often. */
export const RUNNING_MS = 10_000;
/** The asks "computing" may cost once the run has ended: a pass waits up to ten minutes for
 * its rasters, and one that never ends is not asked for for ever. */
export const WORKING_ASKS = 120;

type Answer = { drawn: RunLayerManifest } | { working: number } | "none";

/** What the server's answer says: the layers, that they are being drawn and for how long, or
 * that it has none. */
export function readAnswer(body: unknown): Answer {
  const b = (body ?? {}) as Partial<RunLayerManifest> & { eta_s?: unknown };
  if (b.status === "computing") {
    const eta = typeof b.eta_s === "number" && Number.isFinite(b.eta_s) ? b.eta_s * 1000 : WORKING_MS[0];
    return { working: Math.min(Math.max(eta, WORKING_MS[0]), WORKING_MS[1]) };
  }
  if (b.status !== undefined || !Array.isArray(b.layers)) return "none";
  return { drawn: b as RunLayerManifest };
}

/** The layers a manifest lists, as one word, so an answer that adds none moves nothing. */
export function manifestKey(m: RunLayerManifest): string {
  const town = (m as { nearest_town?: unknown }).nearest_town;
  return [...m.layers.map((l) => `${l.id}|${l.url ?? ""}|${l.bytes ?? ""}`), town ? "town" : ""].join(";");
}

/** How a run's layers are: asked for, being drawn, drawn, not stored, or not answered. */
export type LayersState = "asking" | "working" | "drawn" | "none" | "lost";

export interface LayersPoll {
  /** A step of the run finished, the run ended, or a page opened: worth asking now. */
  nudge: () => void;
  /** The reader asked for them again. */
  again: () => void;
  stop: () => void;
}

/** Asks for a run's layers until they are there. `ask(again)` is one request, `again` after the
 * first, so a later one need not wait on the server for the pass; `running` says whether the run
 * still computes. */
export function pollLayers(
  ask: (again: boolean) => Promise<unknown>,
  running: () => boolean,
  onLayers: (m: RunLayerManifest) => void,
  env: PollEnv = browserPollEnv,
  onState: (s: LayersState) => void = () => {},
): LayersPoll {
  let stopped = false;
  let asking = false;
  let asks = 0;
  let idle = 0; // the answers in a row that promised nothing
  let worked = 0; // the "computing" answers since the run ended
  let timer: number | null = null;
  let waiting = false; // an ask is due but the tab is hidden
  let nudged = false; // a nudge came while an ask was on its way
  let gone = false; // the server has no such route or run
  let key: string | null = null; // the layers the page has
  let settled = false; // nothing is left to ask: drawn, and the run ended

  const later = (ms: number) => {
    if (timer !== null) env.clearTimer(timer);
    timer = env.setTimer(() => {
      timer = null;
      void tick();
    }, ms);
  };
  const tick = async () => {
    if (stopped || asking || gone || settled) return;
    if (env.hidden()) {
      waiting = true;
      return;
    }
    asking = true;
    nudged = false;
    // whether the run was still computing when asked: what it stores next may add a layer
    const live = running();
    let wait: number | null = null;
    try {
      const answer = readAnswer(await ask(asks++ > 0));
      if (stopped) return;
      if (answer === "none") wait = live ? RUNNING_MS : (IDLE_WAITS_MS[idle++] ?? null);
      else if ("working" in answer) {
        idle = 0;
        worked = live ? 0 : worked + 1;
        wait = worked < WORKING_ASKS ? answer.working : null;
      } else {
        idle = 0;
        const next = manifestKey(answer.drawn);
        if (next !== key) {
          key = next;
          onLayers(answer.drawn);
        }
        settled = !live;
      }
      // layers already drawn stay drawn, whatever a later answer says
      if (key !== null) onState("drawn");
      else onState(wait === null ? "none" : "working");
    } catch (e) {
      if (stopped) return;
      if (e instanceof ApiError && e.status === 404) gone = true;
      else wait = live ? RUNNING_MS : (IDLE_WAITS_MS[idle++] ?? null);
      if (key === null) onState(gone ? "none" : wait === null ? "lost" : "working");
    } finally {
      asking = false;
    }
    if (nudged && !settled) later(0);
    else if (wait !== null) later(wait);
  };
  const unsubscribe = env.onShown(() => {
    if (waiting && !stopped) {
      waiting = false;
      void tick();
    }
  });
  void tick();
  return {
    nudge: () => {
      if (stopped || gone || settled) return;
      idle = 0;
      // drawn while the run computes: asked once more when the run ends, not at every step
      if (key !== null && running()) return;
      if (asking) nudged = true;
      else later(0);
    },
    again: () => {
      gone = false;
      settled = false;
      idle = 0;
      if (key === null) onState("asking");
      if (asking) nudged = true;
      else later(0);
    },
    stop: () => {
      stopped = true;
      if (timer !== null) env.clearTimer(timer);
      unsubscribe();
    },
  };
}
