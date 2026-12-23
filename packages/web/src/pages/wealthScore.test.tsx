// The demand page's wealth score note.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { WealthScoreNote } from "./wealthScore";

describe("the wealth score's source on the demand page", () => {
  it("says the index at the cell and the rank in it, with the site's percentiles", () => {
    const out = renderToStaticMarkup(
      <WealthScoreNote
        wealth={{
          source: "rwi",
          rule: "the relative wealth index at the building's cell",
          homestead_buildings: 81,
          fallback_buildings: 0,
          rural_percentile: [0.3056, 0.7459, 0.9564],
        }}
      />,
    );
    expect(out).toContain("never depends on the polygon");
    expect(out).toContain("roofed area");
    expect(out).toContain("0.31, 0.75 and 0.96 (P10, P50, P90)");
    expect(out).not.toContain("take their rank within the site");
  });

  it("says when the score is the rank within the site, and stays out on old runs", () => {
    const out = renderToStaticMarkup(
      <WealthScoreNote wealth={{ source: "site", rule: "the footprint area's rank within the site" }} />,
    );
    expect(out).toContain("depends on the polygon drawn");
    expect(renderToStaticMarkup(<WealthScoreNote wealth={undefined} />)).toBe("");
  });
});
