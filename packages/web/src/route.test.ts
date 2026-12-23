import { describe, expect, it } from "vitest";
import { PAGE_DEFS, defaultTabOf } from "./pagedefs";
import { pageHash, parseHash, target } from "./route";

describe("the address of a page, its tab and its run (interface v3)", () => {
  it("reads a page, its tab and its run, the default tab left out", () => {
    expect(parseHash("#/demand/r_1")).toEqual({ page: "demand", tab: null, run: "r_1" });
    expect(parseHash("#/supply/month-by-month/r_1")).toEqual({ page: "supply", tab: "month-by-month", run: "r_1" });
    // MicroGridsPy is not a sub-page: its address opens Sizes, where its sizes are
    // among the parts
    expect(parseHash("#/supply/microgridspy/r_1")).toEqual({ page: "supply", tab: null, run: "r_1" });
    expect(parseHash("#/context/night-lights")).toEqual({ page: "context", tab: "night-lights", run: null });
    // "How this place has changed" split into Growth, Night lights and People: its old address
    // opens Growth
    expect(parseHash("#/context/how-this-place-has-changed/r_1")).toEqual({ page: "context", tab: "growth", run: "r_1" });
    // a sub-page that moved to another page opens there: Who to interview is Field plan's Who to
    // meet
    expect(parseHash("#/productive/who-to-interview/r_1")).toEqual({ page: "fieldplan", tab: "who-to-meet", run: "r_1" });
    // and Costs' Where rates come from opens Settings, Assumptions (group C)
    expect(parseHash("#/costs/where-rates-come-from/r_1")).toMatchObject({ page: "settings", run: "r_1" });
    // every page's What's next is its last tab What's next is a button: an old address naming it
    // opens the page
    expect(parseHash("#/network/whats-next/r_2")).toEqual({ page: "network", tab: null, run: "r_2" });
    // the default tab, named, reads as the page
    expect(parseHash("#/context/country-and-region/r_1")).toEqual({ page: "context", tab: null, run: "r_1" });
    expect(parseHash("#/context/flags/r_1")).toEqual({ page: "context", tab: "flags", run: "r_1" });
    // a tab the page does not have opens the page; an unknown page is not found, and a run alone
    // opens Home
    expect(parseHash("#/supply/nowhere/r_1")).toEqual({ page: "supply", tab: null, run: "r_1" });
    expect(parseHash("#/nowhere")).toEqual({ page: "home", tab: null, run: null, missing: true });
    expect(parseHash("#/3d/r_1")).toEqual({ page: "home", tab: null, run: "r_1", missing: true });
    expect(parseHash("#/r_1")).toEqual({ page: "home", tab: null, run: null });
    expect(parseHash("")).toEqual({ page: "home", tab: null, run: null });
  });

  it("opens the numbered sub-pages of before v3 on their tabs", () => {
    expect(parseHash("#/supply/2/r_1")).toEqual({ page: "supply", tab: "sizes", run: "r_1" });
    expect(parseHash("#/supply/2")).toEqual({ page: "supply", tab: "sizes", run: null });
    expect(parseHash("#/context/2/r_1")).toEqual({ page: "context", tab: "growth", run: "r_1" });
    expect(parseHash("#/productive/1/r_1")).toEqual({ page: "productive", tab: "what-exists-today", run: "r_1" });
    expect(parseHash("#/productive/2")).toEqual({ page: "productive", tab: "what-it-could-support", run: null });
    // business cases are productive use's default tab
    expect(parseHash("#/productive/3")).toEqual({ page: "productive", tab: "business-cases", run: null });
    expect(parseHash("#/supply/9/r_1")).toEqual({ page: "supply", tab: null, run: "r_1" });
    // and the pages' own `go` to them
    expect(target("mgpy")).toEqual({ page: "supply", tab: "sizes" });
    expect(target("history")).toEqual({ page: "context", tab: "growth" });
    expect(target("network")).toEqual({ page: "network", tab: null });
  });

  it("writes it back the same way, a numbered address as its tab's", () => {
    expect(pageHash("supply", "month-by-month", "r_1")).toBe("#/supply/month-by-month/r_1");
    // the default tab is named too, so a link opens the same view
    expect(pageHash("supply", null, null)).toBe("#/supply/sizes");
    expect(pageHash("supply", "sizes", "r_1")).toBe("#/supply/sizes/r_1");
    expect(pageHash("supply", "one-week-hour-by-hour", "r_1")).toBe("#/supply/one-week-hour-by-hour/r_1");
    for (const h of [
      "#/supply/month-by-month/r_1",
      "#/context/people/r_3",
      "#/context/flags/r_3",
      "#/network/design/r_2",
      "#/runmap/the-graph",
      "#/productive/what-it-could-support/r_3",
    ]) {
      const { page, tab, run } = parseHash(h);
      expect(pageHash(page, tab, run)).toBe(h);
    }
    // an address of before, with no tab, opens the first and is written back with it
    for (const [before, after] of [
      ["#/context/r_3", "#/context/country-and-region/r_3"],
      ["#/network/r_2", "#/network/design/r_2"],
      ["#/runmap", "#/runmap/the-graph"],
    ]) {
      const { page, tab, run } = parseHash(before);
      expect(pageHash(page, tab, run)).toBe(after);
    }
    const old = parseHash("#/context/2/r_3");
    expect(pageHash(old.page, old.tab, old.run)).toBe("#/context/growth/r_3");
    const renamed = parseHash("#/context/how-this-place-has-changed/r_3");
    expect(pageHash(renamed.page, renamed.tab, renamed.run)).toBe("#/context/growth/r_3");
    // the Finance sub-page became Bankability
    const finance = parseHash("#/business/finance/r_3");
    expect(pageHash(finance.page, finance.tab, finance.run)).toBe("#/business/bankability/r_3");
  });
});

// Every page opens on its first sub-page (Site and resource keeps The power house until it is on by default
// merges, the engine chain's page until then)
describe("pages open on their first sub-page", () => {
  it("is the first tab of every page but Site and resource", () => {
    for (const p of PAGE_DEFS) {
      // Site and resource opens on the sun; the Results map on its Map, its first
      if (p.id === "resource") continue;
      expect(defaultTabOf(p.id), p.id).toBe(p.tabs[0].slug);
    }
    expect(defaultTabOf("demand")).toBe("baseline");
    expect(defaultTabOf("site")).toBe("pick-the-site");
    expect(defaultTabOf("model3d")).toBe("map");
  });
});
