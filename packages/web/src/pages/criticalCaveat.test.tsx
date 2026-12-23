import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CriticalLoadsCaveat, hasCriticalLoadsNote } from "./criticalCaveat";
import { ofRun } from "../fixtures/example";

// Block 6's critical-loads caveat stays in a reader's sight on Supply's Sizes now that In full, and
// its notes list, are a working note
const NOTE =
  "The site has a health facility. Energy-only sizing is a pre-feasibility approximation for a system with critical loads";
const stored: unknown[][] = ["block6_preview", "block6"].map((b) => ofRun(`/blocks/${b}@planner`).notes);

describe("the critical-loads caveat on Supply's Sizes", () => {
  it("shows for a site with a health facility, in a reader's words", () => {
    for (const notes of stored.map((ns) => [...ns, NOTE])) {
      expect(hasCriticalLoadsNote(notes)).toBe(true);
      const html = renderToStaticMarkup(<CriticalLoadsCaveat notes={notes} />);
      expect(html).toContain("<b>The site has a health facility.</b>");
      expect(html).toContain("These sizes balance energy over the year and nothing more.");
      // a reader's words: not block 6's
      expect(html).not.toContain("Energy-only sizing");
      expect(html).not.toMatch(/—/);
    }
  });

  it("draws nothing for a site without one", () => {
    for (const notes of stored) {
      expect(hasCriticalLoadsNote(notes)).toBe(false);
      expect(renderToStaticMarkup(<CriticalLoadsCaveat notes={notes} />)).toBe("");
    }
  });
});
