import { describe, expect, it, vi } from "vitest";
import { ApiError } from "./api";

// api.ts reads the window's address when it loads; the poll needs only its error class
vi.mock("./api", () => {
  class ApiError extends Error {
    status: number;
    constructor(status: number, detail: unknown) {
      super(String(detail));
      this.status = status;
    }
  }
  return { ApiError, api: {} };
});
import { GAVE_UP, POLL_MS, WAIT_MS, pollProductive, type PollClock } from "./productivePoll";

// a clock the test moves: each timer runs when the test ticks past it
function fakeClock(): PollClock & { tick: () => Promise<void>; at: () => number } {
  let now = 0;
  let next: (() => void) | null = null;
  return {
    setTimer: (fn, ms) => {
      next = () => {
        now += ms;
        fn();
      };
      return 1;
    },
    clearTimer: () => {
      next = null;
    },
    now: () => now,
    at: () => now,
    tick: async () => {
      await new Promise((r) => setTimeout(r, 0));
      const run = next;
      next = null;
      run?.();
      await new Promise((r) => setTimeout(r, 0));
    },
  };
}

describe("the productive page's bounded poll", () => {
  it("asks again on computing, pending and 409, then hands over the answer", async () => {
    const answers: (Record<string, unknown> | Error)[] = [
      { status: "computing" }, { status: "pending" }, new ApiError(409, "waiting for blocks 2 and 4"), { status: "ready", n: 1 },
    ];
    const ask = vi.fn(() => {
      const a = answers.shift()!;
      return a instanceof Error ? Promise.reject(a) : Promise.resolve(a);
    });
    const done = vi.fn();
    const failed = vi.fn();
    const clock = fakeClock();
    pollProductive(ask, done, failed, clock);
    for (let i = 0; i < 4; i++) await clock.tick();
    expect(ask).toHaveBeenCalledTimes(4);
    expect(done).toHaveBeenCalledWith({ status: "ready", n: 1 });
    expect(failed).not.toHaveBeenCalled();
  });

  it("stops after about a minute with a message, and asks no more", async () => {
    const ask = vi.fn(() => Promise.resolve({ status: "computing" }));
    const done = vi.fn();
    const failed = vi.fn();
    const clock = fakeClock();
    pollProductive(ask, done, failed, clock);
    for (let i = 0; i < 80; i++) await clock.tick();
    expect(failed).toHaveBeenCalledWith(GAVE_UP);
    expect(failed).toHaveBeenCalledTimes(1);
    // the first ask, then one a second up to the minute
    expect(ask).toHaveBeenCalledTimes(WAIT_MS / POLL_MS + 1);
    expect(clock.at()).toBeLessThanOrEqual(WAIT_MS);
    expect(done).not.toHaveBeenCalled();
  });

  it("hands an error to the page at once, and stops when the page leaves", async () => {
    const failed = vi.fn();
    const clock = fakeClock();
    pollProductive(() => Promise.reject(new ApiError(500, "boom")), vi.fn(), failed, clock);
    await clock.tick();
    expect(failed).toHaveBeenCalledTimes(1);
    const ask = vi.fn(() => Promise.resolve({ status: "pending" }));
    const stop = pollProductive(ask, vi.fn(), failed, clock);
    await clock.tick();
    stop();
    for (let i = 0; i < 5; i++) await clock.tick();
    expect(ask).toHaveBeenCalledTimes(2);
  });
});
