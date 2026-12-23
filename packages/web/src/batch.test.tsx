// The batch table on the Portfolio page: a site clears only against a threshold, Mozambique has
// none on record, and the DARES lines are references, tagged R. Every site on one basis, the
// subsidy per connection at its affordable tariff.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { NO_THRESHOLD, SUBSIDY, clearsLabel, engineText, fixedPointTariff, minutes, parseThreshold, referenceBand, shsFlag, statusText } from "./batch";
import { SubsidyChart, axisTop } from "./components/SubsidyChart";
import type { BatchRow } from "./types";

const row = (x: Partial<BatchRow> & Record<string, unknown>): BatchRow =>
  ({ n: 1, name: "Hilltop", status: "done", "subsidy_at_affordable_usd@planner": 420, "subsidy_pv_per_connection_usd@planner": 5, "capital_gap_at_affordable_usd@planner": 300, ...x }) as BatchRow;

describe("the batch table", () => {
  it("never marks a site as clearing without a threshold", () => {
    expect(clearsLabel(row({}), "planner", null)).toBe(NO_THRESHOLD);
    expect(clearsLabel(row({ "subsidy_at_affordable_usd@planner": 0 }), "planner", null)).toBe("no threshold on record");
    // on the subsidy per connection at the affordable tariff (420): not the capital gap (300), and
    // not the verdict's subsidy at a fixed point's high tariff (5) the grant per connection; a
    // table built before it reads the tariff shortfall
    expect(SUBSIDY).toBe("grant_at_affordable_usd");
    expect(clearsLabel(row({}), "planner", 500)).toBe("clears");
    expect(clearsLabel(row({}), "planner", 400)).toBe("does not clear");
    expect(clearsLabel(row({ status: "failed" }), "planner", 500)).toBe("");
    expect(clearsLabel(row({ "subsidy_at_affordable_usd@planner": null }), "planner", 500)).toBe("no figure");
  });

  it("reads the gap against the two reference lines", () => {
    expect(referenceBand(350, [350, 600])).toBe("at or below 350");
    expect(referenceBand(420, [350, 600])).toBe("350 to 600");
    expect(referenceBand(601, [600, 350])).toBe("above 600");
    expect(referenceBand(null, [350, 600])).toBe("");
  });

  it("says where and why a site failed", () => {
    expect(statusText(row({ status: "failed", failed_at: "block2", reason: "no buildings in the polygon" }))).toBe(
      "failed at block2: no buildings in the polygon",
    );
    expect(statusText(row({ continued: "power house moved" }))).toBe("done (power house moved)");
  });

  it("takes the user's threshold as a number or none", () => {
    expect(parseThreshold("")).toBeNull();
    expect(parseThreshold(" 1,200 ")).toBe(1200);
    expect(parseThreshold("-5")).toBeNull();
    expect(parseThreshold("abc")).toBeNull();
    expect(minutes(95)).toBe("1.6");
    expect(minutes(1500)).toBe("25");
    expect(minutes(null)).toBe("");
  });

  it("draws every site at its affordable tariff, marks a fixed point, follows the lens", () => {
    const rows = [
      row({ "fixed_point_tariff_usd_kwh@planner": 1.045 }),
      row({ n: 2, name: "Fairview", "subsidy_at_affordable_usd@planner": 900, "subsidy_at_affordable_usd@investor": 5 }),
      row({ n: 3, status: "failed" }),
    ];
    const svg = renderToStaticMarkup(<SubsidyChart rows={rows} refs={[350, 600]} threshold={null} />);
    // rows from a table built before the grant are drawn on their shortfall, so named
    expect(svg).toContain("The present value of the tariff shortfall on billed sales per connection at each site&#x27;s affordable tariff");
    expect(svg).toContain("planner lens");
    expect(svg).toContain(">900<"); // the planner's figure, never the investor's
    expect(svg).toContain(">420<");
    expect(svg).toContain("◆ meets at 1.05");
    expect((svg.match(/meets-marker/g) ?? []).length).toBe(1);
    expect(svg).toContain("R 350");
    expect(svg).toContain("R 600");
    expect(svg).toContain("Fairview");
    expect((svg.match(/<rect/g) ?? []).length).toBe(2); // the failed site has no bar
    const inv = renderToStaticMarkup(<SubsidyChart rows={rows} refs={[350, 600]} threshold={null} lens="investor" />);
    expect(inv).toContain("investor lens");
    expect((inv.match(/<rect/g) ?? []).length).toBe(1);
  });

  it("keeps the axis on the many when one site stands far above them", () => {
    expect(axisTop([1000, 2000, 3000], [350, 600], null)).toBe(3000);
    expect(axisTop([1600, 2200, 2300, 2600, 3100, 3700, 3700, 3800, 3900, 4000, 4500, 5000, 17208, 66406], [350, 600], null)).toBe(5000);
    expect(axisTop([1008, 1427, 1697, 1927, 2294, 2522, 2583, 2595, 2707, 2813, 3219, 3434, 5045, 5270, 5434, 5462, 7119], [350, 600], null)).toBe(7119);
  });

  it("flags cheaper solar home systems and names the fixed point's tariff", () => {
    expect(shsFlag(row({ "shs_below_minigrid@planner": true }), "planner")).toBe("cost less, lower service");
    expect(shsFlag(row({ "shs_below_minigrid@planner": false }), "planner")).toBe("");
    expect(shsFlag(row({}), "planner")).toBe("");
    expect(fixedPointTariff(row({ "fixed_point_tariff_usd_kwh@investor": 1.33 }), "investor")).toBe(1.33);
    expect(fixedPointTariff(row({}), "planner")).toBeNull();
  });

  it("says which engine each row's verdict used", () => {
    expect(engineText(row({ "engine@planner": "preview" }), "planner")).toBe("quick sizing");
    expect(engineText(row({ "engine@planner": "MicroGridsPy" }), "planner")).toBe("MicroGridsPy");
    expect(engineText(row({}), "planner")).toBe("");
  });
});
