// A study's card on Home prints the figure Summary prints for the same run and view. Both read the
// grant per connection at the affordable tariff from the affordability step as stored, before
// MicroGridsPy's swap: Summary takes it from `lensView(...).unswapped`, the card from the stored
// branch. These tests hold the two together on every run the two recordings serve, and on a run
// whose MicroGridsPy re-cost differs from the stored step.

import { describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { fmt } from "./components/Num";
import { RUN, ofRun } from "./fixtures/example";
import { lensAnswers } from "./pages/summaryData";
import { COSTED_FILES, swapBlocks, withRange } from "./sizing";
import type { Study as Opened } from "./study";
import { headOf, headline } from "./studyCard";

type Rec = Record<string, unknown>;

/** The pages' study for one run on the planner's view, built as `study.ts` builds it: the
 * stored outputs with the range merged in, unswapped; and the same swapped for MicroGridsPy's
 * re-cost where one is given. Only what Summary's figures read is filled. */
function opened(runId: string, stored: Rec, costed: { mg: Rec; block9: Rec } | null): Opened {
  const range = stored.affordability_range as Rec | undefined;
  const merged: Rec = { ...stored, affordability: withRange(stored.affordability as Rec, range, range ? "done" : null) };
  const withMg = costed ? { ...merged, block6_mgpy: costed.mg } : merged;
  const blocks = costed ? swapBlocks(withMg, { block6: {}, block8: {}, block9: costed.block9 }) : withMg;
  const blockRun = Object.fromEntries(Object.keys(blocks).map((k) => [k, runId]));
  const view = { blocks, unswapped: withMg, swapped: costed !== null, blockRun };
  return {
    runId,
    lens: "planner",
    lenses: ["planner"],
    blocks,
    blockRun,
    swapped: costed !== null,
    lensView: () => view,
  } as unknown as Opened;
}

describe("the card's figure is Summary's", () => {
  it("the card and Summary give the same grant, in the same words", () => {
    const aff = ofRun<Rec>("/blocks/affordability@planner");
    const range = ofRun<Rec>("/blocks/affordability_range@planner");
    const card = headOf(aff, null);
    const summary = lensAnswers(opened(RUN, { affordability: aff, affordability_range: range }, null), "planner");
    expect(card.subsidy).toBeGreaterThan(0);
    expect(card.subsidy).toBe(summary.support);
    expect(card.beforeGrant ?? false).toBe(summary.perConn.beforeGrant ?? false);
    expect(card.tariff).toBe(summary.tariff);
    expect(card.connections).toBe(summary.connections);
    expect(headline(card)).toContain(`USD ${fmt(summary.support as number)} per connection`);
  });
});

describe("where MicroGridsPy's re-cost differs from the stored step", () => {
  const run = RUN;
  const aff = ofRun<Rec>("/blocks/affordability@planner");
  const stored = headOf(aff, null);
  const vs = (aff.verdict_supply ?? {}) as Rec;
  const mg: Rec = {
    status: "computed",
    verdict: {
      status: "computed",
      files: Object.values(COSTED_FILES),
      kind: "least_subsidy",
      on: vs.on ?? "fixed_point",
      tariff_usd_kwh: 0.5,
      mgpy: {
        grant_per_connection_usd: (stored.subsidy ?? 0) + 500,
        subsidy_pv_per_connection_usd: (stored.subsidy ?? 0) + 700,
        cost_reflective_usd_kwh: 0.9,
      },
    },
  };
  const both = { affordability: { ...aff, least_subsidy: { tariff_usd_kwh: 0.5, searched_usd_kwh: [0.1, 1.5] } } };
  const study = opened(run, both, { mg, block9: { grid_comparison: {} } });

  it("the pages' swapped step carries the re-cost's own grant, which differs from the stored one", () => {
    const swapped = study.blocks.affordability as Rec;
    expect(stored.subsidy).not.toBeNull();
    expect((swapped.least_subsidy as Rec).grant_per_connection_usd).toBe((stored.subsidy as number) + 500);
    // the swap leaves no figure at the affordable tariff: that one is the stored step's
    expect(swapped.at_affordable).toBeNull();
  });

  it("Summary still gives the stored step's grant at the affordable tariff, and so does the card", () => {
    const summary = lensAnswers(study, "planner");
    expect(summary.support).toBe(stored.subsidy);
    expect(headOf(aff, null).subsidy).toBe(summary.support);
    expect(summary.support).not.toBe((stored.subsidy as number) + 500);
  });
});
