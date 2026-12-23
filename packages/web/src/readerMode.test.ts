import { describe, expect, it } from "vitest";
import { SEAM, hasLabel, hasName, hasReference, readerText, readerTracked, tracked } from "./readerMode";

const named = (s: string) => readerTracked(tracked(s), true).text;

describe("readerText", () => {
  it("leaves a text with no step number as it is", () => {
    const s = "Wind never counts toward the night-time power the system must guarantee.";
    expect(readerText(s)).toBe(s);
  });

  it("reads a tariff's block as a band", () => {
    expect(readerText("ARENE's EDM domestic tariff, first block 0 to 300 kWh, MZN 6.63/kWh")).toBe(
      "ARENE's EDM domestic tariff, first band 0 to 300 kWh, MZN 6.63/kWh",
    );
  });

  it("names a step by its page", () => {
    expect(readerText("block 7 may need an MV backbone")).toBe("the Network step may need an MV backbone");
    expect(readerText("Block 0 counts the polygon's buildings")).toBe("The Site step counts the polygon's buildings");
    // inside a sentence a capital "Block" reads "the"
    expect(readerText("Meadow is 2.6 km from the rest, more than the 1.8 km Block 7 can join. Block 7 builds one network.")).toBe(
      "Meadow is 2.6 km from the rest, more than the 1.8 km the Network step can join. The Network step builds one network.",
    );
  });

  it("is idempotent and leaves no step number", () => {
    for (const s of ["first block 0 to 300 kWh", "blocks 8 and 9 read it; block 6 sizes it (block 3's load)"]) {
      const once = readerText(s);
      expect(hasReference(once), once).toBe(false);
      expect(readerText(once)).toBe(once);
    }
  });
});

describe("readerTracked", () => {
  it("gives each kept character its origin, so each text node keeps its own share", () => {
    const nodes = ["Speed 🌞 is low (", "block 5", "). It stays."];
    const joined = nodes.join(SEAM);
    const out = readerTracked(tracked(joined));
    expect(out.from).toHaveLength(out.text.length);
    const share = (k: number) => {
      const lo = nodes.slice(0, k).join(SEAM).length + (k ? 1 : 0);
      return Array.from({ length: out.text.length }, (_, i) => i)
        .filter((i) => out.from[i] >= lo && out.from[i] < lo + nodes[k].length && out.text[i] !== SEAM)
        .map((i) => out.text[i])
        .join("");
    };
    expect(share(0)).toBe("Speed 🌞 is low (");
    expect(share(1)).toBe("the Site and resource step");
    expect(share(2)).toBe("). It stays.");
  });
});

// the lexicon's names, where a reader reads them
describe("the lexicon's names in reader mode", () => {
  it("drops a line's source from its bracket, which the hover and the sources list carry", () => {
    expect(named("MV line, predicted (gridfinder, estimate)")).toBe("MV line, predicted (estimate)");
    expect(named("HV line (OSM)")).toBe("HV line");
    expect(named("0% of buildings lit (HREA 2020)")).toBe("0% of buildings lit");
  });

  it("calls the two sizing engines by the names a reader knows", () => {
    expect(named("MicroGridsPy")).toBe("Detailed sizing");
    expect(named("MicroGridsPy sizing: done in 2 min 48 s")).toBe("The detailed sizing: done in 2 min 48 s");
    expect(named("MicroGridsPy's sizing moves the verdict's figures.")).toBe("The detailed sizing moves the verdict's figures.");
    expect(named("costed again: MicroGridsPy re-costs the verdict")).toBe("costed again: the detailed sizing re-costs the verdict");
    // the engine's repository in a bracket goes, as a dataset's source does
    expect(named("The detailed sizing's own objective counts 271,947 USD. MicroGridsPy 2.1 (github.com/MicroGridsPy/MicroGridsPy, commit 1838a6c).")).toBe(
      "The detailed sizing's own objective counts 271,947 USD. The detailed sizing 2.1.",
    );
    expect(named("The preview solves the design year hour by hour")).toBe("The quick sizing solves the design year hour by hour");
    expect(named("productive use v2's three preview pages")).toBe("productive use v2's three preview pages");
    expect(named("preview")).toBe("Quick sizing");
    // the report's own preview keeps its word
    expect(named("in the preview, the downloads, the PDF and the portfolio zip")).toBe("in the preview, the downloads, the PDF and the portfolio zip");
    expect(named("while the preview on screen keeps every building")).toBe("while the preview on screen keeps every building");
  });

  it("finds a name cheaply before rewriting, and finds none in plain text", () => {
    expect(hasName("MicroGridsPy sizing")).toBe(true);
    expect(hasName("HV line (OSM)")).toBe(true);
    expect(hasName("block7.connection_cost_cap_usd")).toBe(true);
    expect(hasName("Wind never counts toward the night-time power (a floor).")).toBe(false);
  });

  it("reads two steps by their numbers as their pages", () => {
    expect(named("The verdict's point: MicroGridsPy's sizing, costed again through blocks 8 and 9.")).toBe(
      "The verdict's point: the detailed sizing, costed again through the Costs and Business model steps.",
    );
  });

  it("keeps the reader's words in the name's own text node, so a later write to it reads again", () => {
    // four nodes as React writes "{firm}. {conversion}. {mgpy}." with the first two empty
    const nodes = [". ", ". ", "MicroGridsPy sized these gensets, each on its fuel's year a year", "."];
    const joined = nodes.join("");
    const out = readerTracked(tracked(joined), true);
    const share = (k: number) => {
      const lo = nodes.slice(0, k).join("").length;
      const hi = lo + nodes[k].length;
      return Array.from({ length: out.text.length }, (_, i) => i)
        .filter((i) => out.from[i] >= lo && out.from[i] < hi)
        .map((i) => out.text[i])
        .join("");
    };
    expect(share(2)).toBe("The detailed sizing sized these gensets, each on its fuel's year a year");
    expect(share(1)).not.toContain("sizing");
    expect(named("costed again; MicroGridsPy re-costs it")).toBe("costed again; the detailed sizing re-costs it");
    expect(named("Done. mgpy re-costs it")).toBe("Done. The detailed sizing re-costs it");
    // a figure's engine tag is a label of its own: "Net present cost 292,595 USD D <i>MicroGridsPy</i>"
    expect(named(`Net present cost 292,595 USD D${SEAM}MicroGridsPy${SEAM}`).replaceAll(SEAM, "|")).toBe("Net present cost 292,595 USD D|Detailed sizing|");
    expect(named(`Net present cost 302,182 USD D${SEAM}preview${SEAM}`).replaceAll(SEAM, "|")).toBe("Net present cost 302,182 USD D|Quick sizing|");
  });

  it("names the country table, says to be confirmed, and reads a dotted field by its last word", () => {
    expect(named("USD at the table's rate (country register v0, sources [65][66])")).toBe("USD at the table's rate (country table, sources)");
    expect(named("a figure to check")).toBe("a figure to be confirmed");
    // a question about what to check is no figure's status: Field plan's first tab
    expect(named("What to check, in order")).toBe("What to check, in order");
    expect(named("what to check first")).toBe("what to check first");
    expect(named("A large difference is a reason to check the inputs.")).toBe("A large difference is a reason to check the inputs.");
    expect(named("the network's losses (block6.energy_kwh.network_losses)")).toBe("the network's losses (network losses)");
    // inside a sentence a dotted field reads by its last word; alone it is a label, which
    // part B names: "Connection cost cap (USD per connection)"
    expect(named("the cap on each connection (block7.connection_cost_cap_usd)")).toBe("the cap on each connection (connection cost cap)");
    expect(named("block7.connection_cost_cap_usd")).toBe("Connection cost cap (USD per connection)");
  });

  it("names a dataset by the lexicon where its name is the whole of an element", () => {
    const cells = (...xs: string[]) => named(xs.map((x) => `${SEAM}${x}${SEAM}`).join("")).split(SEAM).filter(Boolean);
    // a source column's cells, a column header, a legend entry, with a year or a version
    expect(cells("1995", "li", "1.2")).toEqual(["1995", "Night-time lights, 1992 to 2018", "1.2"]);
    expect(cells("black_marble")).toEqual(["Night-time lights (NASA)"]);
    expect(cells("DRE Atlas")).toEqual(["Settlement atlas (IFC and ESMAP)"]);
    expect(cells("WorldPop 2025")).toEqual(["Population grid (WorldPop) 2025"]);
    expect(cells("worldbank-africa-grid-20170906", ", 2017-09-06")).toEqual(["Officially reported lines (World Bank)", ", 2017-09-06"]);
    // the longest spelling: "GHS-SMOD" is the settlement map, not "SMOD" inside it
    expect(cells("GHS-SMOD")).toEqual(["Settlement type (EU global map)"]);
    // part B's code names: a table's key, a source column's cell
    expect(cells("appsi_highs", "block9.public_billing")).toEqual(["Optimisation solver", "How public facilities are billed"]);
    // a figure's cell keeps its value: a version that reads "precompute"
    expect(readerTracked(tracked(`${SEAM}precompute${SEAM}`), true, false).text.replaceAll(SEAM, "")).toBe("precompute");
  });

  it("leaves a dataset's name inside a sentence, a word that only holds it, and a citation", () => {
    expect(named("lines from gridfinder near the site")).toBe("lines from gridfinder near the site");
    expect(named(`${SEAM}light${SEAM}`).replaceAll(SEAM, "")).toBe("light");
    expect(named(`${SEAM}Li${SEAM}`).replaceAll(SEAM, "")).toBe("Li");
    expect(named(`${SEAM}Arderne et al. 2020${SEAM}`).replaceAll(SEAM, "")).toBe("Arderne et al. 2020");
    // a spelling the lexicon writes as its reader name keeps its own case
    expect(named(`${SEAM}country table${SEAM}`).replaceAll(SEAM, "")).toBe("country table");
    expect(hasLabel("the light of the line")).toBe(false);
    expect(hasLabel("li")).toBe(true);
  });

  it("leaves a dataset's own name where a reader reads it as a name: not asked, not changed", () => {
    expect(readerTracked(tracked("MV line, predicted (gridfinder, estimate)")).text).toBe("MV line, predicted (gridfinder, estimate)");
  });
});
