// The Study options page's parts: a switch drawn in each of its three states and live elsewhere,
// and the table of what each wired switch re-runs, from the run graph.

import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import fixture from "./fixtures/graph.json";
import { Opt } from "./components/Opt";
import { LOCKED_NOTE, SWITCHES, type OptValue, type WiredSwitch } from "./options";
import { RerunTable } from "./components/RerunTable";
import { RowValue } from "./components/RowValue";
import type { AssumptionRow, GraphExport } from "./types";

const sw = (id: string) => SWITCHES.find((s) => s.id === id)!;

describe("a switch on the page", () => {
  it("is live when wired, and off with no run to change", () => {
    const live = renderToStaticMarkup(<Opt sw={sw("mv")} value={true} onChange={() => {}} />);
    expect(live).toContain('data-state="wired"');
    expect(live).toContain('<option value="on" selected="">On</option>');
    expect(live).not.toContain("disabled");
    const none = renderToStaticMarkup(<Opt sw={sw("mv")} value={true} disabled onChange={() => {}} />);
    expect(none).toContain("disabled");
  });

  it("draws a choice marked dropdown as a dropdown, a case not built yet listed but disabled", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("ecooking")} value="measured_partial_use" onChange={() => {}} />);
    expect(html).toContain('data-switch="ecooking"');
    expect(html).toContain('<select aria-label="Electric cooking">');
    expect(html).not.toContain('class="seg"');
    expect((html.match(/<option /g) ?? []).length).toBe(5);
    expect(html).toContain('<option value="measured_partial_use" selected="">Measured partial use</option>');
    expect(html).toContain('<option value="menu_events" disabled="">Menu events (no recipe records admitted yet)</option>');
    expect(html).toContain("a sensitivity, not a forecast");
    // with no run to change, the dropdown is off
    expect(renderToStaticMarkup(<Opt sw={sw("ecooking")} value="off" disabled onChange={() => {}} />)).toContain('<select disabled=""');
    // a choice without the mark keeps its buttons side by side
    expect(renderToStaticMarkup(<Opt sw={sw("productive")} value="on" onChange={() => {}} />)).toContain('class="seg"');
  });

  it("shows asset ageing as a wired switch, off with its default tag", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("asset-ageing")} value={false} onChange={() => {}} />);
    expect(html).toContain('data-state="wired"');
    expect(html).toContain("Asset ageing");
    expect(html).toContain("ageing rates");
    expect(html).toContain('<i class="tag default"');
    expect(html).toContain('<option value="off" selected="">Off</option>');
  });

  it("is on and disabled with its note when locked", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("diesel")} />);
    expect(html).toContain('data-state="locked"');
    expect(html).toContain('<option value="on" selected="">On</option>');
    expect(html).toContain('disabled=""');
    expect(html).toContain(LOCKED_NOTE);
    expect(html).not.toContain('class="d p"');
  });

  it("is live with or without a run when a view row, marked as changing only what the pages show", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("regulator")} value={true} onChange={() => {}} />);
    expect(html).toContain('data-state="view"');
    expect(html).toContain('<option value="on" selected="">On</option>');
    expect(html).not.toContain("disabled");
    expect(html).toContain('<em class="ms view">view</em>');
    expect(html).toMatch(/title="Regulated tariff line: changes what the pages and the report show, starts no run"/);
    const off = renderToStaticMarkup(<Opt sw={sw("range")} value={false} onChange={() => {}} />);
    expect(off).toContain('data-state="view"');
    expect(off).toContain('<option value="off" selected="">Off</option>');
  });

  it("names Demand for the fee in instalments, set on the offer", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("instalments")} />);
    expect(html).toContain('<em class="ms elsewhere">Demand</em>');
    expect(html).toContain('disabled=""');
  });

  it("is off and names the tab it is live on when live elsewhere", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("rbf")} />);
    expect(html).toContain('data-state="elsewhere"');
    expect(html).toContain('<em class="ms elsewhere">Closing the gap</em>');
    expect(html).toMatch(/title="Live on Business model, Closing the gap: results-based financing per connection[^"]*placeholder deltas/);
    expect(html).toContain('disabled=""');
    expect(html).toContain('<option value="off" selected="">Off</option>');
    expect(html).not.toContain("not built yet");
    expect(html).not.toContain('class="d p"');
  });

  it("is off with its milestone and the dashed dot when not built", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("staged")} />);
    expect(html).toContain('title="Planned · later · not built yet"');
    expect(html).toContain('<em class="ms">later</em>');
    expect(html).toContain('class="d p"');
    expect(html).toContain('<option value="off" selected="">Off</option>');
    const sel = renderToStaticMarkup(<Opt sw={sw("meter")} />);
    expect(sel).not.toContain('class="on"');
    expect((sel.match(/disabled=""/g) ?? []).length).toBe(3);
  });

  it("names the source of the household-entrepreneur rule with its tag", () => {
    const off = renderToStaticMarkup(<Opt sw={sw("entrepreneurs")} value={false} onChange={() => {}} />);
    expect(off).toContain('data-testid="source-entrepreneurs"');
    expect(off).toContain("0% unless you enter a share");
    // in reader words: the study it cites stays
    expect(off).toMatch(/title="No additional businesses: 0% of connected households[^"]*Lee, Miguel and Wolfram 2020/);
    expect(off).toContain('<i class="tag default"');
    expect(off).toContain('<option value="off" selected="">Off</option>');
    const on = renderToStaticMarkup(<Opt sw={sw("entrepreneurs")} value={true} tag="user" onChange={() => {}} />);
    expect(on).toContain('<i class="tag user"');
    expect(on).toContain('<option value="on" selected="">On</option>');
    // a switch without a source draws no tag
    expect(renderToStaticMarkup(<Opt sw={sw("mv")} value={true} onChange={() => {}} />)).not.toContain('class="tag');
  });

  it("shows lever 2's share beside the switch, with the note once the user enters one", () => {
    const shows = (sw("entrepreneurs") as WiredSwitch).shows!;
    const row = (value: number, edited: boolean) =>
      ({ key: shows.key, value, unit: "share of connected households", edited }) as unknown as AssumptionRow;
    const dflt = renderToStaticMarkup(<RowValue label={shows.label} edited={shows.edited} row={row(0, false)} onOpen={() => {}} />);
    expect(dflt).toContain("Households starting a business 0% ");
    expect(dflt).not.toContain("user&#x27;s own");
    const mine = renderToStaticMarkup(<RowValue label={shows.label} edited={shows.edited} row={row(0.05, true)} onOpen={() => {}} />);
    expect(mine).toContain("Households starting a business 5% ");
    expect(mine).toContain('data-testid="rowvalue-edited"');
    expect(mine).toContain("No study at rural mini-grid sites yet supports a positive share; this figure is the user&#x27;s own.");
  });

  it("names the safety margin's missing source with its tag, D off and U on", () => {
    const off = renderToStaticMarkup(<Opt sw={sw("safety-margin")} value={false} onChange={() => {}} />);
    expect(off).toContain('data-testid="source-safety-margin"');
    expect(off).toContain("no public source yet");
    expect(off).toContain('<i class="tag default"');
    expect(off).toContain('<option value="off" selected="">Off</option>');
    const on = renderToStaticMarkup(<Opt sw={sw("safety-margin")} value={true} tag="user" onChange={() => {}} />);
    expect(on).toContain('<i class="tag user"');
    expect(on).toContain('<option value="on" selected="">On</option>');
  });

  it("names FEWS NET's calendar as the source of the harvest seasons, D while off", () => {
    const off = renderToStaticMarkup(<Opt sw={sw("seasonality")} value={false} onChange={() => {}} />);
    expect(off).toContain('data-testid="source-seasonality"');
    expect(off).toContain("FEWS NET calendar");
    expect(off).toContain('<i class="tag default"');
    expect(off).toContain('<option value="off" selected="">Off</option>');
    const on = renderToStaticMarkup(<Opt sw={sw("seasonality")} value={true} tag="user" onChange={() => {}} />);
    expect(on).toContain('<i class="tag user"');
    expect(on).toContain('<option value="on" selected="">On</option>');
  });

  it("draws the productive price response in Demand, off by default, with its source and tag", () => {
    const off = renderToStaticMarkup(<Opt sw={sw("price-response")} value={false} onChange={() => {}} />);
    expect(off).toContain('data-switch="price-response"');
    expect(off).toContain('data-state="wired"');
    expect(off).toContain("Productive price response");
    expect(off).toContain('data-testid="source-price-response"');
    expect(off).toContain("-0.5, no local estimate");
    expect(off).toContain('<i class="tag default"');
    expect(off).toContain('<option value="off" selected="">Off</option>');
    const on = renderToStaticMarkup(<Opt sw={sw("price-response")} value={true} tag="user" onChange={() => {}} />);
    expect(on).toContain('<i class="tag user"');
    expect(on).toContain('<option value="on" selected="">On</option>');
  });

  it("draws the LV reuse switch in Network, off by default and live", () => {
    const off = renderToStaticMarkup(<Opt sw={sw("reuse-lv")} value={false} onChange={() => {}} />);
    expect(off).toContain('data-switch="reuse-lv"');
    expect(off).toContain('data-state="wired"');
    expect(off).toContain("Reuse mapped LV lines at no cost");
    expect(off).toContain('<option value="off" selected="">Off</option>');
    expect(off).not.toContain("disabled");
    const on = renderToStaticMarkup(<Opt sw={sw("reuse-lv")} value={true} staged onChange={() => {}} />);
    expect(on).toContain('<option value="on" selected="">On</option>');
    expect(on).toContain("staged");
  });

  it("draws the solar P value switch in Data and sharing, on by default, its source tagged", () => {
    const on = renderToStaticMarkup(<Opt sw={sw("solar-uncertainty")} value={true} onChange={() => {}} />);
    expect(on).toContain('data-switch="solar-uncertainty"');
    expect(on).toContain('data-state="wired"');
    expect(on).toContain("Solar yield P50 to P99");
    expect(on).toContain('<option value="on" selected="">On</option>');
    expect(on).toContain('data-testid="source-solar-uncertainty"');
    expect(on).toContain('<i class="tag default"');
    const off = renderToStaticMarkup(<Opt sw={sw("solar-uncertainty")} value={false} tag="user" onChange={() => {}} />);
    expect(off).toContain('<option value="off" selected="">Off</option>');
    expect(off).toContain('<i class="tag user"');
  });

  it("draws the household size as a choice in Demand, the census on by default", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("household-size")} value="census" onChange={() => {}} />);
    expect(html).toContain('data-switch="household-size"');
    expect(html).toContain('data-state="wired"');
    expect(html).toMatch(/<button class="on" aria-pressed="true">Census<\/button>/);
    expect(html).toMatch(/<button class="" aria-pressed="false">DHS 2022-23<\/button>/);
    expect(html).toContain('data-testid="source-household-size"');
    expect(html).toContain('<i class="tag default"');
  });

  it("shows a choice's value on its segment", () => {
    const html = renderToStaticMarkup(<Opt sw={sw("growth")} value="all" onChange={() => {}} />);
    expect(html).toMatch(/<button class="on" aria-pressed="true">all three<\/button>/);
  });
});

describe("a switch's tag while a change is held", () => {
  const rowOf = (key: string, value: unknown, def: unknown) =>
    ({ key, value, default: def, tag: "default" }) as unknown as AssumptionRow;
  const heldAt = (rows: AssumptionRow[], staged: Record<string, OptValue>) => ({
    row: (k: string) => rows.find((r) => r.key === k),
    isHeld: (s: WiredSwitch) => s.id in staged,
    valueOf: (s: WiredSwitch) => staged[s.id],
  });

  it("is D when the held value is the default and U otherwise, for a switch over a number too", async () => {
    // Held.tsx reads the API's host from the window when it loads
    vi.stubGlobal("window", { location: { origin: "http://gisele.test", href: "http://gisele.test/" } });
    const { sourceTag } = await import("./components/Held");
    vi.unstubAllGlobals();
    const price = sw("price-response") as WiredSwitch;
    const elasticity = [rowOf("block4.elasticity", -0.5, 0)]; // an old run, at -0.5
    expect(sourceTag(heldAt(elasticity, { "price-response": false }), price)).toBe("default");
    expect(sourceTag(heldAt([rowOf("block4.elasticity", 0, 0)], { "price-response": true }), price)).toBe("user");
    // not held: the row's own tag
    expect(sourceTag(heldAt(elasticity, {}), price)).toBe("default");
    // a boolean switch as before
    const season = sw("seasonality") as WiredSwitch;
    const seasonRow = [rowOf("block4.productive_seasonality", false, false)];
    expect(sourceTag(heldAt(seasonRow, { seasonality: true }), season)).toBe("user");
    expect(sourceTag(heldAt(seasonRow, { seasonality: false }), season)).toBe("default");
  });
});

describe("what each switch re-runs", () => {
  it("lists every wired switch with the steps and pages the graph gives it", () => {
    const html = renderToStaticMarkup(<RerunTable g={fixture.graph as unknown as GraphExport} incomeGraph={fixture.income_graph as unknown as GraphExport} />);
    // Who connects, everyone from year N, is the 34th; P5: electric cooking and its take-up the
    // 35th and 36th; the connection share and the public facilities the 37th and 38th;
    // The PV siting switch the 39th; the population plan's productive users from population the 40th
    expect((html.match(/<tr data-switch=/g) ?? []).length).toBe(40);
    expect(html).toContain("Demand with income feedback");
    expect(html).toContain("supply, network, costs and business model");
    expect(/<tr data-switch="pv-siting">.*?<\/tr>/.exec(html)?.[0]).toContain("a job after the run");
  });

  it("says the income feedback row is loading until its own graph lands, never 0 steps", () => {
    const html = renderToStaticMarkup(<RerunTable g={fixture.graph as unknown as GraphExport} incomeGraph={null} />);
    // Who connects, everyone from year N, is the 34th; P5: electric cooking and its take-up the
    // 35th and 36th; the connection share and the public facilities the 37th and 38th;
    // The PV siting switch the 39th; the population plan's productive users from population the 40th
    expect((html.match(/<tr data-switch=/g) ?? []).length).toBe(40);
    const row = /<tr data-switch="income-feedback">.*?<\/tr>/.exec(html)?.[0] ?? "";
    expect(row).toContain("Loading the graph with this switch on");
    expect(row).not.toContain("0 steps");
    expect(html).not.toContain("Demand with income feedback");
    expect(html).toContain("supply, network, costs and business model");
  });
});

describe("the link to an Assumptions row", () => {
  it("hands the row's key to the next list that opens, once", async () => {
    const { askRow, takeRow } = await import("./assumptionLink");
    askRow("block6.max_unserved_share");
    expect(takeRow()).toBe("block6.max_unserved_share");
    expect(takeRow()).toBeNull();
  });
});
