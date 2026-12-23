import { describe, expect, it } from "vitest";
import { LEXICON, SPELLINGS, isAcronym, lookup, parseCsv } from "./lexicon";

describe("the lexicon", () => {
  it("reads every row", () => {
    const by = (k: string) => LEXICON.filter((r) => r.kind === k).length;
    expect(LEXICON).toHaveLength(737);
    expect([by("dataset"), by("term"), by("unit"), by("tag"), by("citation"), by("strip")]).toEqual([80, 606, 17, 5, 26, 3]);
    for (const r of LEXICON) {
      // the dotted-field strip row names no spelling of its own
      expect(r.internal.length + r.also.length, JSON.stringify(r)).toBeGreaterThan(0);
      expect(r.hover).not.toMatch(/—/);
      if (r.kind !== "strip") expect(r.reader.length, r.internal.join()).toBeGreaterThan(0);
    }
  });

  it("names each field in reader words, and the dotted field once", () => {
    expect(lookup("run.supply_engine")?.reader).toBe("Detailed sizing for the reported result");
    expect(lookup("block5.plot_fit_loop")?.reader).toBe("Size the plot for the sized solar array");
    expect(lookup("appsi_highs")?.reader).toBe("Optimisation solver");
    expect(lookup("nasa-power")?.reader).toBe("Hour-by-hour sunshine (NASA), backup");
    expect(LEXICON.filter((r) => r.internal.includes("block6.energy_kwh.network_losses")).map((r) => r.kind)).toEqual(["term"]);
  });

  it("keeps the roadmap's ten names as written", () => {
    expect(lookup("gridfinder")?.reader).toBe("Predicted lines (estimated from night lights)");
    expect(lookup("MicroGridsPy")?.reader).toBe("Detailed sizing");
    expect(lookup("HREA")?.reader).toBe("Estimated share of homes with light");
    expect(lookup("RiverATLAS")?.reader).toBe("Global river data");
    expect(lookup("GHSL")?.reader).toBe("Settlement type (EU global map)");
    expect(lookup("SMOD")?.hover).toContain("city, town or rural");
  });

  it("parses quotes and escaped quotes", () => {
    expect(parseCsv('a,"b, c","say ""hi"""\nd,,e\n')).toEqual([
      ["a", "b, c", 'say "hi"'],
      ["d", "", "e"],
    ]);
  });

  it("finds the longest spelling first, and tells an acronym from a word", () => {
    const i = (t: string) => SPELLINGS.findIndex((s) => s.text === t);
    expect(i("GHS-SMOD")).toBeLessThan(i("SMOD"));
    expect(isAcronym("LCOE")).toBe(true);
    expect(isAcronym("PS6")).toBe(true);
    expect(isAcronym("kWp")).toBe(true);
    expect(isAcronym("gridfinder")).toBe(false);
  });
});
