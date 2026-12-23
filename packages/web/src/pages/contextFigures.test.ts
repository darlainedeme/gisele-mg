import { describe, expect, it } from "vitest";
import { ofRun } from "../fixtures/example";
import type { ContextSheet } from "../types";
import { CARD_DRAWS, CARD_FIGURES, cardLine, figureText } from "./contextFigures";

const sheet = ofRun<ContextSheet>("/blocks/block1");

describe("All indicators' figures, each on its card", () => {
  it("leaves no indicator without a card", () => {
    const said = new Set(Object.values(CARD_FIGURES).flatMap((fs) => fs.flatMap((f) => [f.key, ...(f.centre ? [f.centre] : [])])));
    // the country and province rows have a tab of their own
    const drawn = Object.values(CARD_DRAWS).flat();
    const lost = sheet.indicators.map((i) => i.key).filter((k) => !/^(country|province)\./.test(k) && !said.has(k) && !drawn.some((d) => k === d || (d.endsWith(".") || d.endsWith("_") ? k.startsWith(d) : false)));
    expect(lost).toEqual([]);
  });

  it("says each figure in plain words: no raw dataset name in a card's words", () => {
    for (const fs of Object.values(CARD_FIGURES)) for (const f of fs) expect(f.label).not.toMatch(/\b(OSM|gridfinder|DRE Atlas|GHSL|GHS-POP|WorldPop|HREA|KBA|DHS)\b/);
  });

  it("reads The grid's distances from the edge and the centre, and what is not in the tool yet", () => {
    const { read, notYet } = cardLine(sheet, "the-grid");
    // the nearest line, mapped or predicted, is the chart's heading, so the line starts with the
    // volunteers' mapped line
    expect(read.map((r) => r.label)).not.toContain("the nearest MV line, mapped or predicted");
    expect(read[0]).toMatchObject({ label: "the nearest MV line mapped by volunteers", text: "1.6 km from the edge, 3 km from the centre" });
    expect(read.map((r) => r.label)).toContain("planned lines, by the settlement atlas");
    expect(notYet).toEqual(["how likely the grid arrives within 5 years", "how likely within 10 years"]);
  });

  it("gives counts their thousands, years as years and yes or no for a flag", () => {
    const people = cardLine(sheet, "people").read;
    expect(people.find((r) => r.label === "buildings with their centre inside the site")?.text).toBe("296");
    expect(people.find((r) => r.label === "people estimated from households")?.text).toBe("1,629");
    expect(people.find((r) => r.label === "atlas demand at its flat rate")?.text).toBe("51 kWh a day");
    expect(people.find((r) => r.label === "atlas night light over the settlement")?.text).toBe("yes");
    const run = cardLine(sheet, "country-and-region").read;
    expect(run.map((r) => r.text)).toEqual(["2026", "2026", "2020"]);
    expect(figureText(sheet.indicators.find((i) => i.key === "people.gridded_over_twin")!)).toBe("0.69");
  });
});
