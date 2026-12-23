import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { CensusCheck, disagrees } from "./censusCheck";

// Community, Homesteads: the census check names the count it checks and links to Baseline, where
// households are counted
describe("the census check", () => {
  const props = { worldpop: 4200, twinPeople: 9100, twinHouseholds: 1950, onBaseline: () => {} };

  it("speaks only where the two counts are far apart", () => {
    expect(disagrees(null)).toBe(false);
    expect(disagrees(1)).toBe(false);
    expect(disagrees(0.5)).toBe(true);
    expect(disagrees(1.7)).toBe(true);
    expect(renderToStaticMarkup(<CensusCheck {...props} ratio={1.1} />)).toBe("");
  });

  it("says which count it checks, in the lexicon's names, and links to Baseline", () => {
    const html = renderToStaticMarkup(<CensusCheck {...props} ratio={0.46} />);
    expect(html).toContain("Population grid puts 4,200 people in the site");
    expect(html).toContain("the tool&#x27;s own count from buildings 9,100: Households (estimated from buildings), 1,950");
    expect(html).toContain("People per household");
    expect(html).toContain("Population grid over the tool&#x27;s count is 0.46");
    // no raw dataset name and no "twin"
    expect(html).not.toMatch(/WorldPop/);
    expect(html).not.toMatch(/\btwin\b/);
    expect(html).toContain("The customers demand runs on are counted on");
    expect(html).toContain('<button class="link">Demand, Baseline</button>');
    // no longer the twin's households as what demand runs on
    expect(html).not.toContain("demand runs on the twin");
  });
});
