// Hydro on Supply, on block 6's own output for its test fixture
// (fixtures/hydro-sizing.json, seven runs of the flat 20 kW scheme): a confirmed scheme on a
// complete bill and a supplied layout sizes the run and the panel says so, with its bill, its tie
// to the mini-grid power house, the dry-season power arriving, the cost basis and licensing flag; a
// scheme 400 m from the power house sizes the run on what arrives after the tie; a priced subtotal
// and the D layout stay beside and say why; an unconfirmed scheme never sizes the run; a batch
// reach under the gate after the tie is not sized and says so; no scheme says why; and nothing
// shows with the switch off.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import {
  HYDRO_COST_CAVEAT,
  HydroSizing,
  besideReason,
  dispatchedSentence,
  drySentence,
  hydroOf,
  hydroSummary,
  printsHydroCost,
  tieSentence,
  withOwnHydro,
} from "./hydroSizing";
import cases from "../fixtures/hydro-sizing.json";
import type { Rec } from "./common";
import { DASH, billedM, schemeDrawing, schemeLayers } from "./schemeDrawing";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
const render = (b: unknown) => text(renderToStaticMarkup(<HydroSizing b={b} />));

describe("hydro on Supply", () => {
  it("says first that hydro's cost is provisional wherever a hydro cost is printed, and nowhere else", () => {
    const states = Object.entries(cases);
    expect(states.length).toBe(7);
    // the states that print a candidate's cost, a bill or a tie; no scheme and a refused gate print none
    const priced = ["layout", "remote", "run", "subtotal", "unconfirmed"];
    for (const [name, b] of states) {
      const html = render(b);
      const has = html.includes("Hydro's cost here is provisional: method under test against independent bills. It is a curve through four class rates (cost = 6,026 x kWe^1.0026, USD 2025), which lies 0.60 to 2.16 times those rates; the method came out 0.38 to 2.32 times the built schemes it was tested against.");
      expect([name, has], name).toEqual([name, priced.includes(name)]);
      expect([name, printsHydroCost(hydroOf(b) as Rec)]).toEqual([name, priced.includes(name)]);
      if (has) expect(html.indexOf('data-testid="hydro-cost-caveat"'), name).toBeLessThan(html.indexOf('data-testid="hydro-summary"'));
    }
    expect(render(cases.none)).not.toContain("hydro-cost-caveat");
    expect(render(cases.none)).toContain("No hydro scheme to size");
    const later = { sizes: {}, hydro: { status: "not_computed", note: "The hydro schemes are written by the final sizing." } };
    expect(render(later)).toContain("The hydro schemes are written by the final sizing.");
    expect(render(later)).not.toContain("hydro-cost-caveat");
    expect(render(cases.gate)).not.toContain("hydro-cost-caveat");
    // B1: the label, with the curve's misfit to the class rates and the method's tested range
    expect(HYDRO_COST_CAVEAT).toContain("provisional: method under test against independent bills");
    expect(HYDRO_COST_CAVEAT).toContain("0.60 to 2.16 times");
    expect(HYDRO_COST_CAVEAT).toContain("0.38 to 2.32 times");
    expect(HYDRO_COST_CAVEAT).not.toContain("overstated");
  });

  it("names the scheme the run holds, against no hydro, with its bill and tie line", () => {
    const html = render(cases.run);
    expect(html).toContain("Hydro in the run's sizing");
    expect(html).toContain(
      "The run holds the scheme on reach 11300001: 20 kW, chosen against no hydro on complete cost (USD 2,226,014 against USD 2,410,239), the rest of the plant sized around it.",
    );
    expect(html).toContain('data-testid="hydro-candidates"');
    // the candidate is USD 184,224 below no hydro
    expect(html).toContain("USD -184,224");
    expect(html).toContain('data-testid="hydro-bill"');
    expect(html).toContain("turbine, generator and controls");
    expect(html).toContain("The run's scheme, its estimated bill");
    expect(html).toContain("Access covered");
    expect(html).not.toContain("provisional: delivered power");
    // the powerhouse on the power house's bus: a tie of nothing, and nothing lost
    expect(html).toContain(
      "The tie line to the mini-grid power house: LV, 0 m, USD 0 for the tie line and its end units at catalogue rates, before additions",
    );
    expect(html).not.toContain("of hardware");
    expect(html).toContain("The powerhouse end is the scheme's local board");
    expect(html).toContain("from the scheme's powerhouse to the mini-grid power house");
    // a year of available power before dispatch, named for what it is
    expect(html).toContain(
      "Over a year of the scheme's available power, before dispatch: a potential export of 175,200 kWh, losses of 0 kWh at that export, and 175,200 kWh of power available to the mini-grid, the power the run is sized on",
    );
    expect(html).not.toMatch(/kWh sent|kWh arriving/);
    // the loss text names the power factor the tie applied
    expect(html).toContain("at the 0.90 power factor");
    expect(html).not.toContain("interim tie rule");
    expect(html).toContain('data-testid="hydro-dry"');
    expect(html).toContain("Dry-season power reaching the power house after the tie: 18 kW (18 kW at the turbine) at the 0.2 share");
    expect(html).toContain('data-testid="hydro-cost-basis"');
    expect(html).toContain("The choice is on block 6's basis");
    // the flag on the plant the run sizes, with its hydro
    expect(html).toContain("Licensing (MOZ, 1010.4 kW of plant): establishment and operation licences.");
    expect(html).toContain("No firm credit");
    // the tie's and the dry-season sentences name no person and no block
    const notes = html.slice(html.indexOf('data-testid="hydro-tie"'), html.indexOf('data-testid="hydro-cost-basis"'));
    expect(notes).not.toMatch(/block \d/i);
  });

  it("sizes the run on a scheme 400 m from the power house, on what arrives after the tie", () => {
    const html = render(cases.remote);
    expect(html).toContain("Hydro in the run's sizing");
    expect(html).toContain("The run holds the scheme on reach 11300001: 20 kW");
    expect(html).toContain("The tie line to the mini-grid power house: LV, 400 m, USD 5100 for the tie line and its end units");
    expect(html).toContain(
      "It carries up to 21.8 kW (the 5% voltage-drop margin binds). Over a year of the scheme's available power, before dispatch: a potential export of 175,200 kWh, losses of 9387 kWh at that export, and 165,813 kWh of power available to the mini-grid, the power the run is sized on",
    );
    expect(html).toContain("17.13 kW (18 kW at the turbine) at the 0.2 share");
    expect(html).not.toContain("provisional: delivered");
    expect(html).not.toContain("no-loss comparison");
  });

  it("reads a confirmed scheme's tie and the power that arrives even when it loses to no hydro", () => {
    // the remote case's scheme, confirmed, at a cost above no hydro: the run sizes no hydro
    const h = cases.remote.hydro as Rec;
    const [c] = h.candidates as Rec[];
    const lost = {
      ...cases.remote,
      hydro: {
        ...h,
        run: null,
        run_sizing: null,
        chosen: null,
        candidates: [{ ...c, beats_no_hydro: false, eligible: false, npc_usd: 9_000_000 }],
      },
    };
    const html = render(lost);
    expect(html).toContain("Hydro beside the run");
    expect(html).toContain("No scheme beats no hydro on complete cost");
    expect(html).toContain("The scheme beside the run, its estimated bill");
    expect(html).toContain("The tie line to the mini-grid power house: LV, 400 m");
    // a scheme that lost to no hydro sizes nothing: the hydro option was evaluated on the power
    expect(html).toContain("165,813 kWh of power available to the mini-grid, the power the hydro option was evaluated on");
    expect(html).not.toContain("the power the run is sized on");
    expect(html).toContain('data-testid="hydro-dry"');
    // nothing was dispatched: no dispatched line
    expect(html).not.toContain("hydro-dispatched");
    // an unconfirmed scheme that loses is not detailed
    const batch = { ...lost, hydro: { ...lost.hydro, candidates: [{ ...lost.hydro.candidates[0], confirmed: false }] } };
    expect(render(batch)).not.toContain('data-testid="hydro-tie"');
  });

  it("prints no comment number in any state", () => {
    for (const [name, b] of Object.entries(cases)) {
      const html = render(b);
      expect([name, html.match(/#\d+|\d{9,}/i)?.[0] ?? null]).toEqual([name, null]);
    }
  });

  it("keeps a priced subtotal beside the run as a diagnostic and says why", () => {
    const html = render(cases.subtotal);
    expect(html).toContain("Hydro beside the run");
    expect(html).toContain(
      "The scheme on reach 11300001 comes in below no hydro only on a priced subtotal, a diagnostic, (USD 2,226,014 against USD 2,410,239), but the run doesn't hold it",
    );
    expect(html).toContain("a priced subtotal never becomes the run's sizing");
    expect(html).toContain(", a priced subtotal");
    expect(html).toContain("The scheme beside the run, its estimated bill");
    expect(html).toContain("Not priced: hydro access not priced");
    // the verdict's total is no hydro's, and the flag reads the plant the run sizes
    expect(html).toContain("Complete cost without unconfirmed hydro USD 2,410,239, with it USD 2,410,239");
    expect(html).toContain("Licensing (MOZ, 1123.4 kW of plant)");
    expect(html).not.toContain('data-testid="hydro-cost-basis"');
  });

  it("keeps the D layout beside the run until a layout is supplied", () => {
    const html = render(cases.layout);
    expect(html).toContain("Hydro beside the run");
    expect(html).toContain("The scheme on reach 11300001 comes in below no hydro (USD 2,226,014 against USD 2,410,239), but the run doesn't hold it");
    expect(html).toContain("the scheme's layout is not supplied");
    expect(html).toContain("Layout unconfirmed");
  });

  it("says a batch reach under the dry-season gate after the tie is not sized", () => {
    const html = render(cases.gate);
    expect(html).toContain(
      "Delivered dry-power gate failure: 4.00 kW of dry-season power reaches the power house after the tie, under the 5 kW a batch reach needs, so it is not admitted",
    );
    expect(html).not.toContain("not evaluated: delivered");
  });

  it("keeps both delivered rows on a refused gate, and says the looser pass admits nothing", () => {
    const h = cases.gate.hydro as Rec;
    const [c] = h.candidates as Rec[];
    const dry = {
      gate_kw: 5,
      centre: { status: "computed", share: 0.2, terminals_kw: 5, delivered_kw: 4.8, passes: false },
      looser: { status: "computed", share: 0.33, terminals_kw: 6, delivered_kw: 5.712, passes: true, role: "a sensitivity", admits: false },
    };
    const html = render({ ...cases.gate, hydro: { ...h, candidates: [{ ...c, dry }] } });
    expect(html).toContain("Delivered dry-power gate failure");
    expect(html).toContain("4.8 kW (5 kW at the turbine) at the 0.2 share");
    expect(html).toContain("5.71 kW (6 kW at the turbine) at the 0.33 share, a sensitivity that admits nothing on its own");
    // a scheme with no dry evidence reads not evaluated, apart from a failure
    const none = render({
      ...cases.gate,
      hydro: {
        ...h,
        candidates: [{ ...c, status: "gate_not_evaluated", reason: "delivered dry-power gate not evaluated: the dry-season power at the 0.2 share is not read for this scheme" }],
      },
    });
    expect(none).toContain("Delivered dry-power gate not evaluated");
    expect(none).not.toContain("not evaluated: delivered");
  });

  it("writes the tie and the dry-season sentences from the record alone", () => {
    const moved = tieSentence({ kind: "LV", length_m: 500, capex_usd: 6000, basis: "b", endpoint: "e", length_earlier_root_m: 400 });
    expect(moved).toContain("The power house moved: the tie was 400 m to the proposed power house, and is rated and sized again to the new one.");
    const none = drySentence({ gate_kw: 5, centre: { status: "not_evaluated", share: 0.2, note: "not evaluated: no flow" }, looser: { status: "not_evaluated", share: 0.33 } });
    expect(none).toContain("not evaluated at the 0.2 share");
    expect(none).toContain("Not evaluated: no flow.");
  });

  it("never sizes the run on an unconfirmed scheme", () => {
    const r = hydroOf(cases.unconfirmed) as Rec;
    expect(r.run_sizing).toBeNull();
    const html = render(cases.unconfirmed);
    expect(html).toContain("UNCONFIRMED: passes every test");
    // a batch's scheme reads access not priced: a subtotal, a diagnostic only
    expect(html).toContain(
      "No scheme beats no hydro on a complete bill (USD 2,410,239), so the run sizes no hydro. Reach 11300001 comes in below it only on a priced subtotal, a diagnostic beside the run.",
    );
    expect(html).toContain("Complete cost without unconfirmed hydro USD 2,410,239, with it USD 2,410,239");
  });

  it("says why there is no scheme, and shows nothing with the switch off", () => {
    expect(hydroSummary(hydroOf(cases.none) as Rec)).toBe("No hydro scheme to size: no reach confirmed.");
    expect(render(cases.none)).toContain("Licensing (UGA");
    expect(render({ sizes: {} })).toBe("");
    expect(hydroOf({})).toBeNull();
  });

  it("says a pass holds the run's scheme, and a failure by its reason", () => {
    expect(hydroSummary({ status: "held" })).toContain("held at its rating");
    expect(hydroSummary({ status: "not_evaluated", reason: "no hydro did not solve: infeasible" })).toBe(
      "Hydro is not evaluated: no hydro did not solve: infeasible.",
    );
  });

  it("lists the scheme drawn on the map, each length the bill's, estimated or entered", () => {
    const b5 = {
      hydro_reaches: {
        schemes: [
          {
            reach_id: 11300001,
            intake: { lon: 35.0, lat: -15.0 },
            powerhouse: { lon: 35.004, lat: -15.0 },
            access_road: { lon: 35.004, lat: -15.006, distance_m: 663.4 },
          },
        ],
      },
    };
    const drawing = schemeDrawing(cases.remote, b5);
    const html = text(renderToStaticMarkup(<HydroSizing b={cases.remote} drawing={drawing} />));
    const run = (cases.remote.hydro as Rec).run as Rec;
    const bill = run.bill as Rec;
    const rows = [...html.matchAll(/<tr data-part="([a-z]+)"><td>([^<]+)<\/td><td class="n">([^<]+)<\/td><td>([^<]+)<\/td><\/tr>/g)].map(
      (m) => [m[1], m[2], m[3], m[4]],
    );
    expect(rows).toEqual([
      ["intake", "intake", "–", "estimated"],
      ["penstock", "penstock", `${billedM(bill, "penstock")} m`, "entered"],
      ["powerhouse", "powerhouse", "–", "estimated"],
      ["tie", "LV tie line to the mini-grid power house", `${(run.tie_line as Rec).length_m} m`, "estimated"],
      ["access", "access road to the nearest mapped road", "663 m", "estimated"],
    ]);
    expect(html).toContain("The scheme on the map: every line is straight and schematic, not a routed design");
    // the drawing's own words name no person, block or comment
    const drawn = html.slice(html.indexOf('data-testid="hydro-drawing-head"'), html.indexOf("</table>", html.indexOf('data-testid="hydro-drawing"')));
    expect(drawn.match(/#\d+|\d{9,}|block \d/i)?.[0] ?? null).toBeNull();
    // no table without a drawing, or for another reach than the one the panel details
    expect(render(cases.remote)).not.toContain('data-testid="hydro-drawing"');
    // the link that fits the map to the scheme shows only where the page can fly the map
    expect(html).not.toContain("Show the scheme on the map");
    const linked = text(renderToStaticMarkup(<HydroSizing b={cases.remote} drawing={drawing} onShowDrawing={() => undefined} />));
    expect(linked).toContain('data-testid="hydro-drawing-show"');
    expect(linked).toContain("Show the scheme on the map");
    const other = { ...drawing!, reach_id: 1 };
    expect(text(renderToStaticMarkup(<HydroSizing b={cases.remote} drawing={other} />))).not.toContain('data-testid="hydro-drawing"');
    // the run holds this scheme: no word of beside
    expect(html).not.toContain("hydro-drawing-beside");
    // a confirmed scheme the run does not hold says so above its parts
    const beside = schemeDrawing(cases.layout, b5);
    expect(beside?.held).toBe(false);
    const said = text(renderToStaticMarkup(<HydroSizing b={cases.layout} drawing={beside} />));
    expect(said).toContain('data-testid="hydro-drawing-beside"');
    expect(said).toContain("This scheme is beside the run, not in the design</b>: it is drawn dashed, and the run's sizing and costs");
    // inside the country, no border sentence
    expect(html).not.toContain("hydro-drawing-border");
  });

  it("says on Supply that a confirmed scheme across the border needs the neighbour's consent", () => {
    const note =
      "its intake or powerhouse lies across the border, outside Mozambique: a scheme across the border needs the neighbouring country's consent, which the tool does not model";
    const b5 = { hydro_reaches: { schemes: [{ reach_id: 11300001, intake: { lon: 35.0, lat: -15.0 }, powerhouse: { lon: 35.004, lat: -15.0 }, border_note: note }] } };
    const html = text(renderToStaticMarkup(<HydroSizing b={cases.remote} drawing={schemeDrawing(cases.remote, b5)} />));
    expect(html).toContain(`<span data-testid="hydro-drawing-border">Its intake or powerhouse lies across the border, outside Mozambique: a scheme across the border needs the neighbouring country's consent, which the tool does not model.</span>`);
  });

  it("keeps the scheme on Supply once MicroGridsPy's re-cost, with no hydro record, is shown", () => {
    const b5 = { hydro_reaches: { schemes: [{ reach_id: 11300001, intake: { lon: 35.0, lat: -15.0 }, powerhouse: { lon: 35.004, lat: -15.0 } }] } };
    // the re-cost carries block 6's hydro record only when the run holds a scheme
    const recost: Rec = { engine: "MicroGridsPy", sizes: { pv_kwp: 6.3 } };
    const shown = withOwnHydro(recost, cases.remote) as Rec;
    expect(hydroOf(shown)).toBe(hydroOf(cases.remote));
    expect(shown.sizes).toBe(recost.sizes);
    expect(schemeDrawing(shown, b5)?.reach_id).toBe(11300001);
    expect(render(shown)).toBe(render(cases.remote));
    // a record of its own is kept, and nothing is added where block 6 has none
    const held = { ...recost, hydro: { status: "computed", candidates: [] } };
    expect(withOwnHydro(held, cases.remote)).toBe(held);
    expect(withOwnHydro(recost, { sizes: {} })).toBe(recost);
    expect(withOwnHydro(undefined, cases.remote)).toBeUndefined();
  });

  it("shows the run's dispatched hydro on its own line, only where the run holds a scheme", () => {
    const energy = {
      hydro_available: { value: 165_813.2, unit: "kWh/year" },
      hydro_used: { value: 120_400.6, unit: "kWh/year" },
      hydro_spilled: { value: 45_412.6, unit: "kWh/year" },
    };
    const held = { ...cases.remote, energy_kwh: energy };
    expect(dispatchedSentence(held)).toBe(
      "Hydro dispatched in the run: 120,401 kWh in the design year, of the 165,813 kWh available at the power house; 45,413 kWh spilled.",
    );
    const html = render(held);
    expect(html).toContain('data-testid="hydro-dispatched"');
    expect(html.indexOf('data-testid="hydro-dispatched"')).toBeGreaterThan(html.indexOf('data-testid="hydro-tie"'));
    // beside the run nothing is dispatched, whatever the energy says
    expect(render({ ...cases.layout, energy_kwh: energy })).not.toContain("hydro-dispatched");
    expect(dispatchedSentence(cases.remote)).toBeNull();
  });

  it("says beside the dashed drawing why the scheme is beside the run, and keeps it with MicroGridsPy's re-cost", () => {
    const b5 = { hydro_reaches: { schemes: [{ reach_id: 11300001, intake: { lon: 35.0, lat: -15.0 }, powerhouse: { lon: 35.004, lat: -15.0 } }] } };
    // the scheme the user confirmed costs more than no hydro on its complete bill
    const h = cases.remote.hydro as Rec;
    const [c] = h.candidates as Rec[];
    const lost: Rec = {
      ...cases.remote,
      hydro: { ...h, run: null, run_sizing: null, chosen: null, candidates: [{ ...c, beats_no_hydro: false, eligible: false, npc_usd: 9_000_000 }] },
    };
    const why = besideReason(hydroOf(lost) as Rec);
    expect(why).toBe(`It costs more than no hydro on its complete bill (USD 9,000,000 against USD 2,410,239). ${HYDRO_COST_CAVEAT}`);
    const drawing = schemeDrawing(lost, b5);
    expect(drawing?.held).toBe(false);
    const html = text(renderToStaticMarkup(<HydroSizing b={lost} drawing={drawing} />));
    const head = html.slice(html.indexOf('data-testid="hydro-drawing-head"'), html.indexOf('data-testid="hydro-drawing"'));
    expect(head).toContain('data-testid="hydro-drawing-reason"');
    expect(head).toContain(`Why: ${why}`);
    // the re-cost carries no hydro record: the reason and the dashes survive it
    const shown = withOwnHydro({ engine: "MicroGridsPy", sizes: { pv_kwp: 6.3 } }, lost);
    const after = schemeDrawing(shown, b5);
    expect(after?.held).toBe(false);
    expect((schemeLayers(after)[0].props as Rec).getDashArray).toEqual(DASH);
    expect(text(renderToStaticMarkup(<HydroSizing b={shown} drawing={after} />))).toContain(`Why: ${why}`);
    // any other dashed scheme gives its own reason
    expect(besideReason(hydroOf(cases.layout) as Rec)).toContain("The scheme's layout is not supplied");
    expect(besideReason(hydroOf(cases.subtotal) as Rec)).toContain("A priced subtotal never becomes the run's sizing");
    const unconfirmed = { ...lost, hydro: { ...(lost.hydro as Rec), chosen: 11300001, candidates: [{ ...c, confirmed: false }] } };
    expect(besideReason(hydroOf(unconfirmed) as Rec)).toBe("An unconfirmed scheme never sizes a run.");
    // a scheme the run holds is drawn solid, with no reason
    expect(besideReason(hydroOf(cases.run) as Rec)).toBeNull();
    expect(text(renderToStaticMarkup(<HydroSizing b={cases.remote} drawing={schemeDrawing(cases.remote, b5)} />))).not.toContain("hydro-drawing-reason");
  });

  it("writes the tie's words beside the run from the record: evaluated, not sized", () => {
    const tie = (((cases.remote.hydro as Rec).run as Rec).tie_line ?? {}) as Rec;
    expect(tieSentence(tie)).toContain("the power the hydro option was evaluated on");
    expect(tieSentence(tie, true)).toContain("the power the run is sized on");
  });
});
