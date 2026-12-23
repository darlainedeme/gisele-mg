// Wind sized beside the PV on Supply: the default case at the plot with each class's kW as a
// fractional screen, the optimistic case labelled with its two branches and its tie line, and
// nothing with the switch off.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { WindSizing, checkLine, sideCase, swappedWindOf, windOf } from "./windSizing";
import { swapBlocks } from "../sizing";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const b6 = {
  wind: {
    screen: "a fractional-class screen: each class's kW is continuous, not whole turbines",
    firm: "wind counts for none of the power floor",
    curtailment: "the hour's surplus is split between PV and wind",
    mgpy: "MicroGridsPy carries no wind yet",
    default: {
      placement: "plot",
      kw: 25,
      available_kwh: 61000,
      used_kwh: 52000,
      curtailed_kwh: 9000,
      classes: [{ turbine_class: "20 kW", hub_m: 24, hub_mean_ms: 5.12, capacity_factor: 0.28, kw: 25, turbines_equivalent: 1.25 }],
    },
    optimistic: {
      label: "optimistic case",
      status: "computed",
      distance_m: 1480,
      chosen: "no wind",
      sizes: { pv_kwp: 40, wind_kw: 0 },
      lcoe_usd_kwh: 0.412,
      tie_line: { kind: "MV", length_m: 1480, capex_usd: 39000, transformer_kva: 112, basis: "straight-line distance, a D approximate case" },
      branches: [
        { branch: "no wind", npc_usd: 160000 },
        { branch: "wind at the windiest cell with its tie line", npc_usd: 200000, tie_npc_usd: 100000 },
      ],
    },
  },
};

describe("wind sized beside the PV on Supply", () => {
  it("shows the default case's classes as a fractional screen, never firm", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={b6} />));
    expect(html).toContain("25 kW of wind at the plot: 61 MWh/yr it could make, 52 MWh/yr used, 9 MWh/yr spilled.");
    expect(html).toContain('data-testid="wind-classes"');
    expect(html).toContain("1.25");
    expect(html).toContain("not whole turbines");
    expect(html).toContain("Wind counts for none of the power floor");
    expect(html).toContain("MicroGridsPy carries no wind yet");
  });

  it("labels the optimistic case and compares its two whole branches", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={b6} />));
    expect(html).toContain("Optimistic case: wind on the windiest cell nearby");
    expect(html).toContain("wind doesn't pay for its tie line");
    expect(html).toContain('data-testid="wind-branches"');
    expect(html).toContain("USD 200,000");
    expect(html).toContain("with a 112 kVA transformer at each end");
    expect(html).toContain("never its sizing");
  });

  it("says the optimistic case's tie is loss-free, and only on a run that records it", () => {
    const scope = "the tie line is loss-free here: its losses are not priced and the power it delivers is not reduced";
    const on = { wind: { ...b6.wind, optimistic: { ...b6.wind.optimistic, tie_scope: scope } } };
    const html = text(renderToStaticMarkup(<WindSizing b={on} />));
    expect(html).toContain(" The tie line is loss-free here: its losses are not priced and the power it delivers is not reduced.");
    expect(html).not.toContain("Its scope:");
    expect(html).toContain("Optimistic case: wind on the windiest cell nearby (provisional)");
    expect(text(renderToStaticMarkup(<WindSizing b={b6} />))).not.toContain("loss-free");
  });

  it("says when there is no optimistic case", () => {
    const one = { wind: { ...b6.wind, optimistic: { label: "optimistic case", status: "none", note: "one case, the default" } } };
    const html = text(renderToStaticMarkup(<WindSizing b={one} />));
    expect(html).toContain("one case, the default");
    expect(html).not.toContain('data-testid="wind-branches"');
  });

  it("shows nothing with the switch off", () => {
    expect(windOf({})).toBeNull();
    expect(renderToStaticMarkup(<WindSizing b={{}} />)).toBe("");
  });
});

// MicroGridsPy's re-cost swapped in: the swapped block 6 keeps block 6's wind record in its shape
// and carries MicroGridsPy's fractional-mix diagnostic beside it, as `mgpy_bridge.as_block6` writes
// them
const mgpyWind = {
  carried: true,
  label: "a fractional-mix diagnostic with a rounded procurement allowance",
  classes: [{ turbine_class: "20 kW", rated_kw: 20, preview_kw: 25 }],
  mgpy_kw: 21.5,
  largest_class: "20 kW",
  rated_kw: 20,
  max_kw: 100,
  allowance: { status: "feasible", turbines: 2, kw: 40, extra_kw: 18.5, extra_npc_usd: 127100, share_of_npc: 0.31, counted: false },
  note: "the rounded procurement allowance is shown beside the result and never added to the run's net present cost or block 8's costs",
};
const swappedB6 = { status: "computed", sizes: { wind_kw: { value: 21.5, unit: "kW", tag: "default" } }, wind: b6.wind, wind_mgpy: mgpyWind };

describe("wind on Supply once MicroGridsPy's re-cost is swapped in", () => {
  const blocks = { block6: b6, block6_mgpy: { status: "computed", wind: mgpyWind } };
  const swapped = swapBlocks(blocks, { block6: swappedB6, block8: {}, block9: {} });

  it("keeps the preview's record and shows MicroGridsPy's wind beside it, never 'no wind'", () => {
    expect(swapped.block6).toBe(swappedB6);
    expect(swappedWindOf(swapped.block6)).toBe(mgpyWind);
    const html = text(renderToStaticMarkup(<WindSizing b={swapped.block6} />));
    expect(html).not.toContain("No wind at the plot");
    expect(html).not.toContain("none on this run");
    expect(html).toContain("Wind at the plot, the default case (provisional): the preview's sizing");
    expect(html).toContain("25 kW of wind at the plot");
    expect(html).toContain('data-testid="wind-swapped"');
    expect(html).toContain("MicroGridsPy's wind: a fractional-mix diagnostic");
    expect(html).toContain("MicroGridsPy sizes 21.5 kW of the mix, continuous: the result, costed as it is.");
    expect(html).toContain("Rounded procurement allowance, not counted: 2 turbines of the 20 kW class");
    // the optimistic record stays the preview's, labelled
    expect(html).toContain("Optimistic case: wind on the windiest cell nearby");
  });

  it("would contradict itself on the old head's shape, MicroGridsPy's read-back under wind (the control)", () => {
    const old = { status: "computed", sizes: swappedB6.sizes, wind: mgpyWind };
    const html = text(renderToStaticMarkup(<WindSizing b={old} />));
    expect(html).toContain("No wind at the plot");
    expect(html).toContain("none on this run");
  });

  it("shows MicroGridsPy's block alone on a swapped block with no record of block 6's", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={{ wind_mgpy: mgpyWind }} />));
    expect(html).toContain("MicroGridsPy's wind: a fractional-mix diagnostic");
    expect(html).not.toContain("No wind at the plot");
  });
});

// Whole machines, one class at a time at the installed price
const search = {
  classes: [
    {
      turbine_class: "20 kW",
      rated_kw: 20,
      price_usd_kw: 11704.97,
      relaxed_kw: 0,
      solved: 0,
      admissible: 5,
      candidates: [1, 2, 3, 4, 5].map((u) => ({ units: u, kw: 20 * u, step_usd: 0, cost_usd: null, ground: "bound" })),
    },
  ],
};
const step3 = {
  wind: {
    screen: "whole machines of one class at a time, each class at its own price",
    firm: "wind counts for none of the power floor",
    curtailment: "the hour's surplus is split between PV and wind",
    mgpy: "MicroGridsPy re-costs the default case's machines beside the preview",
    default: {
      placement: "plot",
      status: "none_built",
      units: 0,
      kw: 0,
      turbine_class: null,
      note: "No wind was built in this case.",
      classes: [{ turbine_class: "20 kW", hub_m: 24, hub_mean_ms: 5.12, capacity_factor: 0.28, units: 0, kw: 0, turbines_equivalent: 0 }],
      search,
    },
    optimistic: {
      label: "optimistic case",
      status: "computed",
      distance_m: 1480,
      chosen: "no wind",
      units: 0,
      sizes: { pv_kwp: 40, wind_kw: 0 },
      lcoe_usd_kwh: 0.401,
      tie_line: { kind: "none", length_m: 1480, power_kw: 0, capex_usd: 0 },
      branches: [
        { branch: "no wind", npc_usd: 160000 },
        { branch: "wind at the windiest cell with its tie line", status: "none_built", npc_usd: null, tie_npc_usd: null, units: 0, wind_kw: 0 },
      ],
      none_built: {
        smallest_class: "20 kW",
        text: "No wind was built in this case, so it buys no tie line. One machine of the smallest passing class would need a tie line costing USD 39,235.",
      },
    },
    low_price: {
      label: "low-price sensitivity",
      status: "computed",
      price_usd_kw: 3500,
      built: true,
      turbine_class: "20 kW",
      units: 5,
      wind_kw: 100,
      npc_usd: 2265773.86,
      run_npc_usd: 2493379.76,
    },
  },
};

describe("wind's whole machines on Supply", () => {
  it("says none built, never USD 0, with the class's price and the search's counts", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={step3} />));
    expect(html).toContain("No wind was built in this case.");
    expect(html).toContain("<th class=\"n\">Machines</th>");
    expect(html).toContain("USD 11,705 a kW");
    expect(html).toContain("none built");
    expect(html).not.toContain("USD 0 ");
    expect(html).toContain("20 kW at USD 11,705 a kW: the relaxed LP takes 0 kW; 0 of 5 counts solved, 5 on the bound skipped.");
  });

  it("gives one sentence for an optimistic case that builds none, and no tie line", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={step3} />));
    expect(html).toContain(
      "No wind was built in this case, so it buys no tie line. One machine of the smallest passing class would need a tie line costing USD 39,235.",
    );
    expect(html).toContain("No tie line: none built.");
    expect(html).toMatch(/wind at the windiest cell with its tie line<\/td><td class="n">none built<\/td><td class="n">none built<\/td>/);
  });

  it("shows the built machines and their rated tie", () => {
    const built = {
      wind: {
        ...step3.wind,
        default: {
          ...step3.wind.default,
          status: "built",
          units: 2,
          kw: 40,
          turbine_class: "20 kW",
          available_kwh: 98000,
          used_kwh: 90000,
          curtailed_kwh: 8000,
          classes: [{ ...step3.wind.default.classes[0], units: 2, kw: 40 }],
        },
        optimistic: {
          ...step3.wind.optimistic,
          chosen: "wind",
          units: 1,
          turbine_class: "20 kW",
          sizes: { pv_kwp: 38, wind_kw: 20 },
          tie_line: { kind: "MV", conductor: "ACSR 25 Gopher", length_m: 1480, power_kw: 20, capex_usd: 29280, transformer_kva: 50 },
          branches: [
            { branch: "no wind", npc_usd: 160000 },
            { branch: "wind at the windiest cell with its tie line", status: "built", npc_usd: 158000, tie_npc_usd: 41000, units: 1, wind_kw: 20 },
          ],
          none_built: undefined,
        },
      },
    };
    const html = text(renderToStaticMarkup(<WindSizing b={built} />));
    expect(html).toContain("2 x 20 kW machines, 40 kW of wind at the plot: 98 MWh/yr it could make");
    expect(html).toContain("1 x 20 kW machines pay for their tie line.");
    expect(html).toContain("The tie line: MV, ACSR 25 Gopher, 1480 m, USD 29,280 of capex, with a 50 kVA transformer at each end.");
  });

  it("puts the low-price sensitivity beside the run, never as its sizing", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={step3} />));
    expect(html).toContain('data-testid="wind-low-price"');
    expect(html).toContain("every class at USD 3500 a kW, the legacy equipment price: 5 x 20 kW machines, 100 kW");
    expect(html).toContain("Beside the run, never its sizing.");
  });
});

describe("the every-count check after the pages", () => {
  const agree = {
    status: "computed",
    agrees: true,
    note: "A full check of every machine count, run after these pages, chose the same machines: 2 x 20 kW.",
  };
  const differ = {
    status: "computed",
    agrees: false,
    note: "A full check of every machine count, run after these pages, chose 3 x 20 kW where this page's quick search chose 2 x 20 kW, USD 4,100 cheaper over the project. Re-run with every machine count searched to size the system on them.",
  };

  it("says nothing until the check has run, or where it wasn't needed", () => {
    expect(checkLine(undefined)).toBeNull();
    expect(checkLine({ status: "not_needed", note: "the pages searched every count" })).toBeNull();
    const html = renderToStaticMarkup(<WindSizing b={b6} check={{ status: "not_needed" }} onEveryCount={() => undefined} />);
    expect(html).not.toContain('data-testid="wind-check"');
    expect(html).not.toContain('data-testid="wind-check-run"');
  });

  it("confirms the machines in plain words and offers no re-run when the check agrees", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={b6} check={agree} onEveryCount={() => undefined} />));
    expect(html).toContain('data-testid="wind-check"');
    expect(html).toContain("chose the same machines: 2 x 20 kW.");
    expect(html).not.toContain('data-testid="wind-check-run"');
  });

  it("names both choices and the gap, and offers the re-run, when the check differs", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={b6} check={differ} onEveryCount={() => undefined} />));
    expect(html).toContain("chose 3 x 20 kW where this page's quick search chose 2 x 20 kW, USD 4,100 cheaper over the project.");
    expect(html).toContain('data-testid="wind-check-run"');
    expect(html).toContain("Add every machine count searched to the run</button>");
  });

  it("offers no button without a site to re-run", () => {
    const html = renderToStaticMarkup(<WindSizing b={b6} check={differ} />);
    expect(html).toContain('data-testid="wind-check"');
    expect(html).not.toContain('data-testid="wind-check-run"');
  });
});

describe("the side cases after the pages", () => {
  // block 6's record as it now stores the two side cases, left to the wind check
  const pending = {
    wind: {
      ...step3.wind,
      optimistic: {
        label: "optimistic case",
        status: "after_pages",
        note: "not evaluated yet. Wind on the windiest cell nearby, with its tie line, is sized after these pages, beside the run and never its sizing",
      },
      low_price: {
        label: "low-price sensitivity",
        status: "after_pages",
        note: "not evaluated yet. Every class at the legacy equipment price is sized after these pages, beside the run and never its sizing",
      },
    },
  };
  // the wind check once it has reported: the two records block 6 wrote before, under `sides`
  const reported = { status: "not_needed", note: "no full check is needed", sides: { optimistic: step3.wind.optimistic, low_price: step3.wind.low_price } };

  it("says in words that each is not evaluated yet until the check reports", () => {
    const html = text(renderToStaticMarkup(<WindSizing b={pending} />));
    expect(html).toContain("<b>Optimistic case:</b> not evaluated yet. Wind on the windiest cell nearby, with its tie line, is sized after these pages");
    expect(html).toContain("<b>Low-price sensitivity:</b> not evaluated yet. Every class at the legacy equipment price is sized after these pages");
    expect(html).not.toContain('data-testid="wind-branches"');
    expect(html).not.toContain("after_pages");
  });

  it("shows the check's cases as block 6 showed them before, once it reports", () => {
    const before = text(renderToStaticMarkup(<WindSizing b={step3} />));
    const after = text(renderToStaticMarkup(<WindSizing b={pending} check={reported} />));
    expect(after).toBe(before);
  });

  it("reads block 6's own record on an older run, whatever the check holds", () => {
    expect(sideCase(step3.wind, reported, "optimistic")).toBe(step3.wind.optimistic);
    expect(sideCase(pending.wind, { status: "computed" }, "low_price")).toBe(pending.wind.low_price);
  });
});

describe("the engines' note when a record leaves a part out", () => {
  it("joins only the parts there are, and shows no note with none", () => {
    const { screen: _screen, firm: _firm, ...rest } = b6.wind;
    const html = text(renderToStaticMarkup(<WindSizing b={{ wind: rest }} />));
    expect(html).toContain('data-testid="wind-engines">MicroGridsPy carries no wind yet.</div>');
    expect(html).not.toContain(". .");
    const { mgpy: _mgpy, ...none } = rest;
    expect(text(renderToStaticMarkup(<WindSizing b={{ wind: none }} />))).not.toContain('data-testid="wind-engines"');
  });
});
