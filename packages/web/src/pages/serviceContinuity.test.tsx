import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { ServiceContinuity } from "./serviceContinuity";
import { PAGE_DEF } from "../pagedefs";

const v = (value: number, unit: string) => ({ value, unit, tag: "default", status: "computed", sources: [], band: null, note: "synthetic dispatch" });

describe("service continuity on Supply", () => {
  it("has a live tab on Supply", () => {
    expect(PAGE_DEF.supply.tabs.find((t) => t.slug === "service-continuity")).toMatchObject({ dot: "live" });
  });
  it("shows all four metrics, 24 hourly totals and the output's engine and year", () => {
    const b = { service_continuity: {
      status: "computed",
      period: "final year 20 (8,760 hours)",
      unserved_kwh: v(55.5, "kWh"),
      unserved_percent: v(7.708, "%"),
      hours_with_unserved_load: v(11, "h"),
      longest_outage_hours: v(5, "h"),
      unserved_by_hour_kwh: Array.from({ length: 24 }, (_, h) => v(h === 23 ? 14 : 0, "kWh")),
    } };
    const html = renderToStaticMarkup(<ServiceContinuity b={b} engine="MicroGridsPy" />);
    for (const text of ["55.5 kWh", "7.708 %", "11 h", "5 h", "final year 20", "23:00", "unserved energy", "total kWh over this period"])
      expect(html).toContain(text);
    expect(html).toContain('data-engine="MicroGridsPy"');
    expect(html).toContain("Customer-level continuity, SAIFI and SAIDI are not evaluated");
    expect(html).toContain('class="tag default"');
    expect(html).toContain('role="img"');
    // The SVG path includes all 24 hourly buckets, including its last nonzero bucket.
    expect((html.match(/L[0-9]/g) ?? []).length).toBe(23);
  });

  it.each([{}, { service_continuity: { status: "not_evaluated" } }])("marks missing chronology as not evaluated, without zero metrics", (b) => {
    const html = renderToStaticMarkup(<ServiceContinuity b={b} engine="preview" />);
    expect(html).toContain("Not evaluated: a full chronological hourly dispatch is not available");
    expect(html).not.toContain('data-testid="service-continuity"');
    expect(html).not.toContain('role="img"');
    expect(html).not.toContain("0 h");
  });
});
