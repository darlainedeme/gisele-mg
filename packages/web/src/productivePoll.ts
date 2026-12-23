// The population plan's productive-use results are prepared in the background: the page asks again while the
// answer is "computing" (202), "pending" (the study has not stored them yet) or a 409 (blocks 2 and
// 4 not stored yet), and stops after WAIT_MS with a message and Try again, so a read that keeps
// failing or a run that stays running never leaves the page waiting for ever.
import { ApiError } from "./api";

export const POLL_MS = 1000;
export const WAIT_MS = 60_000;
export const GAVE_UP = "The productive-use results are taking longer than expected. Try again in a minute.";

export interface PollClock {
  setTimer: (fn: () => void, ms: number) => unknown;
  clearTimer: (id: unknown) => void;
  now: () => number;
}

const browserClock: PollClock = {
  setTimer: (fn, ms) => setTimeout(fn, ms),
  clearTimer: (id) => clearTimeout(id as ReturnType<typeof setTimeout>),
  now: () => Date.now(),
};

type Answer = Record<string, unknown>;

/** Asks until the answer is neither "computing" nor "pending" (nor a 409), then hands it to
 * `done`; an error, or WAIT_MS without an answer, goes to `failed`. Returns the stop function. */
export function pollProductive(
  ask: () => Promise<Answer>,
  done: (answer: Answer) => void,
  failed: (message: string) => void,
  clock: PollClock = browserClock,
): () => void {
  let stop = false;
  let timer: unknown;
  const started = clock.now();
  const again = () => {
    if (clock.now() - started + POLL_MS > WAIT_MS) {
      failed(GAVE_UP);
      return;
    }
    timer = clock.setTimer(tick, POLL_MS);
  };
  const tick = () => {
    void ask()
      .then((r) => {
        if (stop) return;
        if (r.status === "computing" || r.status === "pending") again();
        else done(r);
      })
      .catch((e: unknown) => {
        if (stop) return;
        if (e instanceof ApiError && e.status === 409) again();
        else failed(e instanceof Error ? e.message : String(e));
      });
  };
  tick();
  return () => {
    stop = true;
    clock.clearTimer(timer);
  };
}
