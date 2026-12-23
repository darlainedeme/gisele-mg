// The solar year a run sized on, with its tag: read from block 5's record, or for a run from before
// it from its source, database and the version its yield names.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SolarLine, solarOf, solarText } from "./SolarLine";

describe("the solar year a run sized on", () => {
  it("reads block 5's record, PVGIS measured", () => {
    const b5 = {
      resource: {
        solar_source: { source: "pvgis", label: "PVGIS 5.3, PVGIS-SARAH3", version: "5.3-PVGIS-SARAH3", dataset: "PVGIS-SARAH3", tag: "measured" },
      },
    };
    const s = solarOf(b5);
    expect(s?.label).toBe("PVGIS 5.3, PVGIS-SARAH3");
    const html = renderToStaticMarkup(<SolarLine s={s} />);
    // the reader's words: the lexicon's name, the version and the record, no raw name
    expect(html).toContain("Hour-by-hour sunshine (EU) 5.3, satellite record");
    expect(html).not.toContain("PVGIS");
    expect(html).toContain('class="tag measured"');
  });

  it("reads a run from before the record from its source and version", () => {
    const old = { resource: { source: "pvgis", database: "PVGIS-SARAH3", annual_kwh_per_kwp: { sources: ["pvgis@5.3-PVGIS-SARAH3"] } } };
    expect(solarOf(old)).toMatchObject({ source: "pvgis", label: "PVGIS 5.3, PVGIS-SARAH3", tag: "measured" });
  });

  it("names NASA POWER's year as the switch's, proxy", () => {
    const s = { source: "nasa-power" as const, label: "NASA POWER, hourly 2023", tag: "proxy" as const };
    expect(solarText(s)).toBe("NASA POWER, hourly 2023, Hour-by-hour sunshine (EU) gave none (Study options)");
    expect(solarText({ source: "pvgis", label: "PVGIS 5.3, PVGIS-ERA5", version: "5.3-PVGIS-ERA5", dataset: "PVGIS-ERA5", tag: "measured" })).toBe(
      "Hour-by-hour sunshine (EU) 5.3, ERA5 record",
    );
    expect(renderToStaticMarkup(<SolarLine s={s} />)).toContain('class="tag proxy"');
    expect(solarOf(undefined)).toBeNull();
  });
});
