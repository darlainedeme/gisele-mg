// The solar year beside its years on the Supply page: the typical year, the mean and SD_y, and the
// P50 to P99 rows with their tags; none with the Study options switch off, and "not available" for
// NASA POWER's one year, never 0.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SolarRange, rangeLine, rangeOf } from "./solarRange";

const v = (value: number, tag = "measured", unit = "kWh/kWp/year") => ({ value, unit, tag, status: "computed", sources: [], band: null, note: null });
const none = (note: string) => ({ value: null, unit: "kWh/kWp/year", tag: null, status: "unavailable", sources: [], band: null, note });
const set = (xs: number[], tag = "measured") => Object.fromEntries(["P50", "P90", "P95", "P99"].map((p, i) => [p, v(xs[i], tag)]));

function b5(status: string, extra: Record<string, unknown> = {}) {
  return {
    resource: {
      yield_range: {
        status,
        note: "",
        shown: status !== "off",
        database: "PVGIS-SARAH3",
        years: [2005, 2023],
        n_years: 19,
        typical_year: v(1531.3),
        mean: v(1508.2),
        sd_y: v(13.9),
        typical_over_mean: v(1.0153, "measured", "ratio"),
        empirical: status === "computed" ? set([1510.3, 1494.5, 1492.2, 1479.7]) : {},
        normal: status === "computed" ? set([1508.2, 1490.4, 1485.3, 1475.9]) : {},
        combined: status === "computed" ? set([1508.2, 1403.8, 1374.0, 1314.1], "default") : {},
        method: "P90 is the one-year yield exceeded in 90% of years",
        ...extra,
      },
    },
  };
}

describe("the solar year beside its years", () => {
  it("shows the typical year, the mean and every P value with its tag", () => {
    const html = renderToStaticMarkup(<SolarRange b5={b5("computed")} />);
    expect(html).toContain("typical year 1,531 kWh/kWp, the year the PV is sized on");
    expect(html).toContain("mean of 19 years of the satellite record (2005 to 2023) 1,508");
    expect(html).toContain("the typical year is 1.5% above it, not the P50");
    expect(html).toContain('data-testid="solar-range"');
    expect((html.match(/<tr data-set=/g) ?? []).length).toBe(3);
    for (const p of ["P50", "P90", "P95", "P99"]) expect(html).toContain(`>${p}</th>`);
    expect(html).toContain(">1495<"); // P90 from the years, 1,494.5
    // the combined stack is labelled apart and tagged default, the years' own measured
    expect(html).toContain("With the estimate&#x27;s uncertainty");
    expect(html).toContain('<i class="tag default"');
    expect(html).toContain('<i class="tag measured"');
  });

  it("shows no P value with the Study options switch off, the typical year and mean kept", () => {
    const html = renderToStaticMarkup(<SolarRange b5={b5("off")} />);
    expect(html).not.toContain('data-testid="solar-range"');
    expect(html).not.toMatch(/>P90</);
    expect(html).toContain("P values off in Study options (Solar yield P50 to P99)");
    expect(html).toContain("typical year 1,531 kWh/kWp");
  });

  it("says not available for NASA POWER's one year, never 0", () => {
    const why = "NASA POWER 2023 gives one year here: no spread between years, so no P50 to P99 (not zero)";
    const nasa = b5("not_available", {
      note: why,
      database: "NASA POWER 2023",
      years: [2023, 2023],
      n_years: 1,
      mean: none(why),
      sd_y: none(why),
      typical_over_mean: none(why),
      empirical: { P50: none(why), P90: none(why), P95: none(why), P99: none(why) },
    });
    expect(rangeLine(rangeOf(nasa)!)).toContain(why);
    const html = renderToStaticMarkup(<SolarRange b5={nasa} />);
    expect(html).not.toContain('data-testid="solar-range"');
    expect(html).not.toMatch(/>0</);
    expect(html).toContain("not zero");
  });

  it("draws nothing for a run saved without the range", () => {
    expect(rangeOf({ resource: {} })).toBeNull();
    expect(renderToStaticMarkup(<SolarRange b5={{ resource: {} }} />)).toBe("");
  });
});
