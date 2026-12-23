// Context's Flags as status cards, read from the example's flags.
import { describe, expect, it } from "vitest";
import { FLAG_MEANING } from "./content/flagWords";
import { ofRun } from "./fixtures/example";
import { cardFlags, flagMeaning, flagStatus, plainEvidence, plainHover } from "./flagCards";
import type { Flag } from "./types";

describe("a flag's evidence in plain words", () => {
  it("drops the map id and the coordinates, and gives a distance to one decimal", () => {
    expect(
      plainEvidence(
        "mapped connection point (the headline distance): 132.617 km to the OSM-mapped 110 kV substation 'Eastfield' (osm:00000000-0000-0000-0000-000000000000) at 1.00000, 2.00000",
        "yes",
      ),
    ).toBe("Mapped connection point (the distance shown at the top): 132.6 km to the mapped (crowdsourced) 110 kV substation 'Eastfield'");
  });

  it("names a source by the lexicon's words, never its raw name: each flag's first line", () => {
    const lines: [string, string, string][] = [
      ["0% of buildings lit in HREA 2020", "no", "0% of buildings lit in 2020 (Estimated share of homes with light)"],
      ["54% of buildings lit in HREA 2020", "no", "54% of buildings lit in 2020 (Estimated share of homes with light)"],
      ["no protected area of Overture or OSM within 1 km", "no", "No protected area on the open maps within 1 km"],
      // one bracket, not two
      ["gridfinder predicted (sensitivity): 6.465 km to a modelled MV line", "yes", "Predicted from night lights, an estimate used as a sensitivity: 6.5 km to a modelled MV line"],
      ["no gridfinder predicted MV line within 100 m", "no", "No MV line predicted from night lights (an estimate) within 100 m"],
      ["no OSM-mapped power line within 100 m", "no", "No mapped (crowdsourced) power line within 100 m"],
    ];
    for (const [raw, state, plain] of lines) {
      expect(plainEvidence(raw, state)).toBe(plain);
      expect(plain).not.toMatch(/\b(OSM|Overture|HREA|gridfinder|headline distance)\b/);
    }
  });

  it("never says yes beside 0% of the site: a sliver reads under 1%", () => {
    expect(plainEvidence("Riverbend Forest Reserve (nature reserve): 0% of the site", "yes")).toBe(
      "Riverbend Forest Reserve (nature reserve): under 1% of the site",
    );
    expect(plainEvidence("no protected area of Overture or OSM within 1 km", "no")).toBe("No protected area on the open maps within 1 km");
  });
});

describe("a flag's status and meaning", () => {
  it("reads yes as a reason to check, no as clear, anything else as not known yet", () => {
    expect(flagStatus("yes")).toEqual({ word: "Yes", kind: "check" });
    expect(flagStatus("no")).toEqual({ word: "No", kind: "clear" });
    expect(flagStatus("likely")).toEqual({ word: "Likely", kind: "check" });
    expect(flagStatus("not_yet_computed")).toEqual({ word: "Not known yet", kind: "unknown" });
  });

  it("never says \"to check\", which reader mode reads as \"to be confirmed\"", () => {
    expect(flagMeaning("protected_area", "no")).toBe("Nothing needs checking.");
    for (const states of Object.values(FLAG_MEANING)) for (const m of Object.values(states)) expect(m).not.toMatch(/\bto check\b/);
  });

  it("says what each flag means, and nothing for a flag it doesn't know", () => {
    expect(flagMeaning("already_electrified", "no")).toBe("A mini-grid here would be first access.");
    expect(flagMeaning("grid_arriving", "not_yet_computed")).toBe("The country's grid-arrival rules are not in the tool yet.");
    expect(flagMeaning("grid_location_uncertain", "yes")).toBe("The grid's distance is a range: check the nearest line on the ground.");
    expect(flagMeaning("protected_area", "yes")).toBe("Check the protected area's boundary on the ground before siting the plant.");
    expect(flagMeaning("something_new", "yes")).toBeNull();
  });
});

// A card's hover carries the same plain evidence as the card, every line of it, with no map id,
// coordinate or raw source name
describe("a flag card's hover", () => {
  it("reads every line of the example's plainly", () => {
    // a flag no source could answer keeps the step's own line
    const flags = (ofRun("/blocks/block1").flags as Flag[]).filter((f) => f.state !== "undetermined");
    expect(flags.length).toBeGreaterThan(0);
    for (const f of flags) {
      const hover = plainHover(f.evidence, f.state);
      expect(hover.split("\n")).toHaveLength(f.evidence.length);
      expect(hover, f.key).not.toMatch(/\bosm:|-?\d+\.\d{4,}, -?\d+\.\d{4,}|\b(OSM|Overture|HREA|gridfinder|DRE Atlas)\b|headline distance|\) \(/);
    }
  });
});

describe("one card for the protected area", () => {
  const f = (key: string, state: string, evidence: string[]): Flag => ({ key, label: key === "protected_area" ? "Protected area" : "Inside a protected area", state, tag: null, evidence });

  it("merges the two into one yes card, its first line the area and the share inside it", () => {
    const raw = [
      f("already_electrified", "no", ["54% of buildings lit in HREA 2020"]),
      f("protected_area", "yes", ["Riverbend Forest Reserve overlaps the site"]),
      f("inside_protected_area", "yes", ["Riverbend Forest Reserve (nature reserve): 0% of the site"]),
    ];
    const cards = cardFlags(raw);
    expect(cards.map((c) => c.key)).toEqual(["already_electrified", "protected_area"]);
    const card = cards[1];
    expect(card.label).toBe("Protected area");
    expect(card.state).toBe("yes");
    expect(plainEvidence(card.evidence[0], card.state)).toBe("Riverbend Forest Reserve (nature reserve) overlaps the site: under 1% of the site lies inside it");
    // the hover keeps the share line, read plainly, and drops the line the first one repeats
    expect(plainHover(card.evidence, card.state).split("\n")).toEqual([
      "Riverbend Forest Reserve (nature reserve) overlaps the site: under 1% of the site lies inside it",
      "Riverbend Forest Reserve (nature reserve): under 1% of the site",
    ]);
    expect(plainHover(card.evidence, card.state)).not.toMatch(/\b0% of the site/);
  });

  it("leaves one card as it is", () => {
    const raw = [f("protected_area", "no", ["no protected area of Overture or OSM within 1 km"])];
    expect(cardFlags(raw)).toEqual(raw);
  });

  it("takes the stronger state, and a share above 0 as it is", () => {
    const [card] = cardFlags([f("protected_area", "no", ["no protected area of Overture or OSM within 1 km"]), f("inside_protected_area", "yes", ["Gorongosa (national park): 12.5% of the site"])]);
    expect(card.state).toBe("yes");
    expect(card.evidence[0]).toBe("Gorongosa (national park) overlaps the site: 12.5% of the site lies inside it");
  });
});
