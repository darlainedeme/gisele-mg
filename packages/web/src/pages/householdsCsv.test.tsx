// The file itself is never recorded here: it holds building ids and coordinates, so these tests
// check the link, not the file.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { api } from "../api";
import { RUN, ofRun } from "../fixtures/example";
import type { HouseholdTypes } from "../householdTypes";
import { HouseholdsCsv } from "./HouseholdsByType";

// api.ts reads the page's origin when it loads; the real URL builder is what is tested
vi.hoisted(() => {
  (globalThis as { window?: unknown }).window = { location: { origin: "http://gisele.test", href: "http://gisele.test/" } };
});

const VILLAGE = ofRun<HouseholdTypes>("/households/by-type?bundle=central&year=1");

const html = (granular: boolean, d: HouseholdTypes = VILLAGE, year = 1) =>
  renderToStaticMarkup(<HouseholdsCsv runId={RUN} d={d} year={year} granular={granular} />);

describe("Download households (CSV)", () => {
  it("shows in the granular view, with its label and its one line", () => {
    const h = html(true);
    expect(h).toContain(">Download households (CSV)</a>");
    expect(h).toContain("One row per modelled household, with its building and coordinates.");
    expect(h).toContain(" download=");
  });

  it("is absent in the release view, where the route answers 403", () => {
    expect(html(false)).toBe("");
  });

  it("links the run, and the case, draw and year the tab shows", () => {
    expect(VILLAGE.bundle).toBe("central");
    expect(VILLAGE.draw).toBe(26);
    const href = /href="([^"]+)"/.exec(html(true))?.[1]?.replace(/&amp;/g, "&");
    expect(href).toBe(`/api/runs/${RUN}/households.csv?bundle=central&draw=26&year=1`);
    expect(href).toBe(api.householdsCsvUrl(RUN, "central", 26, 1));
    // year 5 on the switch asks year 5's file
    const y5 = /href="([^"]+)"/.exec(html(true, { ...VILLAGE, year: 5 }, 5))?.[1]?.replace(/&amp;/g, "&");
    expect(y5).toBe(`/api/runs/${RUN}/households.csv?bundle=central&draw=26&year=5`);
  });

  it("is absent for a run with no stored household record", () => {
    const none: HouseholdTypes = { status: "unavailable", version: 1, basis: "This run has no stored household record." };
    expect(html(true, none)).toBe("");
  });

  it("asks the route's median draw where the answer names none", () => {
    expect(api.householdsCsvUrl(RUN, "central", null, 1)).toBe(`/api/runs/${RUN}/households.csv?bundle=central&year=1`);
  });

  it("never offers an upload", () => {
    expect(html(true)).not.toMatch(/upload|<input|type="file"/i);
  });
});
