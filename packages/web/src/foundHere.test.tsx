// A default tab never opens on an empty state or a lone switch: Productive use opens on Found here
// whatever the viewer's preview switch says, since block 4 stores what it found with the run, and
// Found here shows it from the run as stored.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { defaultTabOf, PAGE_DEF } from "./pagedefs";
import { FOUND, FoundHere } from "./pages/ProductiveV2";
import { pageHash } from "./route";
import type { Study } from "./study";

const loads = [
  ...[1, 2, 3].map((i) => ({
    id: `b:${i}`,
    status: "existing_untyped",
    type_id: "retail_shop",
    type_name: "Retail shop",
    rated_kw: 0.35,
    daily_kwh_year1: 0.37900274,
    tag: "proxy",
  })),
  ...Array.from({ length: 24 }, (_, i) => ({ id: `v2:${i}`, status: "candidate_v2", type_name: "Hammer mill", tag: "default" })),
];

function study(block4: unknown): Study {
  return {
    site: { site: { site_id: "s_1" } },
    runId: "r_1",
    blocks: block4 === undefined ? {} : { block4 },
    status: { run: { run_id: "r_1", status: "done", params: {} }, blocks: [{ block: "block4", status: "done" }] },
    connection: null,
    loadError: () => null,
    retryBlock: vi.fn(),
  } as unknown as Study;
}

describe("Productive use's default tab", () => {
  it("is Found here whatever the preview's switch says", () => {
    expect(defaultTabOf("productive", false)).toBe("what-exists-today");
    expect(defaultTabOf("productive", true)).toBe("what-exists-today");
    expect(PAGE_DEF.productive.defaultTab).toBe("what-exists-today");
    // the switch decides nothing elsewhere
    expect(defaultTabOf("supply", true)).toBe("sizes");
  });

  it("names the default tab in the address, as on every page", () => {
    // no browser storage here: the switch reads as off
    expect(pageHash("productive", "what-exists-today", "r_1")).toBe("#/productive/what-exists-today/r_1");
    expect(pageHash("productive", null, "r_1")).toBe("#/productive/what-exists-today/r_1");
    expect(pageHash("productive", "business-cases", "r_1")).toBe("#/productive/business-cases/r_1");
  });
});

describe("Found here with the preview's switch off", () => {
  it("lists what block 4 found on the ground, not productive use v2's candidates", () => {
    const html = renderToStaticMarkup(<FoundHere study={study({ loads })} keepTab={() => {}} />);
    expect(html).toContain("Block 4 found 3 businesses on the ground here");
    expect((html.match(/<tr>/g) ?? []).length).toBe(4); // the header and three rows
    expect(html).toContain(FOUND.existing_untyped);
    expect(html).not.toContain("Hammer mill");
    // in its own box, which the no-scroll test lets scroll
    expect(html).toContain('data-scrollbox=""');
    // the switch is there, but not alone
    expect(html).toContain("Productive use v2 (preview)");
  });

  it("says so when block 4 found nothing, and waits for block 4", () => {
    const none = renderToStaticMarkup(<FoundHere study={study({ loads: loads.slice(3) })} keepTab={() => {}} />);
    expect(none).toContain("Block 4 found no business on the ground here");
    expect(none).not.toContain("<table");
    const waiting = renderToStaticMarkup(<FoundHere study={study(undefined)} keepTab={() => {}} />);
    expect(waiting).toContain("is done; loading it");
    expect(waiting).not.toContain("<table");
  });
});
