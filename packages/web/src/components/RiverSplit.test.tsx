// A site cut in two by a river: the banner's sentence names the side the network serves and its
// count against the buildings that could connect, and says nothing otherwise.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { RiverSplitBanner, riverSplitOf, riverSplitSentence, type RiverSplit } from "./RiverSplit";

const split: RiverSplit = { buildings: 1317, served_side_buildings: 812, cut_by_water: 505, served_side: "east", split: true };

describe("a site cut in two by a river", () => {
  it("names the served side and its count", () => {
    expect(riverSplitSentence(split)).toBe("A river splits this site. The network serves the east side, 812 of 1317 buildings.");
  });

  it("says nothing when the served side holds 90% or more, or no river cuts the site", () => {
    expect(riverSplitSentence({ ...split, served_side_buildings: 1200, cut_by_water: 117, split: false })).toBeNull();
    expect(riverSplitSentence({ buildings: 1317, served_side_buildings: 1317, cut_by_water: 0, served_side: null, split: false })).toBeNull();
  });

  it("says nothing for a run from before the count", () => {
    expect(riverSplitOf({ status: "computed" })).toBeNull();
    expect(riverSplitOf(undefined)).toBeNull();
    expect(riverSplitSentence(riverSplitOf({ river_split: null }))).toBeNull();
  });

  it("draws the banner from block 7's output", () => {
    const html = renderToStaticMarkup(<RiverSplitBanner study={{ blocks: { block7: { river_split: split } } }} />);
    expect(html).toContain('class="callout"');
    expect(html).toContain("The network serves the east side, 812 of 1317 buildings.");
    expect(renderToStaticMarkup(<RiverSplitBanner study={{ blocks: { block7: { river_split: { ...split, split: false } } } }} />)).toBe("");
  });
});
