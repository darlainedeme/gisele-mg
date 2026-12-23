import { describe, expect, it } from "vitest";
import { SPELLINGS, isAcronym } from "./lexicon";
import { hintOf, hinted, termsIn } from "./termHints";

// The acronyms and raw dataset names a page leaves explain themselves
describe("term hints", () => {
  const found = (text: string) => termsIn(text).map((t) => t.text);

  it("finds the roadmap's acronyms and a raw dataset name", () => {
    expect(found("The SMOD class is rural; PS6 applies; the LCOE is 0.41 USD/kWh")).toEqual(["SMOD", "PS6", "LCOE", "USD/kWh"]);
    expect(found("a gridfinder line alone never counts")).toEqual(["gridfinder"]);
    expect(found("140 CCG units nearby")).toEqual(["CCG units"]);
  });

  it("takes the longest spelling, and never a part of a longer word", () => {
    expect(found("GHS-SMOD reads it as rural")).toEqual(["GHS-SMOD"]);
    expect(found("a 0.5 MVA transformer, a help page, an LPG cooker")).toEqual(["MVA"]);
    expect(found("MV and LV lines; PV-diesel hybrid; P10 to P90")).toEqual(["MV", "LV", "PV", "P10", "P90"]);
    expect(found("O&M a year")).toEqual(["O&M"]);
  });

  it("finds part B's code names left in a line, whole, and none inside a longer one", () => {
    expect(found("rbf USD 519 a connection; the buy_down is the rest")).toEqual(["USD", "buy_down"]);
    expect(found("Grid arriving (run.as_of_year) on the map")).toEqual(["run.as_of_year"]);
    expect(found("a buy_downs list and xbuy_down")).toEqual([]);
    const [b] = termsIn("the buy_down");
    expect(hintOf(b.text, b.row).name).toBe(b.row.reader);
  });

  it("gives each term where it starts and ends", () => {
    const [t] = termsIn("the LCOE here");
    expect([t.at, t.end, "the LCOE here".slice(t.at, t.end)]).toEqual([4, 8, "LCOE"]);
  });

  it("explains electrical units and file formats wherever they remain in the text", () => {
    expect(found("The 33 kV line carries 25 kW and delivers 350 kWh at 0.98 pu. Download the CSV.")).toEqual([
      "kV", "kW", "kWh", "pu", "CSV",
    ]);
    const [unit] = termsIn("0.25 USD/kWh");
    expect(hintOf(unit.text, unit.row).name).toBe("US dollars per kilowatt-hour");
  });

  it("leaves plain words and phrases alone", () => {
    expect(found("the cost of capital, medium voltage and the preview")).toEqual([]);
    for (const s of SPELLINGS.filter(hinted)) {
      if (/\s/.test(s.text)) expect(s.text.split(/\s+/).some(isAcronym), s.text).toBe(true);
    }
  });

  it("says the reader's name first, then the explanation", () => {
    const [smod] = termsIn("SMOD");
    expect(hintOf(smod.text, smod.row)).toEqual({
      name: "Settlement type (EU global map)",
      text: "Whether each square kilometre is city, town or rural, from its population and built-up area.",
    });
    const [ps6] = termsIn("PS6");
    expect(hintOf(ps6.text, ps6.row).name).toBe("Lender standard 6: nature");
  });

  it("has an explanation for every term it finds", () => {
    for (const s of SPELLINGS.filter(hinted)) {
      expect(s.row.hover.length, s.text).toBeGreaterThan(0);
      expect(s.row.hover, s.text).not.toMatch(/—/);
    }
  });
});
