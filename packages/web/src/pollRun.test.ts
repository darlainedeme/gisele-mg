// The run poll asks nothing while its tab is hidden and asks again the moment the tab is shown (a
// tab left open on a run kept asking all night).

import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { pollRun, type PollEnv } from "./study";
import type { RunStatus } from "./types";

function fakeEnv() {
  let now = 0;
  let id = 0;
  let hidden = false;
  const timers = new Map<number, { at: number; fn: () => void }>();
  const shown = new Set<() => void>();
  const env: PollEnv = {
    hidden: () => hidden,
    onShown: (fn) => {
      shown.add(fn);
      return () => shown.delete(fn);
    },
    setTimer: (fn, ms) => {
      timers.set(++id, { at: now + ms, fn });
      return id;
    },
    clearTimer: (t) => {
      timers.delete(t);
    },
    now: () => now,
  };
  return {
    env,
    timers,
    shown,
    hide: () => {
      hidden = true;
    },
    show: () => {
      hidden = false;
      for (const fn of [...shown]) fn();
    },
    // run every timer due within `ms`, in order, letting each tick's fetch settle
    advance: async (ms: number) => {
      const end = now + ms;
      for (;;) {
        const due = [...timers.entries()]
          .filter(([, t]) => t.at <= end)
          .sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        timers.delete(due[0]);
        now = due[1].at;
        due[1].fn();
        await flush();
      }
      now = end;
    },
  };
}

const flush = () => new Promise<void>((done) => setTimeout(done, 0));

function running(status = "running"): RunStatus {
  return { run: { run_id: "r_1", status, params: {} }, blocks: [] } as unknown as RunStatus;
}

describe("the run poll", () => {
  it("polls fast for ten seconds, then every two seconds, while the tab is shown", async () => {
    const f = fakeEnv();
    const fetch = vi.fn(async () => running());
    const stop = pollRun(fetch, () => true, () => {}, f.env);
    await flush();
    expect(fetch).toHaveBeenCalledTimes(1);
    await f.advance(10000);
    expect(fetch).toHaveBeenCalledTimes(21); // the first, then one every 500 ms
    await f.advance(10000);
    expect(fetch).toHaveBeenCalledTimes(26); // one every 2 s
    stop();
  });

  it("asks nothing while the tab is hidden, and asks at once when it is shown", async () => {
    const f = fakeEnv();
    const fetch = vi.fn(async () => running());
    const stop = pollRun(fetch, () => true, () => {}, f.env);
    await flush();
    f.hide();
    const before = fetch.mock.calls.length;
    await f.advance(8 * 3600 * 1000); // a night with the tab in the background
    // at most the one tick already due when it was hidden finds it hidden and waits
    expect(fetch.mock.calls.length).toBe(before);
    expect(f.timers.size).toBe(0);
    f.show();
    await flush();
    expect(fetch.mock.calls.length).toBe(before + 1);
    await f.advance(2000);
    expect(fetch.mock.calls.length).toBeGreaterThan(before + 1); // polling again
    stop();
  });

  it("a tab opened hidden waits for its first look", async () => {
    const f = fakeEnv();
    f.hide();
    const fetch = vi.fn(async () => running());
    const stop = pollRun(fetch, () => true, () => {}, f.env);
    await f.advance(60000);
    expect(fetch).not.toHaveBeenCalled();
    f.show();
    await flush();
    expect(fetch).toHaveBeenCalledTimes(1);
    stop();
  });

  it("stops when the run is done, and showing the tab then asks nothing", async () => {
    const f = fakeEnv();
    const fetch = vi.fn(async () => running("done"));
    const onStatus = vi.fn((s: RunStatus) => s.run.status !== "done");
    const stop = pollRun(fetch, onStatus, () => {}, f.env);
    await flush();
    await f.advance(60000);
    expect(fetch).toHaveBeenCalledTimes(1);
    f.hide();
    f.show();
    await flush();
    expect(fetch).toHaveBeenCalledTimes(1);
    stop();
  });

  it("counts failures in a row and keeps trying every two seconds", async () => {
    const f = fakeEnv();
    const fetch = vi.fn(async () => {
      throw new Error("no answer");
    });
    const misses: number[] = [];
    const stop = pollRun(fetch, () => true, (n) => misses.push(n), f.env);
    await flush();
    await f.advance(4000);
    expect(misses).toEqual([1, 2, 3]);
    stop();
  });

  it("stopping clears its timer and its listener", async () => {
    const f = fakeEnv();
    const fetch = vi.fn(async () => running());
    const stop = pollRun(fetch, () => true, () => {}, f.env);
    await flush();
    stop();
    expect(f.timers.size).toBe(0);
    expect(f.shown.size).toBe(0);
    await f.advance(60000);
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
