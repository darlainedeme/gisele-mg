import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import candidates from "../fixtures/productive-candidates.json";
import { scoreBuild, weightsLine } from "../productiveSuitability";
import type { PickingInfo } from "@deck.gl/core";

vi.mock("./maps", () => ({ tooltip: () => null }));
vi.mock("./demandHeat", () => ({ heatColor: () => [0, 0, 0] }));
const { ScoreBuildTable, suitabilityTooltip } = await import("./ProductiveSuitability");

const plain = (html: string) => html.replace(/<[^>]+>/g, " ").replaceAll("&#x27;", "'").replace(/\s+/g, " ").trim();

describe("how an activity's site score is built", () => {
  const feedMill = scoreBuild(candidates[0] as Record<string, unknown>)!;

  it("reads each component's weight and score, heaviest first, and the site's score", () => {
    expect(feedMill.components).toEqual([
      { name: "resource", weight: 0.45, score: 1 },
      { name: "market", weight: 0.35, score: 0.9 },
      { name: "demand", weight: 0.2, score: 1 },
    ]);
    // the stored score is the weighted sum of the components
    const sum = feedMill.components.reduce((s, c) => s + c.weight * (c.score ?? 0), 0);
    expect(sum).toBeCloseTo(feedMill.score!, 4);
    expect(weightsLine(feedMill)).toBe("resource 45%, market 35%, demand 20%");
  });

  it("shows the build as a table: each component, what it adds, its criteria with their tags, the condition apart", () => {
    const html = renderToStaticMarkup(<ScoreBuildTable build={feedMill} />);
    const rows = [...html.matchAll(/<tr[^>]*>(.*?)<\/tr>/g)].map((m) => plain(m[1]));
    expect(rows).toEqual([
      "What it scores Weight Score Adds",
      "resource 45% D 1 0.45",
      "staple 1 D",
      "market 35% D 0.9 0.315",
      "town 20k 0.9 D",
      "demand 20% D 1 0.2",
      "households 1 D",
      "protected, a condition met D",
      "The site's score 0.965",
    ]);
    // a weight with no source reads as a placeholder; a criterion's source is on its tag's hover
    expect(html).toContain('title="Placeholder, not yet sourced"');
    expect(html).toContain("ASSUMPTION: maize for feed, the oil press&#x27;s structure");
  });

  it("gives a square's score and the activity's weights on hover, no square's breakdown", () => {
    const info = { layer: { id: "productive-suitability" }, object: { position: [0, 0], score: 0.8863, weights: weightsLine(feedMill) } } as unknown as PickingInfo;
    expect(suitabilityTooltip(info)).toBe("Suitability 0.8863 out of 1\nWeights: resource 45%, market 35%, demand 20%");
  });

  it("builds nothing where the run stores no weights", () => {
    expect(scoreBuild({ activity_id: "x", name: "X" })).toBeNull();
  });
});
