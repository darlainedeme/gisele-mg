import { describe, expect, it } from "vitest";
import { diffText, rowsFor, runLabel } from "./compare";
import { pageHash, parseHash } from "./route";
import type { CompareRow } from "./types";

const row = (x: Partial<CompareRow>): CompareRow => ({
  group: "Supply",
  label: "PV",
  unit: "kWp",
  block: "block6",
  lens: "planner",
  a: 20,
  b: 30,
  diff: 10,
  rel: 0.5,
  ...x,
});

describe("the portfolio page", () => {
  it("has its own address", () => {
    expect(parseHash("#/portfolio")).toEqual({ page: "portfolio", tab: null, run: null });
    expect(pageHash("portfolio", null, null)).toBe("#/portfolio/sites-on-one-basis");
  });

  it("writes the difference with its share, and shares in points", () => {
    expect(diffText(row({}))).toBe("+10 (+50%)");
    expect(diffText(row({ unit: "share", a: 0.4, b: 0.5, diff: 0.1, rel: 0.25 }))).toBe("+10 pts (+25%)");
    expect(diffText(row({ diff: 0, rel: 0 }))).toBe("same");
    expect(diffText(row({ a: null, b: null, diff: null, rel: null }))).toBe("same");
  });

  it("shows the shared rows and one lens's own", () => {
    const rows = [row({ lens: null, label: "Households" }), row({}), row({ lens: "investor" })];
    expect(rowsFor(rows, "investor").map((r) => r.lens)).toEqual([null, "investor"]);
  });

  it("names a run by its site, country, time and id", () => {
    const r = { run_id: "r_abcdef123456", site_id: "s1", status: "done", created_at: "2026-09-29T14:03:11Z", profile: "local", name: "Fairview", iso3: "MOZ", area_km2: 1, entry_mode: "draw" };
    expect(runLabel(r)).toBe("Fairview, MOZ · 2026-09-29 14:03 · 123456");
    // an internal run says its kind when the switch lists it; a study does not
    expect(runLabel({ ...r, name: "A1 cold start", kind: "probe" })).toBe("A1 cold start, MOZ · probe · 2026-09-29 14:03 · 123456");
    expect(runLabel({ ...r, kind: "study" })).toBe("Fairview, MOZ · 2026-09-29 14:03 · 123456");
  });
});
