// "Everyone connects from year N". The notice Demand, Supply and the report show while it is on,
// the switch's two choices with the year beside them.
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { Held } from "../components/Held";
import { Opt } from "../components/Opt";
import { SWITCHES, type OptValue, type WiredSwitch } from "../options";
import { demandAnswer } from "../answers";
import type { BundleResult, DemandResult, Value } from "../types";
import { EveryoneNotice, everyoneOf } from "./everyoneConnects";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
const v = (value: number, unit: string): Value<number> => ({ value, unit, tag: "default", status: "computed", note: null, sources: [], band: null }) as Value<number>;
const NOTICE = "This sizes the system for the whole community. It is unlikely that every household can pay from year 1.";

function bundle(on: boolean): BundleResult {
  return {
    bundle: "central",
    ...(on
      ? { everyone_connects: { from_year: 1, would_connect: v(182, "households"), would_connect_share: v(0.5616, "share"), notice: NOTICE } }
      : {}),
  } as unknown as BundleResult;
}

const sw = SWITCHES.find((s) => s.id === "everyone") as WiredSwitch;
const held = (value: OptValue): Held => ({ runId: "r", valueOf: () => value, set: () => undefined }) as unknown as Held;

describe("everyone connects from year N", () => {
  it("names the percentage Study options will set and shows a previously chosen share", () => {
    const share = SWITCHES.find((s) => s.id === "connection-share") as WiredSwitch;
    const chosen = share.read({ params: {}, value: () => 0.6 });
    expect(chosen).toBe("custom@60");
    expect(renderToStaticMarkup(<Opt sw={share} value="model" onChange={() => undefined} />)).toContain("100% (change it in Assumptions)");
    expect(renderToStaticMarkup(<Opt sw={share} value={chosen} onChange={() => undefined} />)).toContain("60% (change it in Assumptions)");
  });
  it("says the system is sized for the whole community, and who would choose to connect beside it", () => {
    const html = text(renderToStaticMarkup(<EveryoneNotice r={bundle(true)} />));
    expect(html).toContain('data-testid="everyone-notice"');
    expect(html).toContain(NOTICE);
    expect(html).toContain("Left to choose at this offer");
    expect(html).toContain("182");
    // the unit is said once, after the number's band
    expect(html.match(/households/g)?.length).toBe(1);
    expect(html).toContain("56%");
    expect(html).toContain("sized for every household from year 1");
    // no person, block or comment number in the reader's words
    expect(html.match(/#\d+|block \d/i)?.[0] ?? null).toBeNull();
  });

  it("says on Demand's headline that every household is connected by the study's choice, not at the offer", () => {
    const d = { offer: { connection_fee_usd: v(0, "USD"), wiring_household_usd: v(145, "USD") } } as unknown as DemandResult;
    const peak = (p50: number) => ({ peak_kw: { p10: p50, p50, p90: p50 } });
    const r = (on: boolean) =>
      ({ ...bundle(on), connection_share: v(on ? 1 : 0.5573, "share"), by_year: [peak(45.1), peak(65.4)] }) as unknown as BundleResult;
    const on = text(renderToStaticMarkup(<>{demandAnswer(d, r(true), "cost_reflective")}</>));
    expect(on).toContain("Every household is connected from year 1, as this study asks");
    expect(on).not.toContain("at this offer");
    expect(on).toContain("peak climbs from 45.1 kW in year 1 to 65.4 kW by year 2");
    const off = text(renderToStaticMarkup(<>{demandAnswer(d, r(false), "cost_reflective")}</>));
    // one space between "at" and "this"
    expect(off).toContain("With USD 145 of wiring to pay upfront, 56% of households connect at this offer, a starting price");
    expect(off).not.toContain("Every household");
  });

  it("shows nothing while it is off, or on a run saved before it", () => {
    expect(everyoneOf(bundle(false))).toBeNull();
    expect(everyoneOf(undefined)).toBeNull();
    expect(renderToStaticMarkup(<EveryoneNotice r={bundle(false)} />)).toBe("");
  });

  it("labels an overridden share as an assumption and preserves the modelled comparison", () => {
    const r = { ...bundle(false), connection_override: { share: v(0.8, "share"), would_connect: v(182, "households"), would_connect_share: v(0.56, "share"), notice: "A user sizing assumption, not a forecast of who can pay." } };
    const html = text(renderToStaticMarkup(<EveryoneNotice r={r} />));
    expect(html).toContain("user sizing assumption");
    expect(html).toContain("80%");
    expect(html).toContain("56%");
    expect(html).not.toContain('data-testid="everyone-notice"');
    const both = text(renderToStaticMarkup(<EveryoneNotice r={{ ...r, ...bundle(true) }} />));
    expect(both.match(/Left to choose at this offer/g)?.length).toBe(1);
  });

  it("presses Everyone connects for any year, and offers the year beside it only then", async () => {
    // Held.tsx reads the API's host from the window when it loads
    vi.stubGlobal("window", { location: { origin: "http://gisele.test", href: "http://gisele.test/" } });
    const { FromYear } = await import("../components/Held");
    vi.unstubAllGlobals();
    const on = renderToStaticMarkup(<Opt sw={sw} value="everyone@3" onChange={() => undefined} />);
    expect(on).toContain('<option value="everyone" selected="">Everyone connects</option>');
    expect(on).toContain('<option value="model">Model who is likely to connect</option>');
    const year = renderToStaticMarkup(<FromYear held={held("everyone@3")} sw={sw} />);
    expect(year).toContain('data-testid="everyone-from-year"');
    expect(year).toMatch(/<option value="3" selected="">3<\/option>/);
    expect((year.match(/<option /g) ?? []).length).toBe(20);
    // a later year the run holds stays on the list
    expect(renderToStaticMarkup(<FromYear held={held("everyone@15")} sw={sw} />)).toContain('<option value="15" selected="">15</option>');
    expect(renderToStaticMarkup(<FromYear held={held("model")} sw={sw} />)).toBe("");
  });
});
