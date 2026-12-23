import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SupplyCurve } from "./components/SupplyCurve";
import { programmeAnswer } from "./answers";
import { curve, readOff, type Ask } from "./programme";

const steps = curve([[2, 3], [2.5, 2], [2.5, 2]].map(([subsidy, connections], i) => ({
  n: i + 1,
  name: `synthetic site ${i + 1}`,
  status: "done",
  "subsidy_at_affordable_usd@planner": subsidy,
  "connections_at_affordable@planner": connections,
})));
const ask: Ask = { kind: "budget", usd: 10 };

describe("the programme's exact allocation display", () => {
  it("shades separate selected sites and removes the prefix cutoff line", () => {
    const read = readOff(steps, ask, "need", "exact");
    const html = renderToStaticMarkup(<SupplyCurve steps={steps} refs={[]} read={read} ask={ask} allocationPolicy="exact" />);
    const area = /<path d="([^"]+)" style="fill:var\(--oi-blue\)/.exec(html)![1];
    expect(area.match(/M/g)).toHaveLength(2);
    expect(area).not.toContain("M48,"); // the skipped first site's left edge
    expect(html).toContain("USD 10 buys all 4 connections at 2 sites, USD 0 left");
    expect(html).not.toContain("stroke:var(--user)");
    const prefix = renderToStaticMarkup(<SupplyCurve steps={steps} refs={[]} read={readOff(steps, ask)} ask={ask} />);
    expect(prefix).toContain("stroke:var(--user)");
  });

  it("describes the optimum without calling it the cheapest prefix", () => {
    const read = readOff(steps, ask, "need", "exact");
    const html = renderToStaticMarkup(<>{programmeAnswer(3, 2, read.connections, ask, "need", read.left, "exact")}</>);
    expect(html).toContain("USD 10 funds 2 of 3 sites, maximising whole connections: 4, USD 0 left");
    expect(html).not.toContain("cheapest");
    const prefix = renderToStaticMarkup(<>{programmeAnswer(3, 1, 3, ask, "need", 4)}</>);
    expect(prefix).toBe("Public money, each site paid its need: USD 10 takes the 1 cheapest of 3 sites, all 3 of their connections, USD 4 left.");
  });

  it("says a funded site's surplus beside what is paid", () => {
    const one = renderToStaticMarkup(<>{programmeAnswer(4, 2, 18, { kind: "budget", usd: 4800 }, "need", 3800, "prefix", 1, 420)}</>);
    expect(one).toBe(
      "Public money, each site paid its need: USD 4,800 takes the 2 cheapest of 4 sites, all 18 of their connections, USD 3,800 left. One of them needs no subsidy and is paid nothing: its surplus of USD 420 funds no other site.",
    );
    const two = renderToStaticMarkup(<>{programmeAnswer(4, 4, 43, { kind: "budget", usd: 6500 }, "need", 0, "exact", 2, 900)}</>);
    expect(two).toContain("2 of them need no subsidy and are paid nothing: their surplus of USD 900 funds no other site.");
  });
});
