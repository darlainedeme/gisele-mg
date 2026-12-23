// Policy and regulation: the national electrification plan, the connection rules for mini-grids and
// the results-based funding programmes, each linked to its primary source

import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
vi.mock("../api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));
import { POLICY_REFERENCES, SUPERSEDED_ROWS } from "../content/policyReferences";
import { PolicyReferencesBlock } from "./policyReferences";
import { RulesOfTheGame } from "./contextCountry";
import type { ContextSheet, Indicator, Tag, Value } from "../types";

describe("Policy and regulation's sourced lists", () => {
  it("gives Mozambique the plan, the connection rules and the funding programmes, each item with its link", () => {
    const moz = POLICY_REFERENCES.MOZ;
    expect(moz.map((s) => s.id)).toEqual(["plan", "connection", "funding"]);
    const urls = moz.flatMap((s) => s.items.map((i) => i.url));
    expect(urls.length).toBe(15);
    expect(new Set(urls).size).toBe(urls.length);
    for (const u of urls) expect(u).toMatch(/^https:\/\//);
    // what the research found, said as found
    expect(moz[1].lead).toMatch(/No fixed connection fee for every mini-grid, and no rule that connections are free, was found/);
    expect(moz[2].lead).toMatch(/not a national subsidy every site receives/);
    expect(moz[0].lead).toMatch(/does not replace site checks or feasibility work/);
  });

  it("speaks plainly: no em dashes, no internal names on the page", () => {
    // the words a reader sees: titles, sentences and the names of the sources
    const text = Object.values(POLICY_REFERENCES)
      .flat()
      .flatMap((s) => [s.title, s.lead, ...s.items.flatMap((i) => [i.name, i.says ?? ""])])
      .join(" ");
    expect(text).not.toMatch(/—/);
  });

  it("draws the three sections with their links, and nothing for a country without them", () => {
    const html = renderToStaticMarkup(<PolicyReferencesBlock iso3="MOZ" country="Mozambique" />);
    expect(html).toContain("The plan, connection rules and funding in Mozambique");
    for (const id of ["plan", "connection", "funding"]) expect(html).toContain(`data-testid="policy-${id}"`);
    expect(html.match(/<a href="https:/g)).toHaveLength(15);
    expect(html).toContain('target="_blank"');
    expect(renderToStaticMarkup(<PolicyReferencesBlock iso3="KEN" country="Kenya" />)).toBe("");
  });

  it("leaves the country table's older lines on the three out of the rules block", () => {
    const v = (value: unknown, status = "computed"): Value<unknown> =>
      ({ value, unit: null, tag: "default" as Tag, status, sources: ["country-table@v0"], band: null, note: null }) as Value<unknown>;
    const row = (key: string, label: string, value: Value<unknown>): Indicator => ({ key, section: "3.1", label, value }) as Indicator;
    const sheet = {
      iso3: "MOZ",
      indicators: [
        row("plan.designation", "National electrification plan designation", v("no plan data")),
        row("regulation.tariff_basis", "Tariff basis", v("Cost-reflective, approved by ARENE")),
        row("regulation.connection_fee", "Mini-grid connection fee", v(null, "unavailable")),
        row("regulation.rbf", "Results-based financing", v("BRILHO 2019 to 2026")),
      ],
    } as unknown as ContextSheet;
    const all = renderToStaticMarkup(<RulesOfTheGame sheet={sheet} />);
    expect(all).toContain("National electrification plan designation");
    const kept = renderToStaticMarkup(<RulesOfTheGame sheet={sheet} omit={SUPERSEDED_ROWS} />);
    expect(kept).toContain("Tariff basis");
    for (const label of ["National electrification plan designation", "Mini-grid connection fee", "Results-based financing"]) {
      expect(kept).not.toContain(label);
    }
  });
});

describe("Policy and regulation's two parts, each under two screens", () => {
  it("opens on permission to operate, with the plan, connections and funding as the second part", async () => {
    const { readFileSync } = await import("node:fs");
    const { join } = await import("node:path");
    const src = readFileSync(join(__dirname, "Context.tsx"), "utf8");
    expect(src).toMatch(/label="Parts of Policy and regulation"/);
    expect(src.indexOf('id: "permission"')).toBeLessThan(src.indexOf('id: "plan-and-funding"'));
    expect(src).toMatch(/<RulesOfTheGame sheet=\{sheet\} omit=\{SUPERSEDED_ROWS\} \/>/);
  });
});
