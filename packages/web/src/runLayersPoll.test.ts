// A run's map layers are asked for until they are there (a run opened while it computed showed no
// raster until it was opened again).

import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({
  api: {},
  apiHost: "test",
  apiUrl: (p: string) => p,
  ApiError: class extends Error {
    constructor(public status: number, public detail: unknown) {
      super(String(detail));
    }
  },
}));

import { ApiError } from "./api";
import { archiveUrl, rasterSpec, type RunLayer } from "./runLayers";
import { IDLE_WAITS_MS, RUNNING_MS, WORKING_ASKS, WORKING_MS, manifestKey, pollLayers, readAnswer } from "./runLayersPoll";
import type { PollEnv } from "./study";
import { runProgress } from "./useRunLayers";
import type { RunStatus } from "./types";

function fakeEnv() {
  let now = 0;
  let hidden = false;
  let next = 1;
  const timers = new Map<number, { at: number; fn: () => void }>();
  const shown: (() => void)[] = [];
  const flush = async () => {
    for (let i = 0; i < 20; i++) await Promise.resolve();
  };
  const env: PollEnv = {
    hidden: () => hidden,
    onShown: (fn) => {
      shown.push(fn);
      return () => void shown.splice(shown.indexOf(fn), 1);
    },
    setTimer: (fn, ms) => {
      timers.set(next, { at: now + ms, fn });
      return next++;
    },
    clearTimer: (id) => void timers.delete(id),
    now: () => now,
  };
  return {
    env,
    timers,
    flush,
    hide: () => (hidden = true),
    show: async () => {
      hidden = false;
      [...shown].forEach((f) => f());
      await flush();
    },
    // every timer due within `ms`, in order, each ask's answer read before the next
    advance: async (ms: number) => {
      await flush();
      const end = now + ms;
      for (;;) {
        const due = [...timers].filter(([, t]) => t.at <= end).sort((a, b) => a[1].at - b[1].at)[0];
        if (!due) break;
        now = due[1].at;
        timers.delete(due[0]);
        due[1].fn();
        await flush();
      }
      now = end;
      await flush();
    },
  };
}

const layer = (id: string, bytes = 10): RunLayer => ({ id, title: id, theme: "t", pages: [], kind: "raster", url: `/api/runs/r/tiles/${id}.pmtiles`, bytes });
const drawn = (...ids: string[]) => ({ version: 1, layers: ids.map((id) => layer(id)) });
const NONE = { version: 1, status: "unavailable", layers: [] };
const working = (eta_s: number) => ({ status: "computing", part: "tiles", eta_s });

describe("what the server's answer says", () => {
  it("reads the layers, the wait, or that there are none", () => {
    expect(readAnswer(drawn("a"))).toEqual({ drawn: drawn("a") });
    expect(readAnswer(working(1))).toEqual({ working: WORKING_MS[0] });
    expect(readAnswer(working(300))).toEqual({ working: WORKING_MS[1] });
    for (const x of [NONE, null, {}, { layers: "no" }]) expect(readAnswer(x)).toBe("none");
  });
});

describe("a run's layers", () => {
  it("come in on a run that had none when it was opened", async () => {
    const f = fakeEnv();
    const answers: unknown[] = [NONE, working(5), working(5), drawn("sun")];
    const ask = vi.fn(async () => answers.shift());
    const got = vi.fn();
    pollLayers(ask, () => true, got, f.env);
    await f.flush();
    expect(got).not.toHaveBeenCalled();
    await f.advance(RUNNING_MS + 2 * WORKING_MS[1]);
    expect(got).toHaveBeenCalledWith(drawn("sun"));
    // the first ask may wait on the server for the pass; the later ones do not
    expect(ask.mock.calls.map((c) => (c as unknown[])[0])).toEqual([false, true, true, true]);
  });

  it("are asked for as soon as a step of the run finishes", async () => {
    const f = fakeEnv();
    let body: unknown = NONE;
    const got = vi.fn();
    const poll = pollLayers(async () => body, () => true, got, f.env);
    await f.flush();
    body = drawn("sun");
    poll.nudge();
    await f.advance(0);
    expect(got).toHaveBeenCalledTimes(1);
  });

  it("are asked for again where a step finishes while an ask is on its way", async () => {
    const f = fakeEnv();
    let answer: (x: unknown) => void = () => {};
    const ask = vi.fn(() => new Promise<unknown>((done) => (answer = done)));
    const poll = pollLayers(ask, () => true, () => {}, f.env);
    poll.nudge();
    answer(NONE);
    await f.flush();
    await f.advance(0);
    expect(ask).toHaveBeenCalledTimes(2);
  });

  it("drawn while the run computes are asked for once more when it ends, and never after", async () => {
    const f = fakeEnv();
    let live = true;
    const answers: unknown[] = [drawn("sun"), drawn("sun", "wind")];
    const ask = vi.fn(async () => answers.shift());
    const got = vi.fn();
    const poll = pollLayers(ask, () => live, got, f.env);
    await f.flush();
    poll.nudge();
    poll.nudge();
    await f.advance(60_000);
    expect(ask).toHaveBeenCalledTimes(1);
    live = false;
    poll.nudge();
    await f.advance(60_000);
    expect(ask).toHaveBeenCalledTimes(2);
    expect(got).toHaveBeenLastCalledWith(drawn("sun", "wind"));
    poll.nudge();
    await f.advance(600_000);
    expect(ask).toHaveBeenCalledTimes(2);
  });

  it("of a finished run are asked for once, and the same layers move nothing", async () => {
    const f = fakeEnv();
    const ask = vi.fn(async () => drawn("sun"));
    const got = vi.fn();
    const poll = pollLayers(ask, () => false, got, f.env);
    await f.flush();
    poll.nudge();
    await f.advance(600_000);
    expect(ask).toHaveBeenCalledTimes(1);
    expect(got).toHaveBeenCalledTimes(1);
    expect(manifestKey(drawn("a"))).not.toBe(manifestKey({ layers: [layer("a", 11)] }));
  });

  it("a finished run never stored are asked for a few times, then left until something moves", async () => {
    const f = fakeEnv();
    const ask = vi.fn(async () => NONE);
    const poll = pollLayers(ask, () => false, () => {}, f.env);
    await f.advance(3600_000);
    expect(ask).toHaveBeenCalledTimes(1 + IDLE_WAITS_MS.length);
    poll.nudge();
    await f.advance(3600_000);
    expect(ask).toHaveBeenCalledTimes(2 * (1 + IDLE_WAITS_MS.length));
  });

  it("a pass that never ends is not asked about for ever", async () => {
    const f = fakeEnv();
    const ask = vi.fn(async () => working(5));
    pollLayers(ask, () => false, () => {}, f.env);
    await f.advance(24 * 3600_000);
    expect(ask).toHaveBeenCalledTimes(WORKING_ASKS);
  });

  it("are not asked for while the tab is hidden, and are when it is shown", async () => {
    const f = fakeEnv();
    const ask = vi.fn(async () => NONE);
    pollLayers(ask, () => true, () => {}, f.env);
    await f.flush();
    f.hide();
    await f.advance(8 * 3600_000);
    expect(ask).toHaveBeenCalledTimes(1);
    await f.show();
    expect(ask).toHaveBeenCalledTimes(2);
  });

  it("no answer is asked again, a server with no such route is not", async () => {
    const f = fakeEnv();
    const lost = vi.fn(async () => {
      throw new Error("no answer");
    });
    pollLayers(lost, () => true, () => {}, f.env);
    await f.advance(3 * RUNNING_MS);
    expect(lost).toHaveBeenCalledTimes(4);
    const old = vi.fn(async () => {
      throw new ApiError(404, "Not Found");
    });
    const poll = pollLayers(old, () => true, () => {}, f.env);
    await f.flush();
    poll.nudge();
    await f.advance(600_000);
    expect(old).toHaveBeenCalledTimes(1);
  });

  it("stop being asked for when the page closes", async () => {
    const f = fakeEnv();
    const ask = vi.fn(async () => NONE);
    const poll = pollLayers(ask, () => true, () => {}, f.env);
    await f.flush();
    poll.stop();
    poll.nudge();
    await f.advance(600_000);
    expect(ask).toHaveBeenCalledTimes(1);
  });
});

describe("where a run has got to", () => {
  const status = (run_id: string, s: string, ...blocks: string[]) =>
    ({ run: { run_id, status: s }, blocks: blocks.map((b, i) => ({ block: `b${i}`, status: b })) }) as unknown as RunStatus;
  it("changes with each step that finishes and when the run ends, and is only this run's", () => {
    expect(runProgress(status("r_1", "running", "done", "running"), "r_1")).toEqual({ running: true, progress: "running:1" });
    expect(runProgress(status("r_1", "running", "done", "done"), "r_1")).toEqual({ running: true, progress: "running:2" });
    expect(runProgress(status("r_1", "done", "done", "done"), "r_1")).toEqual({ running: false, progress: "done:2" });
    expect(runProgress(status("r_0", "done", "done"), "r_1")).toBeNull();
    expect(runProgress(null, "r_1")).toBeNull();
  });
});

describe("an archive's address", () => {
  it("carries its size, so one drawn again is read again", () => {
    expect(archiveUrl(layer("sun", 400))).toBe("/api/runs/r/tiles/sun.pmtiles?v=400");
    expect(rasterSpec(layer("sun", 400))?.url).toBe("/api/runs/r/tiles/sun.pmtiles?v=400");
    expect(archiveUrl({ ...layer("sun"), bytes: undefined })).toBe("/api/runs/r/tiles/sun.pmtiles");
    expect(archiveUrl({ ...layer("sun"), kind: "vector" })).toBeNull();
  });
});
