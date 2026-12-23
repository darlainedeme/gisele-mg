// The Supply page's electric cooking draw check, a report beside the sizing.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { EcookingDraw } from "./ecookingDraw";

const v = (value: number, unit: string, tag: string, note = "") => ({ status: "computed", value, unit, tag, note, sources: [] as string[] });
const rec = (over: Record<string, unknown> = {}) => ({
  ecooking_draw: {
    status: "above_inverter",
    screen: "the cooking component against the plant's nameplate",
    rule: "a cooking-component screen against nameplate: participants x the device's input power x a coincidence share, the cookers alone",
    not_assessed:
      "not assessed: the other load drawing at the same time (the plant's headroom), the battery's state of charge, the generators' fuel and availability, and the feeder and the circuit; a draw within the nameplate is not a service the plant is shown to deliver",
    sizes: "nothing: a report beside the sizing, which stays on hourly means",
    participants: v(13.25, "households", "default"),
    device_kw: v(1.0, "kW", "proxy"),
    coincidence: v(1.0, "share", "default", "placeholder (D): 1, a bound"),
    draw_kw: v(13.25, "kW", "default"),
    inverter_kw: v(5.0, "kW", "default"),
    firm_kw: v(17.0, "kW", "default"),
    flag: "the cookers' coincident draw alone, 13.2 kW, exceeds the battery inverter-charger's 5.0 kW nameplate; it is within the firm 17.0 kW nameplate with the generators, the other load at the same time not counted",
    ...over,
  },
});
const html = (b: unknown) => renderToStaticMarkup(<EcookingDraw b={b} />);

describe("electric cooking's coincident draw on the Supply page", () => {
  it("shows nothing while the check is off", () => {
    expect(html({ sizes: {} })).toBe("");
  });

  it("flags a draw above the inverter-charger and says it sizes nothing", () => {
    const out = html(rec());
    expect(out).toContain('data-testid="ecooking-draw-flag"');
    expect(out).toContain("exceeds the battery inverter-charger&#x27;s 5.0 kW nameplate");
    expect(out).not.toContain("carries");
    expect(out).toContain("the sizes stay on hourly means");
    expect(out).toContain('data-testid="ecooking-draw"');
    expect(out).toContain("13.3");
    expect(out).toContain("It sizes nothing");
  });

  it("tables the figures without a flag when the draw is within", () => {
    const out = html(rec({ status: "within", flag: null, inverter_kw: v(20, "kW", "default") }));
    expect(out).not.toContain('data-testid="ecooking-draw-flag"');
    expect(out).toContain('data-testid="ecooking-draw"');
    expect(out).toContain("Battery inverter-charger, nameplate");
  });

  it("keeps what the screen does not assess on screen, flagged or not", () => {
    for (const r of [rec(), rec({ status: "within", flag: null })]) {
      const out = html(r);
      expect(out).toContain('data-testid="ecooking-draw-not-assessed"');
      expect(out).toContain("The cookers alone against the plant&#x27;s nameplate.");
      expect(out).toContain("Not assessed: the other load drawing at the same time");
      expect(out).toContain("not a service the plant is shown to deliver.");
    }
  });

  it("says why when the check is not run", () => {
    const out = html({ ecooking_draw: { status: "not_evaluated", reason: "the coincidence share must lie above 0 and at most 1: the check is not run" } });
    expect(out).toContain('data-testid="ecooking-draw-off"');
    expect(out).toContain("the check is not run.");
    expect(out).not.toContain('data-testid="ecooking-draw"');
  });
});
