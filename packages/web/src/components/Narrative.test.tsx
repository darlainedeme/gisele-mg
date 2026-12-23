import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { Narrative, narrativeText, TabWords, tabWords, UPTAKE_WORDS } from "./Narrative";

// The narrative block at the top of a sub-page
describe("the narrative block", () => {
  it("fills what the tab shows from the run, then why it matters and what can be changed", () => {
    const t = narrativeText("demand", "who-connects", { n_connect_y1: "360", n_households: "1195" }, null)!;
    // The second pass: the first year, then what the map draws; the later connections drop where
    // the run gives none
    expect(t.shows).toBe(
      "About 360 of 1195 households connect in year 1. The map colours each home by its chance of connecting at the offer. Homes that already look lit stay in by default, since night lights miss most mini-grids.",
    );
    expect(t.why).toMatch(/^Who connects/);
    const html = renderToStaticMarkup(<Narrative page="demand" tab="uptake" values={{}} computing={null} />);
    expect(html).toContain("Why it matters.");
    // nothing filled: no "What this shows" line, never an empty one
    expect(html).not.toContain('data-testid="narrative-shows"');
  });

  it("says the step is still computing, with its time where one is known", () => {
    expect(narrativeText("supply", "sizes", {}, { seconds: 41.6 })!.shows).toBe("Still computing: about 42 seconds.");
    // one second is one second, never "1 seconds"
    expect(narrativeText("supply", "sizes", {}, { seconds: 0.4 })!.shows).toBe("Still computing: about 1 second.");
    expect(narrativeText("supply", "sizes", {}, { seconds: null })!.shows).toBe("Still computing.");
  });

  it("is under 80 words on a tab, and none on a tab the file has no row for or with no room", () => {
    const t = narrativeText("costs", "capital", { capex_usd: "755,798", share_generation: "38%", share_network: "31%" }, null)!;
    expect(`${t.shows} ${t.why} ${t.change}`.split(/\s+/).length).toBeLessThan(80);
    expect(narrativeText("settings", "keys-and-sources", {}, null)).toBeNull();
    expect(narrativeText("business", "the-verdict", {}, null)?.why).toBeTruthy();
  });

  // "uptake" and "who connects" told apart in one sentence, the same on every tab that uses either
  // word, on its own line under the opening, whose own words stay under their cap
  it("tells uptake from who connects on each tab that uses the words, and nowhere else", () => {
    expect(UPTAKE_WORDS).toBe("Uptake is the share of households that would connect at a given price; who connects is the households this run connects, year by year.");
    for (const [page, tab] of [["demand", "uptake"], ["demand", "who-connects"], ["business", "tariff-and-uptake"]] as const) {
      expect(tabWords(page, tab)?.text).toBe(UPTAKE_WORDS);
      const html = renderToStaticMarkup(<TabWords page={page} tab={tab} />);
      expect(html.replace(/<[^>]+>/g, "")).toBe(`Uptake and who connects. ${UPTAKE_WORDS}`);
      expect(renderToStaticMarkup(<Narrative page={page} tab={tab} values={{}} computing={null} />)).not.toContain("Uptake and who connects.");
    }
    for (const [page, tab] of [["demand", "baseline"], ["demand", "price"], ["business", "the-verdict"], ["summary", "the-study-at-a-glance"]] as const) {
      expect(tabWords(page, tab)).toBeNull();
      expect(renderToStaticMarkup(<TabWords page={page} tab={tab} />)).toBe("");
    }
  });
});
