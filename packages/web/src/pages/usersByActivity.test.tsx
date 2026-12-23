import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ofRun } from "../fixtures/example";
import { activityNames, planYears, usersByActivity, usersTrendLine } from "../productiveView";
import type { Rec } from "./common";

vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

const plan = ofRun<Rec & { by_year: Record<string, Rec> }>("/productive");
const b = ofRun<Rec>("/blocks/block4");

describe("users by activity, year by year", () => {
  it("rebuilds every year's users from the plan, as the run counts them", () => {
    const years = planYears(plan as unknown as Rec)!;
    expect(years).toHaveLength(20);
    expect(years.map((y) => y.users).slice(0, 6)).toEqual([17, 29, 35, 36, 37, 37]);
    // year 1: 1 placed, 6 household businesses, 6 found, 4 machines
    const y1 = years[0];
    expect([Object.values(y1.placed).reduce((s, n) => s + n, 0), y1.entrepreneurs, y1.found, y1.machines]).toEqual([1, 6, 6, 4]);
  });

  it("stacks to each year's users, household businesses in their own colour", () => {
    const years = planYears(plan as unknown as Rec)!;
    const { categories, series } = usersByActivity(years, activityNames(b));
    expect(categories[0]).toBe("1");
    for (let i = 0; i < years.length; i++) expect(series.reduce((s, x) => s + x.values[i], 0)).toBe(years[i].users);
    expect(series.find((s) => s.label === "Household businesses")?.color).toBe("--oi-purple");
    expect(series[0].label).toBe("Found today");
    // the most placed activity by its name from the run's loads, never its id
    expect(series[1].label).toBe("Carpentry workshop");
    expect(series.map((s) => s.label).join(" ")).not.toMatch(/_/);
  });

  it("says how the users change in one sentence", () => {
    expect(usersTrendLine(planYears(plan as unknown as Rec)!)).toBe("Productive users rise from 17 in year 1 to 37 in year 5, then stay level.");
  });

  it("draws no split the run didn't make", () => {
    expect(planYears(null)).toBeNull();
    expect(planYears({ by_year: {} } as Rec)).toBeNull();
    // a year whose parts don't add up to its users
    const broken = { ...plan, by_year: { ...plan.by_year, "1": { ...plan.by_year["1"], users: 18 } } };
    expect(planYears(broken as unknown as Rec)).toBeNull();
  });

  it("renders the chart with the machines named in words", async () => {
    const { UsersByActivity } = await import("./ProductiveRedesign");
    const html = renderToStaticMarkup(<UsersByActivity years={planYears(plan as unknown as Rec)!} b={b} plan={plan as unknown as Rec} />);
    expect(html).toContain("Productive users by activity, year by year");
    expect(html).toContain("Productive users rise from 17 in year 1 to 37 in year 5, then stay level.");
    expect(html).toContain("hammer mill (maize, sorghum)");
    expect(html).not.toMatch(/hammer_mill|population:/);
  });
});
