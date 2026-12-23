// Site details' row notes in a reader's words: the notes both recordings carry, with no dataset
// code, id or spec number left

import { describe, expect, it } from "vitest";
import { cardRows, plainSiteNote } from "./siteCard";
import type { SiteCard } from "../types";

describe("Site details' row notes", () => {
  it("name the settlement type map, not its code", () => {
    expect(plainSiteNote("GHSL SMOD code 22, epoch 2020")).toBe("from the 2020 settlement type map");
    expect(plainSiteNote("class 22 on the settlement type map, 2020")).toBe("from the 2020 settlement type map");
  });
  it("keeps the settlement type while leaving record identifiers out of the details", () => {
    const labels = cardRows({} as SiteCard).map(([label]) => label);
    expect(labels).toContain("Settlement type");
    expect(labels).not.toContain("Settlement atlas record");
    expect(labels).not.toContain("District code (library)");
  });
  it("drop the census crosswalk's ids and the step numbers", () => {
    expect(
      plainSiteNote("the census district, matched through the household library; Overture division 00000000-0000-0000-0000-000000000001"),
    ).toBe("the census district, matched through the household library");
    expect(plainSiteNote("road buffer default")).toBe("the default road buffer");
    expect(plainSiteNote("the open footprints whose centre lies in the polygon, as block 2 takes them")).toBe(
      "the open footprints whose centre lies in the polygon, as the buildings step takes them",
    );
  });
  it("leaves a plain note as it is", () => {
    expect(plainSiteNote("Riverbend (North), overlap 100% of the smaller area")).toBe("Riverbend (North), overlap 100% of the smaller area");
  });
});
