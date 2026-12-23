import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { MissingValue, NOT_AVAILABLE, ServedLead, isMissing, plainMissing } from "./contextServed";
import { fill, rowsFor } from "../narrative";
import { narrativeValues } from "../narrativeValues";
import type { Study } from "../study";
import type { Value } from "../types";

// narrativeValues reaches the API module, which reads the window's address: no request is made here
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("../map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./maps", () => ({ usePageMap: () => undefined, Legend: () => null }));

const v = (value: unknown, status = "computed", tag: Value<unknown>["tag"] = "default", unit: string | null = "m", note: string | null = null) =>
  ({ value, unit, tag, status, sources: [], band: null, note }) as Value<unknown>;

// Context, Served today: one sentence on how a building counts as served, and a value no dataset
// gives yet read plainly
describe("Served today", () => {
  it("says in one sentence how a building counts as served, with the run's reach and its tag", () => {
    const html = renderToStaticMarkup(<ServedLead drop={v(100)} />);
    expect(html).toContain("A building counts as served today where it is lit at night and a power line or mini-grid lies within");
    expect(html).toContain("100 m");
    expect(html).toContain('class="tag default"');
    expect(html).toContain("a warning to verify on the ground, not a count of customers");
    // no "to check", which reader mode would read as "to be confirmed"
    expect(html).not.toContain("to check");
  });

  it("still reads where the run gives no reach", () => {
    expect(renderToStaticMarkup(<ServedLead drop={null} />)).toContain("lies within reach of it");
    expect(renderToStaticMarkup(<ServedLead drop={v(null, "not_yet_computed")} />)).toContain("lies within reach of it");
  });

  it("knows a row with no value", () => {
    expect(isMissing(v(null, "not_yet_computed"))).toBe(true);
    expect(isMissing(v(null, "unavailable"))).toBe(true);
    expect(isMissing(v(false))).toBe(false);
    expect(isMissing(v(0))).toBe(false);
  });

  it("says what a missing value means without our process", () => {
    // the notes block 1 writes
    const cases: [string | null, string][] = [
      ["VIIRS annual composites are not mirrored (EOG registration)", "The tool has no copy of this dataset yet."],
      ["the Copernicus DEM is not read yet", "The tool has no copy of this dataset yet."],
      ["Koppen-Geiger is not mirrored", "The tool has no copy of this dataset yet."],
      ["KBA needs a user upload (no redistribution)", "This dataset can only come from a file you add."],
      ["unverified in the country register v0", "No checked source gives this value yet."],
      ["no country data source", "No dataset gives this value for this country yet."],
      ["the country's DRE Atlas release has no such field", "No dataset gives this value for this country yet."],
      ["needs the archetype library", "Not worked out for this site yet."],
      [null, "Not worked out for this site yet."],
    ];
    for (const [note, plain] of cases) {
      expect(plainMissing(note)).toBe(plain);
      expect(plainMissing(note)).not.toMatch(/\bmilestone|mirror|registration/);
    }
  });

  it("shows a missing value in words, with the empty tag ring and the plain reason on the line, no hover needed", () => {
    const html = renderToStaticMarkup(<MissingValue note="VIIRS annual composites are not mirrored in M1 (EOG registration)" />);
    expect(html).toContain(NOT_AVAILABLE);
    // a tap at 390 shows no title, so the reason is in the line
    expect(html).toContain('<small class="missing-why" data-testid="missing-why">The tool has no copy of this dataset yet.</small>');
    expect(html).toMatch(/^<span class="txt missing" data-testid="missing-value">/);
    expect(html).toContain('class="tag none"');
    expect(html).not.toContain("VIIRS");
  });

  it("fills its opening sentence with the share of buildings lit, as the ring draws it", () => {
    const study = (lit: number | null) =>
      ({
        blocks: { block1: { indicators: [{ key: "served.share_buildings", value: { value: lit, status: lit === null ? "not_yet_computed" : "computed" } }], flags: [] } },
      }) as unknown as Study;
    const [row] = rowsFor("context", "served-today");
    expect(fill(row.shows, narrativeValues(study(0.5447), "context", "served-today", "central"))).toBe(
      "About 54% of buildings here show signs of electric light at night.",
    );
    expect(narrativeValues(study(0), "context", "served-today", "central").share_lit).toBe("0%");
    // no share, no sentence
    expect(fill(row.shows, narrativeValues(study(null), "context", "served-today", "central"))).toBe("");
  });
});
