// A step that is done is never shown as computing: its output loading, or the page saying it could
// not load it with a retry; a failed load is asked for again by itself first.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { BlockWait } from "./pages/common";
import { withRetries } from "./study";
import type { Study } from "./study";

function study(status: string, loadError: string | null = null): Study {
  return {
    site: { site: { site_id: "s_1" } },
    connection: null,
    status: {
      run: { run_id: "r_1", status: "done", params: {} },
      blocks: [{ block: "block4", status }],
    },
    loadError: () => loadError,
    retryBlock: vi.fn(),
    rerun: vi.fn(),
  } as unknown as Study;
}

describe("the page for a step that has not landed", () => {
  it("says a done step is loading, never computing", () => {
    const html = renderToStaticMarkup(<BlockWait study={study("done")} block="block4" what="Productive use" />);
    expect(html).toContain("is done; loading it");
    expect(html).not.toContain("computing");
  });

  it("offers a retry when a done step could not be loaded", () => {
    const html = renderToStaticMarkup(
      <BlockWait study={study("cached", "could not reach test (no answer in 24 s)")} block="block4" what="Productive use" />,
    );
    expect(html).toContain('data-testid="load-failed"');
    expect(html).toContain("could not load it: could not reach test");
    expect(html).toContain(">retry</button>");
    expect(html).not.toContain("computing");
  });

  it("still says a running step is computing", () => {
    const html = renderToStaticMarkup(<BlockWait study={study("running")} block="block4" what="Productive use" />);
    expect(html).toContain("Productive use is computing (running)");
  });
});

describe("a failed load", () => {
  it("is asked for again after 2 s and 5 s, then gives up with the last error", async () => {
    const waits: number[] = [];
    const sleep = async (ms: number) => {
      waits.push(ms);
    };
    let n = 0;
    const flaky = () => (++n < 3 ? Promise.reject(new Error(`try ${n}`)) : Promise.resolve("out"));
    await expect(withRetries(flaky, [2000, 5000], sleep)).resolves.toBe("out");
    expect(waits).toEqual([2000, 5000]);
    const never = () => Promise.reject(new Error("gone"));
    await expect(withRetries(never, [2000, 5000], sleep)).rejects.toThrow("gone");
  });
});
