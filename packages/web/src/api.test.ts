// The client's guard: a polling GET whose answer has not started in 8 s is sent again, up to 3 more
// times after 0.5, 1 and 2 s, each retry logged, since Modal's web layer holds about one request in
// 250 for over two minutes; a GET slow by design waits longer and is not sent again at once; a POST
// is sent once.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

type Pending = { resolve: (r: Response) => void; reject: (e: Error) => void; signal: AbortSignal | undefined };

const calls: Pending[] = [];

beforeEach(() => {
  vi.useFakeTimers();
  vi.spyOn(console, "warn").mockImplementation(() => {});
  vi.stubGlobal("window", {
    setTimeout,
    clearTimeout,
    location: { origin: "http://gisele.test", href: "http://gisele.test/" },
  });
  calls.length = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((resolve, reject) => {
          const signal = init?.signal ?? undefined;
          signal?.addEventListener("abort", () =>
            reject(new DOMException("aborted", "AbortError")),
          );
          calls.push({ resolve, reject, signal });
        }),
    ),
  );
  vi.resetModules();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

it("refuses tour writes before fetch, including a run and a direct site edit", async () => {
  const { api } = await import("./api");
  const { setTourReadOnly } = await import("./tour/state");
  setTourReadOnly(true);
  try {
    await expect(api.startRun("s_reference", {})).rejects.toThrow(/read-only/);
    await expect(api.renameSite("s_reference", "changed")).rejects.toThrow(/read-only/);
    await expect(api.productiveV2("r_reference", { pins: [], overrides: {} })).rejects.toThrow(/read-only/);
    expect(calls).toEqual([]);
    expect(fetch).not.toHaveBeenCalled();
  } finally { setTourReadOnly(false); }
});

it("reads Supply's selected figures at their own address, and block 6 as its stored step", async () => {
  const { api } = await import("./api");
  void api.supplySelected("r_1", "investor").catch(() => {});
  void api.block("r_1", "block6").catch(() => {});
  const urls = vi.mocked(fetch).mock.calls.map(([url]) => String(url));
  expect(urls).toEqual([
    expect.stringMatching(/\/api\/runs\/r_1\/supply\/selected\?lens=investor$/),
    expect.stringMatching(/\/api\/runs\/r_1\/blocks\/block6$/),
  ]);
});

describe("a GET Modal holds", () => {
  it("is sent again 0.5 s after 8 s with no answer, and the second answer is used", async () => {
    const { api, FIRST_BYTE_MS, BACKOFF_MS, retryLog } = await import("./api");
    const got = api.run("r_1");
    await vi.advanceTimersByTimeAsync(FIRST_BYTE_MS - 1);
    expect(calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1); // the first aborted, the pause begins
    await vi.advanceTimersByTimeAsync(BACKOFF_MS[0] - 1);
    expect(calls).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(calls).toHaveLength(2); // sent again after 0.5 s
    calls[1].resolve(ok({ run: { run_id: "r_1", status: "running" }, blocks: [] }));
    await expect(got).resolves.toMatchObject({ run: { run_id: "r_1" } });
    expect(retryLog).toHaveLength(1);
    expect(retryLog[0]).toMatchObject({ method: "GET", endpoint: "/api/runs/r_1", attempt: 1, waitMs: 500 });
    expect(retryLog[0].at).toMatch(/^\d{4}-\d\d-\d\dT/);
  });

  it("hangs four times: sent again after 0.5, 1 and 2 s, then gives up", async () => {
    const { api, FIRST_BYTE_MS, BACKOFF_MS, GET_RETRIES, retryLog } = await import("./api");
    const got = api.block("r_1", "block7@planner");
    const seen = expect(got).rejects.toThrow(/no answer in 8 s, 4 times/);
    const sentAt: number[] = [];
    let t = 0;
    while (t < FIRST_BYTE_MS * 4 + 3500 + 10) {
      if (calls.length > sentAt.length) sentAt.push(t);
      await vi.advanceTimersByTimeAsync(10);
      t += 10;
    }
    await seen;
    expect(calls).toHaveLength(GET_RETRIES + 1);
    // each attempt starts 8 s after the last one did plus its pause
    const gaps = sentAt.slice(1).map((x, i) => x - sentAt[i] - FIRST_BYTE_MS);
    expect(gaps).toEqual(BACKOFF_MS);
    expect(retryLog.map((e) => e.waitMs)).toEqual(BACKOFF_MS);
    expect(retryLog.every((e) => e.endpoint === "/api/runs/r_1/blocks/block7@planner")).toBe(true);
    expect(console.warn).toHaveBeenCalledTimes(3);
    for (const entry of retryLog) {
      expect(console.warn).toHaveBeenCalledWith(expect.stringContaining(`retry ${entry.at} GET ${entry.endpoint}`));
      expect(entry.at).toMatch(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/);
    }
  });

  it("is never cut once its answer has started", async () => {
    const { api, FIRST_BYTE_MS } = await import("./api");
    const got = api.run("r_1");
    let finish!: () => void;
    calls[0].resolve(new Response(new ReadableStream({
      start(controller) {
        finish = () => {
          controller.enqueue(new TextEncoder().encode(JSON.stringify({ run: { status: "done" } })));
          controller.close();
        };
      },
    })));
    await vi.advanceTimersByTimeAsync(FIRST_BYTE_MS * 2);
    expect(calls[0].signal?.aborted).toBe(false);
    finish();
    await expect(got).resolves.toMatchObject({ run: { status: "done" } });
    expect(calls).toHaveLength(1);
  });

  it("retries network failures with the same bounded backoffs as http_retry", async () => {
    const { api, retryLog } = await import("./api");
    const got = api.run("r_1");
    const seen = expect(got).rejects.toThrow("Failed to fetch");
    for (const [i, wait] of [500, 1000, 2000].entries()) {
      calls[i].reject(new TypeError("Failed to fetch"));
      await vi.advanceTimersByTimeAsync(wait - 1);
      expect(calls).toHaveLength(i + 1);
      await vi.advanceTimersByTimeAsync(1);
    }
    calls[3].reject(new TypeError("Failed to fetch"));
    await seen;
    expect(calls).toHaveLength(4);
    expect(retryLog).toHaveLength(3);
    expect(console.warn).toHaveBeenCalledTimes(3);
  });

  it.each([400, 403, 404, 422, 500, 503])("does not retry an HTTP %s response", async (status) => {
    const { api, retryLog } = await import("./api");
    const got = api.run("r_1");
    const seen = expect(got).rejects.toMatchObject({ status, detail: "refused" });
    calls[0].resolve(new Response(JSON.stringify({ detail: "refused" }), { status }));
    await seen;
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
    expect(retryLog).toEqual([]);
  });
});

describe("a GET slow by design", () => {
  it("waits 30 s for the history and is not sent again", async () => {
    const { api, retryLog } = await import("./api");
    const got = api.history("r_1");
    const seen = expect(got).rejects.toThrow(/no answer in 30 s/);
    await vi.advanceTimersByTimeAsync(29999);
    expect(calls).toHaveLength(1);
    expect(calls[0].signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await seen;
    expect(calls[0].signal?.aborted).toBe(true);
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
    expect(retryLog).toEqual([]);
  });

  it.each(["html", "pdf"] as const)("gives report %s exactly 60 s and no quick retry", async (format) => {
    const { api, retryLog } = await import("./api");
    const got = api.report("r_1", format, "planner", true);
    const seen = expect(got).rejects.toThrow(/no answer in 60 s/);
    await vi.advanceTimersByTimeAsync(59999);
    expect(calls).toHaveLength(1);
    expect(calls[0].signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await seen;
    expect(calls[0].signal?.aborted).toBe(true);
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
    expect(retryLog).toEqual([]);
    expect(console.warn).not.toHaveBeenCalled();
  });

  it.each(["html", "pdf"] as const)("returns report %s bytes unchanged after a slow answer", async (format) => {
    const { api } = await import("./api");
    const got = api.report("r_1", format, "investor");
    await vi.advanceTimersByTimeAsync(45000);
    const body = format === "html" ? "<!doctype html><p>report</p>" : "%PDF-1.7\nreport";
    const type = format === "html" ? "text/html" : "application/pdf";
    calls[0].resolve(new Response(body, { headers: { "Content-Type": type } }));
    const blob = await got;
    expect(await blob.text()).toBe(body);
    expect(blob.type).toBe(type);
    expect(vi.mocked(fetch).mock.calls[0][0]).toBe(`/api/runs/r_1/report.${format}?lens=investor`);
    expect(vi.getTimerCount()).toBe(0);
  });

  it.each(["html", "pdf"] as const)("does not retry a report %s network failure", async (format) => {
    const { api, retryLog } = await import("./api");
    const got = api.report("r_1", format, "planner");
    const seen = expect(got).rejects.toThrow("Failed to fetch");
    calls[0].reject(new TypeError("Failed to fetch"));
    await seen;
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
    expect(retryLog).toEqual([]);
  });

  it.each(["html", "pdf"] as const)("bounds the whole report %s request even after headers arrive", async (format) => {
    const { api, retryLog } = await import("./api");
    const got = api.report("r_1", format, "planner");
    const seen = expect(got).rejects.toThrow(/no answer in 60 s/);
    calls[0].resolve(new Response(new ReadableStream({
      start(controller) {
        calls[0].signal?.addEventListener("abort", () =>
          controller.error(new DOMException("aborted", "AbortError")),
        );
      },
    })));
    await vi.advanceTimersByTimeAsync(59999);
    expect(calls[0].signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(1);
    await seen;
    expect(calls[0].signal?.aborted).toBe(true);
    expect(calls).toHaveLength(1);
    expect(retryLog).toEqual([]);
  });

  it("does not retry a history network failure", async () => {
    const { api, retryLog } = await import("./api");
    const got = api.history("r_1");
    const seen = expect(got).rejects.toThrow("Failed to fetch");
    calls[0].reject(new TypeError("Failed to fetch"));
    await seen;
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
    expect(retryLog).toEqual([]);
  });

  it("can cancel an obsolete report without retrying", async () => {
    const { api, retryLog } = await import("./api");
    const ctl = new AbortController();
    const got = api.report("r_1", "html", "planner", false, ctl.signal);
    const seen = expect(got).rejects.toMatchObject({ name: "AbortError" });
    ctl.abort();
    await seen;
    expect(calls[0].signal?.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
    expect(retryLog).toEqual([]);
  });
});

describe("a POST", () => {
  it("is sent once, however long it takes to start answering", async () => {
    const { api, FIRST_BYTE_MS } = await import("./api");
    const got = api.startRun("s_1", {});
    await vi.advanceTimersByTimeAsync(FIRST_BYTE_MS * 2);
    expect(calls).toHaveLength(1);
    calls[0].resolve(ok({ run_id: "r_1", cached: false }));
    await expect(got).resolves.toMatchObject({ run_id: "r_1" });
  });

  const runCreators = ["startRun", "applyMove", "importRunAssumptions", "fieldRerun"] as const;
  function create(api: typeof import("./api").api, name: typeof runCreators[number]) {
    switch (name) {
      case "startRun": return api.startRun("s_1", {});
      case "applyMove": return api.applyMove("r_1", "planner");
      case "importRunAssumptions": return api.importRunAssumptions("r_1", "csv", true);
      case "fieldRerun": return api.fieldRerun("r_1", ["upload_1"]);
    }
  }

  it.each(runCreators)("never retries %s after a timeout", async (name) => {
    const { api, retryLog } = await import("./api");
    const got = create(api, name);
    const seen = expect(got).rejects.toThrow(/no answer in 20 s/);
    await vi.advanceTimersByTimeAsync(20000);
    await seen;
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
    expect(retryLog).toEqual([]);
    expect(console.warn).not.toHaveBeenCalled();
  });

  it.each(runCreators)("never retries %s after a network failure", async (name) => {
    const { api, retryLog } = await import("./api");
    const got = create(api, name);
    const seen = expect(got).rejects.toThrow("Failed to fetch");
    calls[0].reject(new TypeError("Failed to fetch"));
    await seen;
    await vi.runAllTimersAsync();
    expect(calls).toHaveLength(1);
    expect(retryLog).toEqual([]);
  });
});
