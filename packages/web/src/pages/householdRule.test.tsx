// The household rule on Community's Homesteads and households: the choice writes block 2's input,
// the default adds no edit so it lands on the default's run, and the two building rules show their
// warning with the national check.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Study } from "../study";
import type { HouseholdRule } from "../types";
import {
  AREA_KEY,
  HOUSEHOLD_RULES,
  HouseholdRuleBlock,
  HouseholdWarning,
  RULE_KEY,
  WiringSensitivityLine,
  nationalLine,
  noteWords,
  ruleAssumptions,
  ruleNote,
} from "./householdRule";

const study = (assumptions: Record<string, unknown>) =>
  ({ status: { run: { params: { assumptions } } }, rerun: vi.fn() }) as unknown as Study;

const rule = (over: Partial<HouseholdRule>): HouseholdRule => ({
  chosen: "buildings",
  used: "buildings",
  label: "Each building is a household",
  chosen_label: "Each building is a household",
  fallback: false,
  min_area_m2: null,
  counted: null,
  ignored: null,
  households: 298,
  tag: "user",
  note: "Each building is a household, the rule before homesteads",
  warning: "Each building is a household: across Mozambique this rule gives 15.51 million households against 7.50 million",
  national: {
    households: 15506973,
    census_households: 7504760,
    ratio: 2.066,
    census_basis: "the 2017 census grown to 2025 (INE, by district)",
    country: "Mozambique",
  },
  problems: [],
  ...over,
});

describe("the household rule", () => {
  it("offers the three rules in order", () => {
    expect(HOUSEHOLD_RULES.map((r) => r.value)).toEqual(["homesteads", "buildings", "buildings_min_area"]);
  });

  it("writes block 2's input, and the defaults as no edit at all", () => {
    const base = { "block3.plateau": 0.7 };
    expect(ruleAssumptions(base, "buildings")).toEqual({ ...base, [RULE_KEY]: "buildings" });
    expect(ruleAssumptions({ ...base, [RULE_KEY]: "buildings", [AREA_KEY]: 20 }, "homesteads")).toEqual(base);
    expect(ruleAssumptions(base, "buildings_min_area", 20)).toEqual({
      ...base,
      [RULE_KEY]: "buildings_min_area",
      [AREA_KEY]: 20,
    });
    expect(ruleAssumptions(base, "buildings_min_area", 15)).toEqual({ ...base, [RULE_KEY]: "buildings_min_area" });
  });

  it("reads block 2's counts of 1 in the singular", () => {
    // block 2's stored note, as a site with one compound of one building writes it
    const stored =
      "Households from homesteads: 1 households in 1 homesteads of 1 residential buildings: rural and peri-urban buildings chain within their district's calibrated distance (25 to 25 m), at most 8 to a homestead (1 homesteads here dropped by that calibration's draw); 1 institutional compounds (school) carved out first: 1 buildings, 1 of them the customer, none a household";
    expect(noteWords(stored)).toBe(
      "Households from homesteads: 1 household in 1 homestead of 1 residential building: rural and peri-urban buildings chain within their district's calibrated distance (25 to 25 m), at most 8 to a homestead (1 homestead here dropped by that calibration's draw); 1 institutional compound (school) carved out first: 1 building, 1 of them the customer, none a household",
    );
    // other counts read as stored, word for word
    const many = "Households from homesteads: 21 households in 11 homesteads of 31 residential buildings; 2 institutional compounds (school) carved out first: 4 buildings";
    expect(noteWords(many)).toBe(many);
    expect(noteWords("Ignoring small buildings: 1 buildings of at least 15 m2, one household each, and 1 smaller ones not counted")).toBe(
      "Ignoring small buildings: 1 building of at least 15 m2, one household each, and 1 smaller one not counted",
    );
    expect(noteWords("4.1 households")).toBe("4.1 households");
    expect(noteWords(null)).toBe("");
  });

  it("puts a full stop between the note and the national check", () => {
    const line = nationalLine(rule({}));
    expect(ruleNote("Households from homesteads: 1 institutional compounds (school) carved out first", line)).toBe(
      "Households from homesteads: 1 institutional compound (school) carved out first. Across Mozambique this rule gives 15.51 million households against 7.5 million in the 2017 census grown to 2025 (by district), 2.07 times.",
    );
    expect(ruleNote("A note that ends.", null)).toBe("A note that ends.");
    expect(ruleNote("A note", null)).toBe("A note.");
    expect(ruleNote("", null)).toBe("");
    const out = renderToStaticMarkup(
      <HouseholdRuleBlock study={study({})} rule={rule({ chosen: "homesteads", note: "Households from homesteads: 3 households in 1 homesteads" })} />,
    );
    expect(out).toContain("Households from homesteads: 3 households in 1 homestead. Across Mozambique");
  });

  it("shows the national check and the warning", () => {
    expect(nationalLine(rule({}))).toBe(
      "Across Mozambique this rule gives 15.51 million households against 7.5 million in the 2017 census grown to 2025 (by district), 2.07 times.",
    );
    expect(nationalLine(rule({ national: null }))).toBeNull();
    const out = renderToStaticMarkup(<HouseholdWarning rule={rule({})} />);
    expect(out).toContain("How households are counted.");
    expect(out).toContain("15.51 million households");
    expect(renderToStaticMarkup(<HouseholdWarning rule={rule({ warning: null })} />)).toBe("");
  });

  it("shows the wiring sensitivity with its take-up on the run's draws", () => {
    const s = {
      label: "The other buildings of a homestead wired at USD 25 each",
      wiring_extra_building_usd: 25,
      edits: { "block3.wiring_extra_building_usd": 25 },
      basis: "the default wires the main house only",
      connected_p50: 24,
      share_p50: 0.287,
      connected_p50_run: 41,
      share_p50_run: 0.5,
    };
    const out = renderToStaticMarkup(<WiringSensitivityLine study={study({})} s={s} />);
    expect(out).toContain("Sensitivity: The other buildings of a homestead wired at USD 25 each: 24 households connect (29%), against 41 (50%) in this run.");
    expect(out).toContain("add it to the run");
    expect(renderToStaticMarkup(<WiringSensitivityLine study={study({})} s={undefined} />)).toBe("");
  });

  it("marks the rule in force and asks for the area only under the area rule", () => {
    const home = renderToStaticMarkup(<HouseholdRuleBlock study={study({})} rule={rule({ chosen: "homesteads" })} />);
    expect(home).toContain('<button class="on">Households from homesteads</button>');
    expect(home).not.toContain("Smallest building counted");
    const area = renderToStaticMarkup(
      <HouseholdRuleBlock study={study({ [RULE_KEY]: "buildings_min_area", [AREA_KEY]: 20 })} rule={rule({})} />,
    );
    expect(area).toContain('<button class="on">Each building is a household, ignoring small buildings</button>');
    expect(area).toContain("Smallest building counted");
    expect(area).toContain('value="20"');
  });
});
