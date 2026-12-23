// How this place has changed: the year chart draws the join and the first-lit year, projections
// hollow, and the pyramid women to the right.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
vi.mock("./api", () => ({ api: { history: vi.fn() }, apiHost: "test", apiUrl: (p: string) => p }));

import { YearChart } from "./components/charts";
import { PyramidChart } from "./charts/kit";
import { pyramidTitle } from "./pages/History";
import { NEVER_LIT, yearColor } from "./history";

describe("the history charts", () => {
  it("marks the join and the first lit year, and shades the overlap", () => {
    const html = renderToStaticMarkup(
      <YearChart
        series={[
          { label: "Li", points: [1992, 2000, 2024].map((year) => ({ year, value: year > 2010 ? 20 : 0 })), color: "--oi-blue" },
          { label: "Black Marble", points: [2014, 2025].map((year) => ({ year, value: 19 })), color: "--oi-orange", dashed: true },
        ]}
        yLabel="mean DN"
        marks={[
          { x: 2024.5, label: "join: Li to 2024, Black Marble after" },
          { x: 2023, label: "first lit 2023" },
        ]}
        spans={[{ from: 2014, to: 2024, label: "both series" }]}
      />,
    );
    expect(html).toContain("join: Li to 2024, Black Marble after");
    expect(html).toContain("first lit 2023");
    expect(html).toContain("both series");
    expect(html).toContain('stroke-dasharray="4 3"');
  });

  it("draws projected epochs hollow and gaps as breaks", () => {
    const html = renderToStaticMarkup(
      <YearChart
        series={[
          {
            label: "GHSL",
            points: [
              { year: 2020, value: 5 },
              { year: 2025, value: 6 },
              { year: 2030, value: null },
            ],
            color: "--oi-blue",
            dots: true,
            hollowFrom: 2025,
          },
        ]}
        yLabel="ha"
      />,
    );
    expect(html.match(/<circle/g)?.length).toBe(2);
    expect(html).toContain("var(--bg)");
  });

  // People's pyramid is the kit's, its values on hover and tap, its title the finding
  it("puts men left and women right in the pyramid, each band's people on hover and tap", () => {
    const html = renderToStaticMarkup(<PyramidChart title="t" groups={[{ age: "0", female: 10, male: 12 }, { age: "90+", female: 1, male: 0.5 }]} />);
    expect(html.indexOf(">men<")).toBeGreaterThan(-1);
    expect(html.indexOf(">women<")).toBeGreaterThan(-1);
    expect(html).toContain("90+");
    expect(html).toContain('data-tip="Age 0: 12 men, 10 women"');
    expect(html).toContain('data-tip="Age 90+: 1 men, 1 women"');
    // the youngest at the bottom: the last band drawn
    expect(html.lastIndexOf(">0</text>")).toBeGreaterThan(html.indexOf(">90+</text>"));
    expect(html).toContain("Download data (CSV)");
    expect(pyramidTitle("47%", 2025)).toBe("47% of the people here are under 15, 2025");
    expect(pyramidTitle(null, 2025)).toBe("Age pyramid, 2025");
  });

  it("colours never-lit buildings grey and early ones darkest", () => {
    expect(yearColor(null, 2013, 2020)).toEqual(NEVER_LIT);
    const early = yearColor(2013, 2013, 2020);
    const late = yearColor(2020, 2013, 2020);
    expect(early.reduce((a, b) => a + b)).toBeLessThan(late.reduce((a, b) => a + b));
  });
});
