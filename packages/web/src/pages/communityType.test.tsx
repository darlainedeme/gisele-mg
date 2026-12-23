import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ofRun } from "../fixtures/example";
import { CommunityTypes, clauseWords, communityTypes, figure, fitWords, metWords, nationalWords, typesStory } from "./communityType";

const types = communityTypes(ofRun("/productive"))!;
const byId = (id: string) => types.find((t) => t.id === id)!;

// a type the example village doesn't show: a national band, and a fit in one case only
const more = communityTypes({
  community_type: [
    {
      archetype_id: "fishing",
      name: "Fishing landing site with cold chain",
      triggered: false,
      triggered_at: { low: true, central: false, high: false },
      strength: 0.4,
      national: { band: "moderate", n: 1000, share_below: 0.6, source: "an invented reference set" },
    },
  ],
})!;

describe("the community types a run stores", () => {
  it("lists the types the site fits first, then by strength", () => {
    expect(types.map((t) => t.id)).toEqual(["trading_centre", "peri_urban", "mining", "agro_hub", "dairy", "fishing", "irrigation"]);
    expect(types.filter((t) => t.fits).map((t) => t.name)).toEqual(["Trading centre"]);
  });

  it("states the finding in plain words", () => {
    expect(typesStory(types)).toBe(
      "The site fits 1 of 7 community types at the central case: Trading centre. Fitting a type means the activities it points to may find customers here, not that a business will succeed.",
    );
  });

  it("words each condition with its figure, its rule and whether it holds", () => {
    expect(byId("trading_centre").clauses.map(clauseWords)).toEqual([
      "A mapped marketplace: yes, needed (met)",
      "Commercial buildings: 5, at least 10 (not met)",
      "Road access (primary, secondary or tertiary): 1, at least 0.3 (met)",
    ]);
    // the engine's stand-ins for "none" in words, and an unknown condition said as such
    expect(figure("fishable_water_km", 99)).toBe("none found");
    expect(figure("industrial_mine_km", 999)).toBe("none confirmed");
    expect(clauseWords(byId("peri_urban").clauses[0])).toBe("Travel time to a town of 10,000: not known, at most 30 min (not known)");
    expect(clauseWords(byId("agro_hub").clauses[1])).toBe("Cropland within 5 km: 19%, at least 30% (not met)");
  });

  it("says where a type fits beyond the central case, and its national band where stored", () => {
    expect(fitWords(byId("trading_centre"))).toBe("Fits in every case");
    expect(fitWords(byId("dairy"))).toBe("Does not fit");
    expect(nationalWords(byId("peri_urban"))).toBeNull();
    expect(fitWords(more[0])).toBe("Fits only in the low case");
    expect(nationalWords(more[0])).toBe("moderate, above 60% of 1000");
    // a type the site does not fit: its conditions counted, each in words on hover
    expect(metWords(byId("agro_hub"))).toBe("1 of 4 conditions met, 1 not known");
    expect(metWords(byId("mining"))).toBe("0 of 1 conditions met");
  });

  it("draws the table with no stored code on the page", () => {
    const html = renderToStaticMarkup(<CommunityTypes types={types} />);
    expect(html).toContain('data-testid="community-types"');
    expect(html.match(/<tr data-fits=/g)).toHaveLength(7);
    // no feature code or archetype id reaches the text (hover titles may name sources)
    const text = html.replace(/title="[^"]*"/g, "");
    expect(text).not.toMatch(/_km|tt_\d|_share|_pctile|peri_urban|agro_hub|staple_processed/);
  });

  it("draws nothing from a run that stores none", () => {
    expect(communityTypes(null)).toBeNull();
    expect(communityTypes({ status: "ready" })).toBeNull();
    expect(communityTypes({ community_type: [] })).toBeNull();
  });
});
