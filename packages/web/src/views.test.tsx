// The Study options board's view rows: this browser's choice, the regulated tariff line on and the
// range off by default, and the report's `view` query.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SWAP } from "./fixtures/swap";
import { VIEW_DEFAULTS, resetViews, setView, viewQuery } from "./views";
import { bandLine, regulatorLine, regulatorWords } from "./viewLines";
import { WhoConnectsTable } from "./pages/whoConnects";

const memory = new Map<string, string>();
const storage = {
  getItem: (k: string) => memory.get(k) ?? null,
  setItem: (k: string, v: string) => void memory.set(k, v),
  removeItem: (k: string) => void memory.delete(k),
  clear: () => memory.clear(),
};
beforeEach(() => Object.defineProperty(globalThis, "localStorage", { value: storage, configurable: true }));
afterEach(() => resetViews());

describe("the view rows", () => {
  it("start with the regulated tariff line on and the range off", () => {
    expect(VIEW_DEFAULTS).toEqual({ range: false, regulator: true, local: false });
    expect(viewQuery()).toBeUndefined();
  });

  it("are kept in this browser and named in the report's query only off the defaults", () => {
    setView("range", true);
    expect(viewQuery()).toBe("range,regulator");
    expect(JSON.parse(memory.get("gisele.views") ?? "{}")).toEqual({ range: true, regulator: true, local: false });
    setView("regulator", false);
    setView("range", false);
    expect(viewQuery()).toBe("");
    setView("regulator", true);
    expect(viewQuery()).toBeUndefined();
  });
});

describe("the lines they draw", () => {
  const b9 = SWAP.block9 as Record<string, unknown>;

  it("give the capital gap's P10 to P90 from block 9's Monte Carlo, the P50 beside them", () => {
    expect(bandLine(b9)).toBe("P10 to P90 (200 Monte Carlo draws): USD 1231 to USD 1644, P50 USD 1418");
    expect(bandLine({ parameters: b9.parameters, distributions: {} })).toBe("P10 to P90 (200 Monte Carlo draws): no band in this run");
    // beside the band, the draws no grant closes, which the band leaves out
    const out = { draws: 50, of: 200, band_holds: 150 };
    expect(bandLine({ ...b9, gap: { ...(b9.gap as object), band_not_reachable: out } })).toBe(
      "P10 to P90 (200 Monte Carlo draws): USD 1231 to USD 1644, P50 USD 1418; in 50 of 200 draws no grant closes the account, and the band holds the other 150",
    );
    expect(bandLine({ parameters: b9.parameters, distributions: {}, gap: { band_not_reachable: { ...out, draws: 200 } } })).toBe(
      "P10 to P90 (200 Monte Carlo draws): no band in this run: in 200 of 200 draws no grant closes the account",
    );
  });

  it("give the regulated tariff as a comparator, with its rule and the gap at it", () => {
    const line = regulatorLine(b9, "MOZ")!;
    expect(line).toMatch(/^Regulated tariff line: 1\.26 USD\/kWh, a regulated tariff on the grants-excluded asset base, a generic comparator, not an ARENE approval \(revenue requirement/);
    expect(line).toMatch(/At it the capital gap is USD 33 per connection\.$/);
    expect(regulatorWords("KEN")).toMatch(/not a regulator's approval$/);
    expect(regulatorLine({}, "MOZ")).toBeNull();
  });
});

describe("who connects by wealth fifth on Demand", () => {
  const wc = {
    rho: 0.3,
    fifths: ["poorest", "second", "middle", "fourth", "richest"],
    share_connected: [0.2, 0.3, 0.4, 0.5, 0.6],
    share_connected_rho_0: [0.4, 0.4, 0.4, 0.4, 0.4],
    basis: "Paired on the same draws.",
  };

  it("shows each fifth beside the unlinked draw when the link is on", () => {
    const html = renderToStaticMarkup(<WhoConnectsTable wc={wc} />);
    expect(html).toContain('data-testid="who-connects-wealth"');
    expect(html).toContain("<td>poorest</td><td class=\"n\">20%</td><td class=\"n\">40%</td>");
    expect(html).toContain("Connecting, link 0.3");
  });

  it("shows nothing with the link off or on a run from before", () => {
    expect(renderToStaticMarkup(<WhoConnectsTable wc={{ ...wc, rho: 0 }} />)).toBe("");
    expect(renderToStaticMarkup(<WhoConnectsTable wc={undefined} />)).toBe("");
  });
});
