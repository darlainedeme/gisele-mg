// How a mini-grid gets permission to operate in Mozambique, from Decree 93/2021: every heading,
// every sentence with its article, the size categories, and the category the study's own system
// falls in.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { categoryOf, LICENCE_PROCESS } from "../content/licenceProcess";
import type { Study } from "../study";
import { installedKw, LicenceProcessBlock, studyCategoryLine } from "./licenceProcess";

const moz = LICENCE_PROCESS.MOZ;
// a sizing's figures, as the run stores them: each a value with its tag
const sized = (sizes: Record<string, number>) =>
  ({ blocks: { block6: { sizes: Object.fromEntries(Object.entries(sizes).map(([k, n]) => [k, { value: n, unit: "kW", tag: "D", status: "computed", sources: [] }])) } } }) as unknown as Study;

describe("how a mini-grid gets permission to operate", () => {
  it("puts a capacity in the decree's category (Art. 7(1))", () => {
    expect(categoryOf(moz, 150)?.n).toBe(3);
    expect(categoryOf(moz, 150.5)?.n).toBe(2);
    expect(categoryOf(moz, 1000)?.n).toBe(2);
    expect(categoryOf(moz, 1001)?.n).toBe(1);
    expect(categoryOf(moz, 10_000)?.n).toBe(1);
    expect(categoryOf(moz, 10_001)).toBeNull();
  });

  it("says which category the study's system falls in, from Supply's sizes", () => {
    const millbrook = installedKw(sized({ pv_kwp: 576 }));
    expect(millbrook?.kw).toBe(576);
    expect(studyCategoryLine(moz, millbrook)).toBe(
      "As Supply sizes it, this study's system has 576 kW installed of solar, so it falls in category 2 (151 kW to 1 MW): it needs the concession and, unlike category 3, the establishment and operating licences.",
    );
    const small = installedKw(sized({ pv_kwp: 60, genset_kw: 20 }));
    expect(studyCategoryLine(moz, small)).toBe("As Supply sizes it, this study's system has 80 kW installed (60 kW solar, 20 kW generator), so it falls in category 3: it needs the concession but neither licence.");
    expect(studyCategoryLine(moz, installedKw({ blocks: {} } as unknown as Study))).toBe("The study's category shows here once Supply has sized its system.");
  });

  it("gives every heading, the categories and each sentence's article, linked to the decree", () => {
    const html = renderToStaticMarkup(<LicenceProcessBlock study={sized({ pv_kwp: 576 })} iso3="MOZ" country="Mozambique" />);
    for (const s of moz.sections) expect(html).toContain(`<h4>${s.title.replace(/'/g, "&#x27;")}</h4>`);
    expect(html).toContain("How a mini-grid gets permission to operate in Mozambique");
    expect(html).toContain("<td>151 kW to 1 MW</td>");
    // every sentence carries its article; a decree article links to ARENE's copy
    const lines = moz.sections.flatMap((s) => s.lines);
    for (const l of lines) expect(html).toContain(`(${l.ref})`);
    expect(html.split(`href="${moz.url}"`).length - 1).toBe(lines.filter((l) => !l.in).length + 2);
    expect(html).toContain("The decree sets no deadline for ARENE&#x27;s assessment or for the award.");
    expect(html).not.toContain("\u2014");
  });

  it("says so in one line for a country with no text yet", () => {
    const html = renderToStaticMarkup(<LicenceProcessBlock study={sized({})} iso3="KEN" country="Kenya" />);
    expect(html).toContain("How a mini-grid gets permission to operate in Kenya is not yet written up here.");
  });
});
