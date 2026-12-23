// The business-model page renders each of the loop's three outcomes, from a fixture, and never
// throws on an output it does not know.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import {
  fixedOffer,
  fixedPoint,
  infeasible,
  neverMeet,
  neverMeetBounded,
  neverMeetHeadline,
  neverMeetSubsidy,
  noNetwork,
  rangeOutput,
} from "../fixtures/loop";
import { businessStory } from "../narratives";
import { leastSubsidyHeadline, withRange } from "../sizing";
import { LoopVerdict, leastSubsidyFlag, leastSubsidySub, loopOutcome, statementText, unboundedLine } from "./loop";

const html = (aff: Record<string, unknown> | undefined, rerun?: () => void) =>
  renderToStaticMarkup(<LoopVerdict aff={aff} onRerun={rerun} />);

describe("the loop's three outcomes on page 10", () => {
  it("renders a fixed point with its tariff and households", () => {
    const o = loopOutcome(fixedPoint);
    expect(o.kind).toBe("fixed_point");
    const out = html(fixedPoint);
    expect(out).toContain('data-outcome="fixed_point"');
    expect(out).toContain("The cost-covering tariff is USD 0.587 per kWh.");
    expect(out).toContain("148 households connect there");
    expect(out).not.toContain("detailed pass");
    expect(out).not.toContain("representative days");
  });

  it("puts the detailed pass at the head and the search's point beside it", () => {
    const detailed = {
      ...fixedPoint,
      fixed_point: {
        tariff_usd_kwh: 0.594,
        households: { p10: 135, p50: 146, p90: 160 },
        basis: "the detailed pass on the full year",
        search_point: { tariff_usd_kwh: 0.587, basis: "the search on representative days" },
      },
    };
    const o = loopOutcome(detailed);
    expect(o.headline).toBe("The cost-covering tariff is USD 0.594 per kWh.");
    expect(o.detail).toBe(
      "After 2 passes and one more on the full year, the detailed pass; 146 households connect there (P10 to P90 135 to 160). The search on representative days met at USD 0.587 per kWh.",
    );
  });

  it("gives MicroGridsPy's pass beside a turned fixed point, both reported (mgpy/33)", () => {
    const turned = {
      status: "fixed_point",
      fixed_point: { tariff_usd_kwh: 0.547, cost_reflective_usd_kwh: 0.558 },
      mgpy_outcome: {
        flips: true,
        compared_usd_kwh: 0.558,
        pass: { tariff_usd_kwh: 0.558, need_usd_kwh: 0.5612, compared_usd_kwh: 0.5598, gap_usd_kwh: 0.0018, tolerance_usd_kwh: 0.00558, within_tolerance: true },
      },
    };
    const o = loopOutcome(turned);
    // the headline stays on the loop's point; the pass is beside it
    expect(o.headline).toMatch(/^At USD 0\.547 per kWh, where the loop met on the preview's sizing, .*that price does not cover the cost there\.$/);
    expect(o.detail).toBe(
      "MicroGridsPy ran once more at USD 0.558 per kWh, the tariff its gap gives, and needs USD 0.561 there, within the loop's tolerance: on its sizing the cost-covering tariff is USD 0.558 per kWh.",
    );
    const outside = { ...turned, mgpy_outcome: { ...turned.mgpy_outcome, pass: { tariff_usd_kwh: 0.558, need_usd_kwh: 0.5794, compared_usd_kwh: 0.578, gap_usd_kwh: 0.02, tolerance_usd_kwh: 0.00558, within_tolerance: false } } };
    expect(loopOutcome(outside).detail).toBe(
      "One more MicroGridsPy pass at USD 0.558 per kWh needs USD 0.579, a gap of USD +0.0200 on the loop's basis against a tolerance of USD 0.0056: it is not iterated further.",
    );
    // a run saved before the pass reads as it did
    expect(loopOutcome({ ...turned, mgpy_outcome: { flips: true } }).detail).toBe("");
  });

  it("renders never-meet with the least-gap verdict and why", () => {
    const o = loopOutcome(neverMeet);
    expect(o.kind).toBe("never_meet");
    const out = html(neverMeet);
    expect(out).toContain('data-outcome="never_meet"');
    expect(out).toContain("No tariff up to USD 1.500/kWh, the top of block 3&#x27;s curve, covers cost");
    expect(out).toContain("the ceiling binds");
  });

  it("renders infeasible with the step, the reason and a way to start again", () => {
    const o = loopOutcome(infeasible);
    expect(o.kind).toBe("infeasible");
    expect(o.step).toBe("block9");
    const out = html(infeasible, () => undefined);
    expect(out).toContain('data-outcome="infeasible"');
    expect(out).toContain("Infeasible: business model could not compute, so there is no verdict.");
    expect(out).toContain("TypeError: int() argument must be");
    expect(out).toContain("start the run again");
  });

  it("reads the no-network label in place of any figure, with block 7's reason and no rerun", () => {
    const o = loopOutcome(noNetwork);
    expect(o.kind).toBe("no_network");
    expect(o.step).toBe("block7");
    const out = html(noNetwork, () => undefined);
    expect(out).toContain('data-outcome="no_network"');
    expect(out).toContain("Not computed: no feasible network for this outline.");
    expect(out).toContain("Block 7 found no design: no feeder count passes the checks; nor does an MV backbone.");
    // starting again designs the same outline: no button that promises otherwise
    expect(out).not.toContain("start the run again");
    expect(out).not.toMatch(/USD \d/);
    // the Business page's sentence reads block 9's tariffs and gaps, which leave the network
    // out: the label stands in for them
    const b9 = { tariffs: { offered_usd_kwh: 0.2949, cost_reflective: { tariff_usd_kwh: 0.29 } }, gap: { capital: { per_connection_usd: 10 } } };
    const story = renderToStaticMarkup(<>{businessStory(b9, noNetwork)}</>);
    expect(story).toBe("Not computed: no feasible network for this outline.");
  });

  it("renders fixed-offer mode and never throws on an output it does not know", () => {
    expect(loopOutcome(fixedOffer).kind).toBe("fixed_offer");
    expect(html({ status: "not_run", message: "block 9 did not compute" })).toContain("Not run.");
    expect(html(undefined)).toBe("");
    expect(() => html({})).not.toThrow();
  });
});

describe("where they never meet, the smallest subsidy", () => {
  it("says where the subsidy per connection is smallest, with the gap per kWh beside it", () => {
    expect(loopOutcome(neverMeetSubsidy).kind).toBe("never_meet");
    const out = html(neverMeetSubsidy);
    expect(out).toContain("No tariff up to USD 1.500/kWh, the top of block 3&#x27;s curve, covers cost.");
    expect(out).toContain(
      // the fixture is a run stored before the grant headline: its shortfall, so named
      "The present value of the tariff shortfall on billed sales is smallest there and still falls: USD 1163 per connection over the project&#x27;s life, where the system needs USD 3.869/kWh, USD 2.369/kWh above the tariff.",
    );
  });

  it("quotes the grant per connection, the tariff shortfall beside it", () => {
    const point = { grant_per_connection_usd: 727.4, subsidy_pv_per_connection_usd: 769, cost_reflective_usd_kwh: 1.2 };
    const base = { id: "least_subsidy", where: "interior", tariff_usd_kwh: 0.7, tie_share: 0.1 };
    expect(statementText(base, point)).toBe(
      "No tariff covers cost: use falls faster than tariff rises. The grant is smallest at USD 0.700/kWh: USD 727 per connection in present value over the project's life (the present value of the tariff shortfall on billed sales: USD 769 per connection), where the system needs USD 1.200/kWh, USD 0.500/kWh above the tariff.",
    );
    expect(statementText({ ...base, second_usd_kwh: 0.358 }, point)).toContain(
      "A second tariff, USD 0.358/kWh, needs a grant within 10% of it, so no single tariff stands out: read the curve.",
    );
    // not reachable: a grant the loop could not size, the shortfall still beside it
    expect(statementText(base, { ...point, grant_per_connection_usd: null })).toContain(
      "The grant is smallest at USD 0.700/kWh: a grant the loop could not size (the present value of the tariff shortfall on billed sales: USD 769 per connection)",
    );
  });

  it("says no single tariff stands out when a second valley is within the tie share or the curve is flat", () => {
    const point = { subsidy_pv_per_connection_usd: 800, cost_reflective_usd_kwh: 1.2 };
    const base = { id: "least_subsidy", where: "interior", tariff_usd_kwh: 0.7, tie_share: 0.1 };
    expect(statementText({ ...base, second_usd_kwh: 0.358 }, point)).toContain(
      "A second tariff, USD 0.358/kWh, comes within 10% of it, so no single tariff stands out: read the curve.",
    );
    expect(statementText({ ...base, flat: true }, point)).toContain(
      "It is within 10% of that at every tariff searched, so no single tariff stands out: read the curve.",
    );
  });

  it("flags the curve in the tile and the note, and says nothing without the search's facts", () => {
    const ls = neverMeetSubsidy.least_subsidy as Record<string, unknown>;
    expect(leastSubsidyFlag(ls)).toBe("at the top of the range and still falling");
    expect(leastSubsidyFlag(ls, true)).toBe(
      "The smallest sits at the top of the range, where block 3's curve ends, and it still falls there. Tariffs from USD 1.207 to 1.500/kWh come within 10% of it.",
    );
    expect(leastSubsidySub(ls, 1.5, 1944.44, ls)).toBe(
      "at USD 1.500/kWh, a gap of USD 2.369/kWh; USD 1944 at the offer; at the top of the range and still falling",
    );
    const second = { second: { tariff_usd_kwh: 0.358, subsidy_pv_per_connection_usd: 850 }, flat: false, end: null, tie_share: 0.1 };
    expect(leastSubsidyFlag(second, true)).toBe(
      "Two valleys: USD 0.358/kWh needs USD 850 per connection, within 10% of the smallest, so no single tariff stands out.",
    );
    expect(leastSubsidyFlag({ flat: true, tie_share: 0.1 })).toBe("flat, every tariff within 10% of it");
    // a sizing swapped in carries no search: no flag rather than a wrong one
    expect(leastSubsidyFlag({ tariff_usd_kwh: 1.5 })).toBe("");
  });
});

describe("the headline at or below the affordable tariff", () => {
  it("says the smallest subsidy up to the bound, and the whole range's as a second line", () => {
    const out = html(neverMeetBounded);
    // the first sentence is the headline's alone: the tariff, the subsidy and the share connecting,
    // the same words as the Python composer's test
    expect(out).toContain(
      "<b>At or below the affordable tariff, the present value of the tariff shortfall on billed sales is smallest at the affordable tariff itself, USD 0.535/kWh, and still falls there: USD 769 per connection over the project&#x27;s life, with 45.3% of households connecting.</b>",
    );
    expect(out).toContain(
      "No tariff covers cost: there the system needs USD 1.208/kWh, USD 0.673/kWh above the tariff.",
    );
    expect(out).toContain(
      "Without that bound it is smallest at USD 1.500/kWh, the top of block 3&#x27;s curve, and still falls there: USD 212 per connection.",
    );
  });

  it("reads as a finished verdict before the second line lands, which fills in after", () => {
    const pending = html(withRange(neverMeetHeadline, null, "pending"));
    expect(pending).toContain(
      "<b>At or below the affordable tariff, the present value of the tariff shortfall on billed sales is smallest at the affordable tariff itself, USD 0.535/kWh, and still falls there: USD 769 per connection over the project&#x27;s life, with 45.3% of households connecting.</b>",
    );
    expect(pending).toContain("Computing the unbounded comparison.");
    expect(pending).not.toContain("Without that bound");
    const landed = withRange(neverMeetHeadline, rangeOutput, "done");
    const done = html(landed);
    expect(done).toContain(
      "Without that bound it is smallest at USD 1.500/kWh, the top of block 3&#x27;s curve, and still falls there: USD 212 per connection.",
    );
    expect(done).not.toContain("Computing the unbounded comparison");
    // the curve and the scan gain the points above the bound, in order
    const ls = landed.least_subsidy as Record<string, unknown>;
    expect((ls.curve as Record<string, unknown>[]).map((r) => r.tariff_usd_kwh)).toEqual([0.5346, 1.5]);
    expect((ls.scan as unknown[]).length).toBe(2);
    expect(ls.range).toBe("done");
    // a failed search leaves the verdict finished, with a note where the second line goes
    const failed = html(withRange(neverMeetHeadline, null, "failed"));
    expect(failed).toContain("The unbounded comparison could not compute.");
    expect(failed).toContain("with 45.3% of households connecting.</b>");
    expect(withRange(neverMeetBounded, null, null)).toBe(neverMeetBounded);
  });

  it("names where the whole range's smallest sits in the words with no figure once it lands", () => {
    const why = "No tariff covers cost: use falls faster than tariff rises.";
    expect(withRange(neverMeetHeadline, null, "pending").verdict).toBe(why);
    expect(withRange(neverMeetHeadline, null, "failed").verdict).toBe(why);
    expect(withRange(neverMeetHeadline, rangeOutput, "done").verdict).toBe(neverMeetBounded.verdict);
    expect(withRange(neverMeetHeadline, { ...rangeOutput, where: "priced_out" }, "done").verdict).toBe(
      "No tariff covers cost before households are priced out.",
    );
    expect(withRange(neverMeetHeadline, { ...rangeOutput, where: "interior", unbounded: null }, "done").verdict).toBe(
      why,
    );
    // an output from before `where` names it from the whole range's smallest
    expect(withRange(neverMeetHeadline, { ...rangeOutput, where: undefined }, "done").verdict).toBe(
      "No tariff up to the top of block 3's curve covers cost.",
    );
    expect(leastSubsidyHeadline("ceiling")).toBe(neverMeetBounded.verdict);
  });

  it("drops the second line's figure when it is not on the sizing shown", () => {
    const st = neverMeetBounded.statement as Record<string, unknown>;
    const point = { subsidy_pv_per_connection_usd: 700, cost_reflective_usd_kwh: 1.1 };
    expect(statementText(st, point)).toContain(
      "Without that bound it is smallest at USD 1.500/kWh, the top of block 3's curve, and still falls there.",
    );
  });

  it("flags the bound in the tile and gives the second line's place and share", () => {
    const st = neverMeetBounded.statement as Record<string, unknown>;
    expect(leastSubsidyFlag(st)).toBe("at the affordable tariff and still falling");
    expect(leastSubsidyFlag(st, true)).toBe(
      "The smallest sits at the affordable tariff, the top of its range, and it still falls there. Tariffs from USD 0.480 to 0.535/kWh come within 10% of it.",
    );
    const ub = (neverMeetBounded.least_subsidy as Record<string, unknown>).unbounded as Record<string, unknown>;
    expect(unboundedLine(ub)).toBe("at USD 1.500/kWh, the top of block 3's curve, still falling; 40% of households connect there");
  });
});
