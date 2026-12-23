import { describe, expect, it } from "vitest";
import { IN_FULL, PAGE_DEFS, shownTabsOf, tabsOf } from "./pagedefs";

// A reader's tabs leave it out, and Show working notes puts it back.
describe("a step's output in full", () => {
  const withInFull = PAGE_DEFS.filter((p) => tabsOf(p.id).some((t) => t.slug === IN_FULL.slug)).map((p) => p.id);

  it("is on the step pages, Site and resource, Supply and Costs among them", () => {
    expect(withInFull).toEqual(expect.arrayContaining(["community", "demand", "productive", "resource", "supply", "network", "costs", "business"]));
    expect(withInFull).not.toContain("site");
  });

  it("is off every page's reader tabs, and back with working notes on", () => {
    for (const id of withInFull) {
      expect(shownTabsOf(id, false).map((t) => t.slug), id).not.toContain(IN_FULL.slug);
      expect(shownTabsOf(id, true).map((t) => t.slug), id).toContain(IN_FULL.slug);
    }
  });
});
