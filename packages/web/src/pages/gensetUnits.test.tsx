// The generator in whole units on Supply: the units and their D prices with their South African
// provenance, the multi-unit label, the close call and the cap.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { GensetUnits, capLine, closeCallLine, gensetUnitsOf, unitsLine } from "./gensetUnits";
import type { Rec } from "./common";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
const render = (b: unknown) => text(renderToStaticMarkup(<GensetUnits b={b} />));
const V = (value: unknown) => ({ value, tag: "default" });

const ONE: Rec = {
  on: V(true),
  price_basis: V("units"),
  kw: V(7.2),
  equipment_usd: V(2469.67),
  combination: [{ name: "Perkins XL10P package", kva: 9, kw: 7.2, count: 1, usd_per_unit: 2469.67 }],
  provenance: V("South African dealer packages (gensetsa.co.za, read 21 Oct and 6 Nov 2026), net of South African VAT, D in every country"),
  close_call: {
    winner_kw: 7.2,
    winner_replayed_npc_usd: 264000,
    runner_up_kw: 12,
    runner_up_replayed_npc_usd: 264548,
    margin_usd: 548,
    margin_share: 0.0021,
    threshold_share: 0.01,
    sensitive: true,
    label: "sensitive to D equipment costs and fuel",
    basis: "the full year",
  },
  cap: { unserved_kwh: 3210.4, cap_kwh: 3212.0, cap_share: 0.02, residual_kwh: 1.6, tolerance_kwh: 0.01, within: true },
};
const BANK: Rec = {
  ...ONE,
  kw: V(31.2),
  combination: [
    { name: "Perkins XL10P package", kva: 9, kw: 7.2, count: 1, usd_per_unit: 2469.67 },
    { name: "Perkins PKAPS-33 package", kva: 30, kw: 24, count: 1, usd_per_unit: 3704.5 },
  ],
  bank: { label: "multi-unit bank: no matched installed bill", units: 2 },
  close_call: { ...(ONE.close_call as Rec), margin_share: 0.05, margin_usd: 13000, sensitive: false, label: undefined },
};

describe("the generator in whole units on Supply", () => {
  it("names the unit, its D price and its South African provenance", () => {
    const html = render({ genset_units: ONE });
    expect(html).toContain("The generator is 1 × Perkins XL10P package (9 kVA, 7.2 kW): 7.2 kW, USD 2470 of equipment, provisional.");
    expect(html).toContain("South African dealer packages");
    expect(html).not.toContain("multi-unit bank");
  });

  it("labels the winner of a close call sensitive to D costs and fuel, with the margin", () => {
    expect(closeCallLine(ONE)).toBe(
      "Chosen over the runner-up, 12 kW, by USD 548 (0.21%) of replayed net present cost on the full year: USD 264,000 against USD 264,548. The choice is sensitive to D equipment costs and fuel.",
    );
    expect(closeCallLine(BANK)).not.toContain("sensitive");
  });

  it("labels a bank of more than one unit", () => {
    const html = render({ genset_units: BANK });
    expect(html).toContain("Multi-unit bank: no matched installed bill (2 units).");
    expect(unitsLine(BANK)).toBe("1 × Perkins XL10P package (9 kVA, 7.2 kW) and 1 × Perkins PKAPS-33 package (30 kVA, 24 kW)");
  });

  it("prints the replay's unserved energy against the cap, and says when none meets it", () => {
    expect(capLine(ONE)).toBe(
      "The final replay, at full precision, leaves 3210.4 kWh a year unserved against the 2.00% cap's 3212 kWh, 1.6 kWh to spare (tolerance 0.01 kWh).",
    );
    const past = { ...ONE, cap: { ...(ONE.cap as Rec), within: false } };
    expect(capLine(past)).toContain("no option meets the cap within its 0.01 kWh tolerance");
  });

  it("prints the per-kW rate the run applied, not a fixed USD 400", () => {
    // a catalogue edit to USD 450 a kW reaches the record, and the panel prints it
    expect(render({ genset_units: { ...ONE, price_basis: V("per_kw"), usd_per_kw: V(450) } })).toContain(
      "the catalogue's USD 450 a kW, the sensitivity",
    );
    // a run saved before the rate was recorded: the first unit's price over its kW
    const older = { ...ONE, price_basis: V("per_kw"), combination: [{ name: "x", kva: 9, kw: 7.2, count: 2, usd_per_unit: 3240 }] };
    expect(render({ genset_units: older })).toContain("USD 450 a kW, the sensitivity");
    expect(render({ genset_units: { ...ONE, price_basis: V("per_kw"), usd_per_kw: V(450) } })).not.toContain("USD 400");
  });

  it("shows nothing with the switch off or on an older run", () => {
    expect(gensetUnitsOf({ genset_units: { on: V(false) } })).toBeNull();
    expect(render({ genset_units: { on: V(false) } })).toBe("");
    expect(render({})).toBe("");
  });
});
