import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { Narrative } from "./components/Narrative";
import { FINDINGS, citation, findingFor } from "./content/studies";
import { LEXICON } from "./lexicon";
import { rowsFor } from "./narrative";
import { READER_RULE } from "./readerRule";
import { SplitWhy } from "./pages/Demand";
import type { Value } from "./types";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
vi.mock("./map/MapView", () => ({ siteLayer: () => [] }));
vi.mock("./pages/maps", () => ({ Legend: () => null, usePageMap: () => null }));

const words = (s: string) => s.split(/\s+/).filter(Boolean).length;

// Demand's Price and Who connects: each opens with what the studies behind it found, the checked
// words, its sources in the popover
describe("What the studies found", () => {
  it("is on Price (Price and uptake's first tab) and Who connects", () => {
    expect(FINDINGS.map((f) => `${f.page}/${f.tab}`)).toEqual(["demand/price", "demand/who-connects"]);
    expect(findingFor("demand", "price")?.text).toMatch(/^In a rural Kenyan grid experiment, far fewer households signed up/);
    expect(findingFor("demand", "who-connects")?.text).toMatch(/The first-year and later figures here are estimates for the study area\.$/);
    expect(findingFor("demand", "uptake")).toBeNull();
    expect(findingFor("demand", "baseline")).toBeNull();
  });

  it("names no paper or step number in the text, and keeps each block under 170 words, filled at its longest", () => {
    // each slot at its longest: a fee where there is one, the counts with their thousands
    const longest = { tariff_usd: "0.104", fee_text: "a connection fee of USD 20", wiring_usd: "115", n_connect_y1: "360", n_households: "1,195" };
    for (const f of FINDINGS) {
      expect(f.text).not.toMatch(/\(\d{4}\)|et al|Wolfram|CrossBoundary|—/);
      for (const { pattern } of READER_RULE) expect(f.text).not.toMatch(pattern);
      const html = renderToStaticMarkup(<Narrative page={f.page} tab={f.tab} values={longest} computing={null} />);
      const text = html.replace(/<button[^>]*>Sources<\/button>/, "").replace(/<[^>]+>/g, " ");
      // The second pass raised Demand's rows to 130 words; with the studies' opener in the place of
      // Why it matters, a block stays under 170 (Who connects: 152)
      expect(words(text), `${f.tab}: ${text}`).toBeLessThan(170);
      // the studies stand in for Why it matters
      expect(html).not.toContain("Why it matters.");
    }
  });

  it("says on Price what the price does here, by default, and points to Uptake", () => {
    const t = findingFor("demand", "price")?.text ?? "";
    expect(t).toContain("Here, by default, the price sets who connects and which service level each household can afford, not how much a connected household uses");
    expect(t).toContain("the Uptake tab shows who connects at it");
    // the use sentence and its tariff study are gone
    expect(t).not.toMatch(/Tanzanian|used more electricity/);
  });

  it("names its citations by the lexicon's keys, each a citation row the lexicon holds", () => {
    expect(FINDINGS.map((f) => f.cites)).toEqual([["LMW20"], ["CBL23"]]);
    for (const f of FINDINGS) for (const key of f.cites) expect(citation(key, LEXICON), key).not.toBeNull();
    expect(citation("LMW20", LEXICON)).toEqual({
      key: "LMW20",
      name: "Lee, Miguel and Wolfram (2020)",
      title: "Experimental Evidence on the Economics of Rural Electrification, Journal of Political Economy 128(4), 1523-1565. https://doi.org/10.1086/705417",
    });
    expect(citation("CBL23", LEXICON)?.name).toBe("CrossBoundary Mini-Grid Innovation Lab (June 2023)");
    expect(citation("NOPE", LEXICON)).toBeNull();
  });

  it("draws the line under what the tab shows, its sources folded behind a button", () => {
    const html = renderToStaticMarkup(<Narrative page="demand" tab="price" values={{ tariff_usd: "0.104", fee_text: "no connection fee", wiring_usd: "115" }} computing={null} />);
    expect(html).toContain('data-testid="narrative-found"');
    expect(html).toContain("<b>What the studies found.</b> In a rural Kenyan grid experiment");
    expect(html).toContain('aria-expanded="false">Sources</button>');
    expect(html).toContain("<b>What you can change.</b> Change the tariff, the connection fee, the instalments or the wiring price below.");
    // the sources open on the press, so a reader never meets a paper's name in the text
    expect(html).not.toContain("Lee, Miguel and Wolfram");
    expect(html.indexOf("narrative-shows")).toBeLessThan(html.indexOf("narrative-found"));
    // a tab with no studies keeps Why it matters
    const uptake = renderToStaticMarkup(<Narrative page="demand" tab="uptake" values={{ tariff_usd: "0.104", uptake_share: "50%" }} computing={null} />);
    expect(uptake).not.toContain("narrative-found");
    expect(uptake).toContain("Why it matters.");
  });
});

describe("Price's sentence", () => {
  it("names the offer's tariff, its fee or none, and its wiring", async () => {
    const { fill } = await import("./narrative");
    const [row] = rowsFor("demand", "price");
    // The second pass: the table the tab draws follows; the tariff's role drops where the run's
    // mode is not known
    const table = " The table gives each service level, from lights and phone charging upward, with its energy a week, its price a month and the share of connected households on it.";
    expect(fill(row.shows, { tariff_usd: "0.104", fee_text: "no connection fee", wiring_usd: "115" })).toBe(`The offer: USD 0.104 per kWh, no connection fee, house wiring at USD 115.${table}`);
    expect(fill(row.shows, { tariff_usd: "0.25", fee_text: "a connection fee of USD 20", wiring_usd: "145", offer_role: "the price charged, and the Business model page reports the gap at it" })).toBe(
      `The offer: USD 0.25 per kWh, a connection fee of USD 20, house wiring at USD 145. This tariff is the price charged, and the Business model page reports the gap at it.${table}`,
    );
  });
});

describe("The female- and male-headed split", () => {
  const v = (status: string, value: number | null): Value => ({ value, unit: null, tag: null, status, sources: [], band: null, note: null }) as unknown as Value;

  it("says why it is there, and that the run has no figure while it has none", () => {
    const none = renderToStaticMarkup(<SplitWhy split={v("not_yet", null)} />);
    expect(none).toContain("shows whether households headed by women connect, choose a service level and would pay as households headed by men do");
    expect(none).toContain("so this run has no figure yet");
    const has = renderToStaticMarkup(<SplitWhy split={v("computed", 0.31)} />);
    expect(has).not.toContain("no figure yet");
  });
});
