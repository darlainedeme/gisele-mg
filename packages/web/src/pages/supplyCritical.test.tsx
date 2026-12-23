// Supply's Critical loads: the supply's critical record, the full sizing's where the
// detailed sizing carries none, or the screen's own words.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SupplyCritical, criticalOf } from "./supplyCritical";

const v = (value: number, unit = "kWh/year") => ({ value, unit, tag: "default", status: "computed" });
const exposure = {
  status: "computed",
  critical_kwh: v(4380),
  critical_peak_kw: v(1.8, "kW"),
  exposed_hours: v(42, "h/year"),
  critical_unserved_kwh_low: v(0),
  critical_unserved_kwh_high: v(31.5),
};

describe("Supply's Critical loads", () => {
  it("says the screen is off where the run holds no critical record, and links to Demand", () => {
    const html = renderToStaticMarkup(<SupplyCritical b={{}} own={undefined} onDemand={() => undefined} />);
    expect(html).toContain("The critical screen is off");
    expect(html).toContain("Demand, Public and critical loads");
  });

  it("shows the critical energy, its peak, its hours and the bounds on what goes unserved", () => {
    const html = renderToStaticMarkup(<SupplyCritical b={{ critical: exposure }} own={undefined} />);
    expect(html).toContain("Critical energy a year");
    expect(html).toContain("0 to 32");
    expect(html).toContain("Serving it first is not replayed: turn on critical priority");
    expect(html).not.toContain("full sizing&#x27;s");
  });

  it("reads the full sizing's record where the detailed sizing carries none, and says so", () => {
    expect(criticalOf({}, { critical: exposure })?.fromOwn).toBe(true);
    const html = renderToStaticMarkup(<SupplyCritical b={{}} own={{ critical: exposure }} />);
    expect(html).toContain("These figures are the full sizing&#x27;s");
  });

  it("reports the replay with the critical load served first", () => {
    const priority = {
      status: "priority_not_met",
      critical_unserved_kwh: v(3.2),
      critical_shortage_hours: v(4, "h/year"),
      critical_longest_episode_h: v(2, "h"),
      noncritical_unserved_kwh: v(812),
    };
    const html = renderToStaticMarkup(<SupplyCritical b={{ critical: { ...exposure, priority } }} own={undefined} />);
    expect(html).toContain("leaves <b>3 kWh</b> of it unmet, in 4 hours, the longest run 2 hours.");
    expect(html).not.toContain('<p class="note"></p>');
    expect(html).toContain("cannot keep the critical load whole");
  });

  it("says why where the replay is not run", () => {
    const html = renderToStaticMarkup(
      <SupplyCritical b={{ critical: { ...exposure, priority: { status: "not_evaluated", reason: "the critical replay carries no wind yet" } } }} own={undefined} />,
    );
    expect(html).toContain("Serving it first is not replayed: the critical replay carries no wind yet.");
  });
});
