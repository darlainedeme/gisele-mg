import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { LENS_HELP, LENS_MECHANICS, SCENARIO_HELP, SwitchHelp } from "./components/SwitchHelp";

// The top bar's two switches explained, three sentences each
describe("the top bar's switch help", () => {
  it("gives three sentences for each switch", () => {
    expect(SCENARIO_HELP).toHaveLength(3);
    expect(LENS_HELP).toEqual([
      "The planner asks what it costs to serve everyone.",
      "The investor asks which customers are cost-effective to serve.",
      "The gap between the two networks is the part of the village that needs public money.",
    ]);
    for (const s of [...SCENARIO_HELP, ...LENS_HELP, LENS_MECHANICS]) {
      expect(s).not.toMatch(/—/);
      expect(s).not.toMatch(/block \d|#\d/);
    }
  });

  it("is a closed button until pressed, named for a screen reader", () => {
    const html = renderToStaticMarkup(<SwitchHelp label="What low, central and high mean" lines={SCENARIO_HELP} />);
    expect(html).toContain('aria-label="What low, central and high mean"');
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain("switchhelp-box");
  });
});
