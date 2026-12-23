// The browser makes nothing of the stored output itself.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const asked: string[] = [];
let answer: () => Response;

beforeEach(() => {
  vi.stubGlobal("window", { setTimeout, clearTimeout, location: { origin: "http://gisele.test", href: "http://gisele.test/" } });
  asked.length = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      asked.push(url);
      return answer();
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("a step's download", () => {
  it("reads the server's download route, and keeps the file's bytes and name", async () => {
    const body = '{"download_rule":"release","loads":{"cell_m":100,"cells":[]}}';
    answer = () =>
      new Response(body, { status: 200, headers: { "Content-Type": "application/json", "Content-Disposition": 'attachment; filename="r_1-block6@planner.json"' } });
    const { api } = await import("./api");
    const got = await api.stepDownload("r_1", "block6@planner");
    expect(asked).toEqual(["/api/runs/r_1/download/block6%40planner"]);
    expect(got.name).toBe("r_1-block6@planner.json");
    expect(await got.blob.text()).toBe(body);
  });

  it("gives no name where the server gives none, so the page names it", async () => {
    answer = () => new Response("{}", { status: 200 });
    const { api } = await import("./api");
    expect((await api.stepDownload("r_1", "block4")).name).toBeNull();
  });

  it("says the server's reason where it can't make a download safe", async () => {
    answer = () =>
      new Response(JSON.stringify({ detail: "the run's buildings table is not stored, so no download can be made safe" }), {
        status: 404,
        headers: { "Content-Type": "application/json" },
      });
    const { api } = await import("./api");
    await expect(api.stepDownload("r_1", "block4")).rejects.toThrow("answered 404: the run's buildings table is not stored");
  });
});
