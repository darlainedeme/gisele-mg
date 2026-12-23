import { describe, expect, it } from "vitest";
import { AS_OF_NOTE, hitName, studyName, suggestedName } from "./newStudy";

// A new study cannot start without a name, and "As of" says what it does
describe("a new study's name", () => {
  it("is the one typed, else the one suggested, else none", () => {
    expect(studyName("  Riverbend  ", "Crossroads")).toBe("Riverbend");
    expect(studyName("", "Crossroads")).toBe("Crossroads");
    expect(studyName("   ", null)).toBeNull();
  });

  it("takes a search hit's own name, else the first part of its address", () => {
    expect(hitName({ name: "Millbrook", display_name: "Millbrook, Zambézia, Mozambique" })).toBe("Millbrook");
    expect(hitName({ name: "", display_name: "Funhalouro, Inhambane, Mozambique" })).toBe("Funhalouro");
    expect(hitName({ name: null, display_name: "" })).toBeNull();
  });

  it("suggests a district, else a province, only for a study with no name", () => {
    expect(suggestedName({ name: null, admin2: "Funhalouro", admin1: "Inhambane" })).toBe("Funhalouro");
    expect(suggestedName({ name: "", admin2: null, admin1: "Zambézia" })).toBe("Zambézia");
    expect(suggestedName({ name: "Riverbend", admin2: "Funhalouro" })).toBeNull();
    expect(suggestedName({ name: null })).toBeNull();
  });
});

describe("As of", () => {
  it("says which sources follow it and what a year before 2013 reads, in one short note", () => {
    expect(AS_OF_NOTE).toContain("night lights (2013 to 2020)");
    expect(AS_OF_NOTE).toContain("Every other layer is read as it is today");
    expect(AS_OF_NOTE).not.toMatch(/optional|—/);
    expect(AS_OF_NOTE.split(/\s+/).length).toBeLessThan(80);
  });
});
