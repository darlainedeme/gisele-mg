// The river reaches on Site and resource, on block 5's own reader for its test reaches
// (fixtures/hydro-reaches.json): each reach with its fall, RiverATLAS's lowest month as a labelled
// proxy, its dry-season power and its gate; "Use this reach" for every reach but the confirmed one;
// a confirmed reach without a confirmed flow says why it isn't sized and offers the acceptance, for
// a valid RiverATLAS figure only; a newly chosen or cleared reach starts with none of the last
// one's inputs; nothing with the switch off.
import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import {
  ACCEPT,
  DESIGN,
  HEAD,
  HydroReaches,
  NATURAL,
  REACH,
  clearReach,
  confirmProposed,
  flowText,
  proposalReason,
  reachChecks,
  reachSelectionReason,
  takeWords,
  plain,
  reachLines,
  reachNumbers,
  reachesOf,
  reachesReason,
  schemeNote,
  selectReach,
  withAssumptions,
} from "./hydroReaches";
import cases from "../fixtures/hydro-reaches.json";
import type { Rec } from "./common";

const text = (html: string) => html.replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, "&");
const render = (b5: unknown, assumptions: Record<string, unknown> = {}) =>
  text(renderToStaticMarkup(<HydroReaches b5={b5} params={{ assumptions }} onRerun={() => undefined} />));

describe("why the reaches aren't read", () => {
  it("says the river data aren't in the tool for the country, never a storage path", () => {
    const missing = "cache/sources/hydrorivers/UGA/v10/manifest.json could not be read from the private store (NotFound)";
    expect(reachesReason(missing)).toBe("the river map and the river flow data aren't in the tool's data for this site's country yet");
    expect(reachesReason("cache/x could not be read from the private store (ClientError)")).not.toContain("cache/");
    expect(reachesReason("no reach within 5 km")).toBe("no reach within 5 km");
    const html = render({ hydro_reaches: { status: "not_evaluated", reason: missing, reaches: [] } });
    expect(html).toContain("Not evaluated: the river map and the river flow data aren't in the tool's data for this site's country yet.");
    expect(html).not.toContain("manifest.json");
  });
});

describe("the river reaches on Site and resource", () => {
  it("lists each reach with its fall, its flow as a proxy, its power and initial checks", () => {
    const html = render(cases.unconfirmed);
    expect(html).toContain('data-testid="hydro-reaches"');
    expect(html).toContain("3 river reaches within 5 km of the site");
    expect(html).toContain('30 m<div class="note">over\u00a0990\u00a0m</div>');
    expect(html).toContain("0.5 m³/s");
    expect(html).toContain("Passes the initial checks");
    expect(html).toContain("Fails on the drop in elevation");
    expect(html).toContain("More information needed on dry-season flow, dry-season power");
    // the dry-season power is the scheme's own; the share is the column's, named in its head
    // where the run holds it, and this older reading holds none
    expect(html).toContain('<span class="nw">Dry-season power,</span><br/><span class="nw">at the scheme</span>');
    expect(html).toContain("15.9 kW</td>");
    expect(html).not.toContain("kW at 20%");
    expect(html).toContain("straight schematic line between its estimated intake and powerhouse");
    // every reach can be confirmed, and none is
    expect(html.match(/Use this reach/g)?.length).toBe(3);
    expect(html).not.toContain('data-testid="hydro-confirmed"');
  });

  it("says why a confirmed reach isn't sized yet, and offers the acceptance", () => {
    const html = render(cases.confirmed, { [REACH]: 1 });
    expect(html.match(/Use this reach/g)?.length).toBe(2);
    expect(html).toContain("<b>confirmed</b>");
    expect(html).toContain("You confirmed reach 1. This reach can't be sized: no confirmed flow");
    expect(html).toContain("Accept the river data's flow, as labelled");
    expect(html).toContain("Clear the confirmed reach");
    expect(html).toContain('data-testid="hydro-own-figures"');
  });

  it("offers the acceptance only for a valid RiverATLAS figure", () => {
    // reach 2's lowest month is not evaluated: there is nothing to accept, only the user's figures
    const two = { hydro_reaches: { ...cases.confirmed.hydro_reaches, confirmed_reach: 2 } };
    const html = render(two, { [REACH]: 2 });
    expect(html).toContain("You confirmed reach 2.");
    expect(html).not.toContain("Accept the river data's flow");
    expect(html).toContain("Clear the confirmed reach");
    expect(html).toContain('data-testid="hydro-own-figures"');
  });

  it("names the candidate submitted for comparison once the flow is accepted, never sized", () => {
    const html = render(cases.accepted, { [REACH]: 1, [ACCEPT]: true });
    expect(html).toContain(
      "You confirmed reach 1 and its inputs: its scheme, with a design rating of 15.9 kW, is submitted for comparison with the run's other supply options. Whether the run holds it depends on its layout, bill and cost. Its flow: accepted by the user: Provisional hydro flow.",
    );
    expect(html).not.toContain("sizes its scheme");
    expect(html).toContain("Withdraw your acceptance of the river data's flow");
  });

  it("shows the cost model's refusal and the abstraction note beside the candidate", () => {
    const note = schemeNote(1, {
      rating_kw: 220,
      natural_label: "entered by the user",
      in_cost_range: false,
      reason: "the scheme's 220 kW is outside the cost model's range",
      abstraction_note: "the design take is above 20% of the natural flow",
    });
    expect(note).toContain("design rating of 220 kW");
    // the refusal leads, and a refused scheme is never "submitted for comparison"
    expect(note.startsWith(
      "You confirmed reach 1 and its inputs, but its scheme, with a design rating of 220 kW, is refused: the scheme's 220 kW is outside the cost model's range.",
    )).toBe(true);
    expect(note).not.toContain("submitted for comparison");
    expect(note).toContain("The design take is above 20% of the natural flow.");
    // in range and within the share: neither note
    expect(schemeNote(1, { rating_kw: 15.9, natural_label: "x", in_cost_range: true, reason: null, abstraction_note: null })).not.toContain("outside");
  });

  it("re-runs with the run's other edits kept", () => {
    expect(withAssumptions({ assumptions: { "block6.diesel_usd_l": 1.5 } }, { [REACH]: 3 })).toEqual({
      assumptions: { "block6.diesel_usd_l": 1.5, [REACH]: 3 },
    });
    expect(withAssumptions(undefined, { [ACCEPT]: true })).toEqual({ assumptions: { [ACCEPT]: true } });
  });

  it("starts reach B afresh after reach A's accepted proxy, the other edits kept", () => {
    const a = { assumptions: { "block6.diesel_usd_l": 1.5, [REACH]: 1, [ACCEPT]: true } };
    expect(selectReach(a, 3)).toEqual({
      assumptions: { "block6.diesel_usd_l": 1.5, [REACH]: 3, [ACCEPT]: false, [NATURAL]: 0, [DESIGN]: 0, [HEAD]: 0 },
    });
  });

  it("starts reach B afresh after reach A's own figures, the other edits kept", () => {
    const a = { assumptions: { "block6.diesel_usd_l": 1.5, [REACH]: 1, [NATURAL]: 2.2, [DESIGN]: 0.25, [HEAD]: 40 } };
    expect(selectReach(a, 3)).toEqual({
      assumptions: { "block6.diesel_usd_l": 1.5, [REACH]: 3, [ACCEPT]: false, [NATURAL]: 0, [DESIGN]: 0, [HEAD]: 0 },
    });
  });

  it("clears the reach with its inputs, so a later reach B starts afresh", () => {
    const a = { assumptions: { "block6.diesel_usd_l": 1.5, [REACH]: 1, [ACCEPT]: true, [NATURAL]: 2.2, [DESIGN]: 0.25, [HEAD]: 40 } };
    const cleared = clearReach(a);
    expect(cleared).toEqual({
      assumptions: { "block6.diesel_usd_l": 1.5, [REACH]: 0, [ACCEPT]: false, [NATURAL]: 0, [DESIGN]: 0, [HEAD]: 0 },
    });
    expect(selectReach(cleared, 2)).toEqual({
      assumptions: { "block6.diesel_usd_l": 1.5, [REACH]: 2, [ACCEPT]: false, [NATURAL]: 0, [DESIGN]: 0, [HEAD]: 0 },
    });
  });

  it("draws each reach's stretch on the map, the confirmed one marked", () => {
    const lines = reachLines(cases.confirmed);
    expect(lines.features.length).toBe(3);
    const one = lines.features.find((f) => (f.properties as Rec).reach_id === 1);
    expect((one?.properties as Rec).confirmed).toBe(true);
    expect(one?.geometry.type).toBe("LineString");
    // a straight link between the estimated endpoints, labelled so
    expect(String((one?.properties as Rec).schematic)).toContain("not the river's course");
  });

  it("carries HydroSHEDS's Exhibit B statement and RiverATLAS's credits wherever a reach shows", () => {
    const html = render(cases.unconfirmed);
    expect(html).toContain('data-testid="hydro-credits"');
    expect(html).toContain("incorporates data from the HydroSHEDS version 1 database");
    expect(html).toContain("© World Wildlife Fund, Inc. (2006-2022)");
    expect(html).toContain("WaterGAP v2.2 (Döll et al. 2003)");
    expect(html).toContain("EarthEnv-DEM90 (Robinson et al. 2014)");
    expect(html).toContain("RiverATLAS v1.0 (Linke et al. 2019), CC BY 4.0");
    expect(html).toContain("https://doi.org/10.1038/s41597-019-0300-6");
    expect(render({})).not.toContain("HydroSHEDS");
  });

  it("shows nothing with the switch off, and the gate in words", () => {
    expect(reachesOf({})).toBeNull();
    expect(render({})).toBe("");
    expect(reachChecks({ outcome: "admitted", gate: {} })).toBe("Passes the initial checks");
    expect(reachChecks({ outcome: "fails", gate: { head: "fail", distance: "fail" } })).toBe("Fails on the drop in elevation and distance to the site");
  });

  // E6: the tool proposes a river reach, with the Study options switch on
  it("numbers the reaches, marks the proposed one and offers to confirm it with one click", () => {
    const html = render(cases.proposed_sized);
    expect(html).toContain('data-testid="hydro-proposal"');
    expect(html).toContain("Reach 1 is proposed and sized beside the run");
    expect(html).toContain("Confirm reach 1 and the river data's flow");
    expect(html).toContain("<th class=\"n\">No.</th>");
    // the rows in the proposal's order, the first marked proposed
    const order = [...html.matchAll(/data-reach="(\d+)"/g)].map((m) => Number(m[1]));
    expect(order).toEqual([1, 4, 2, 3]);
    expect(html).toMatch(/data-reach="1" data-proposed="true" class="proposed"/);
    expect(html).toContain('<span class="proposed-mark">proposed</span>');
    // one click confirms the reach and accepts the flow shown with it, the last reach's inputs cleared
    expect(confirmProposed({ assumptions: { [NATURAL]: 2 } }, 1).assumptions).toEqual({
      [REACH]: 1,
      [ACCEPT]: true,
      [NATURAL]: 0,
      [DESIGN]: 0,
      [HEAD]: 0,
    });
  });

  it("asks for the proposed reach's flow in its own row when the river data has none", () => {
    const html = render(cases.proposed_flow);
    expect(html).toContain("Reach 1 is proposed, not sized. The river data gives no usable dry-season flow here.");
    expect(html).toContain('data-testid="hydro-proposed-flow"');
    expect(html).toContain("Size it with this flow");
    // the input sits on its own line across the table, right under the proposed row, so the
    // figures keep their width; no confirm button is offered
    const row = html.slice(html.indexOf('data-proposed="true"'));
    const nextReach = row.indexOf("data-reach=", 10);
    const after = row.slice(row.indexOf("</tr>"), nextReach > 0 ? nextReach : undefined);
    // first why the river data gives it no flow, then its own flow, each on a line across the table
    expect(after).toMatch(/^<\/tr><tr class="follow method proposed" data-reach-why="2"><td colSpan="7">Its flow: /);
    expect(after).toContain('<tr class="follow proposed" data-reach-action="2"><td colSpan="7">');
    expect(after.indexOf("data-reach-why")).toBeLessThan(after.indexOf("hydro-proposed-flow"));
    expect(row.slice(0, row.indexOf("</tr>"))).not.toContain("Use this reach");
    expect(html).not.toContain("Confirm reach 1");
  });

  it("puts each reach's number on the map, the proposed one marked", () => {
    const nums = reachNumbers(cases.proposed_sized);
    expect(nums.map((x) => x.rank)).toEqual([1, 2, 3, 4].slice(0, nums.length));
    expect(nums.find((x) => x.rank === 1)?.proposed).toBe(true);
    const lines = reachLines(cases.proposed_sized);
    expect(lines.features.filter((f) => (f.properties as Rec).proposed).length).toBe(1);
    // with the switch off nothing is numbered and the table keeps its columns
    expect(reachNumbers(cases.unconfirmed)).toEqual([]);
    expect(render(cases.unconfirmed)).not.toContain("No.</th>");
  });

  it("explains why each highlighted reach is there and keeps internal statuses out of the reading", () => {
    const selected = reachLines(cases.accepted).features.find((f) => f.properties?.confirmed);
    expect(selected?.properties?.number).toBe(1);
    expect(reachSelectionReason(cases.accepted)).toContain("you selected it");
    expect(reachSelectionReason(cases.proposed_sized)).toContain("most estimated dry-season power");
    // a reach proposed without passing says why beside the count of those that pass, from what
    // the run stores for it, so the vaguer line above gives way
    expect(reachSelectionReason(cases.proposed_flow)).toBeNull();
    expect(proposalReason(cases.proposed_flow)).toBe(
      "Reach 1 has the largest fall of the reaches the data could not check in full, 30 m, so it is proposed for a measured flow; it needs more information on dry-season flow and dry-season power.",
    );
    expect(render(cases.proposed_flow)).toContain('<span data-testid="hydro-proposal-reason"> Reach 1 has the largest fall');
    expect(proposalReason(cases.proposed_sized)).toBeNull();
    expect(reachSelectionReason(cases.unconfirmed)).toBeNull();
    for (const c of Object.values(cases)) expect(render(c)).not.toMatch(/\bgate\b|UNCONFIRMED|firm credit/i);
  });

  it("shows block 5's sentences without the bracketed setting name", () => {
    // the stored sentence keeps "(hydro_accept_proxy)" for the record; the page drops it
    const html = render(cases.confirmed, { [REACH]: 1 });
    expect(html).toContain("accept the river flow data's figure shown with its label.");
    expect(html).not.toMatch(/hydro_[a-z_]+\)/);
    expect(plain("a figure (hydro_accept_proxy) and (block5.hydro_reach) stay out")).toBe("a figure and stay out");
    expect(plain("no brackets here")).toBe("no brackets here");
  });

  it("says under each reach why it is not proposed across the border, and why none is proposed", () => {
    // the border rule: every reach stays listed and numbered
    const c = JSON.parse(JSON.stringify(cases.proposed_sized)) as Rec;
    const r = reachesOf(c) as Rec;
    const rows = r.reaches as Rec[];
    rows[rows.length - 1].border = "across";
    rows[rows.length - 1].border_note = "across the border, outside Mozambique, so it is not proposed";
    let html = render(c);
    expect(html).toContain('data-testid="reach-border">Across the border, outside Mozambique, so it is not proposed</div>');
    expect(html.match(/data-testid="reach-border"/g)?.length).toBe(1);
    // none proposable: the reason, no proposal, every reach still in the table
    delete r.proposal;
    r.proposal_note = "no reach is proposed: none has its intake and its powerhouse in Mozambique or within 500 m of its border";
    html = render(c);
    expect(html).toContain(
      'data-testid="hydro-proposal-note">No reach is proposed: none has its intake and its powerhouse in Mozambique or within 500 m of its border.</div>',
    );
    expect(html).not.toContain('data-testid="hydro-proposal"');
    expect([...html.matchAll(/data-reach="(\d+)"/g)].length).toBe(rows.length);
    // without the proposals, neither
    expect(render(cases.unconfirmed)).not.toMatch(/reach-border|hydro-proposal-note/);
  });

  it("says a confirmed reach across the border keeps its sizing and needs the neighbour's consent", () => {
    const note = schemeNote(1, {
      rating_kw: 15.9,
      natural_label: "x",
      border_note:
        "its intake or powerhouse lies across the border, outside Mozambique: a scheme across the border needs the neighbouring country's consent, which the tool does not model",
    });
    expect(note).toContain("design rating of 15.9 kW");
    expect(note).toContain("Its intake or powerhouse lies across the border, outside Mozambique: a scheme across the border needs the neighbouring country's consent, which the tool does not model.");
    expect(schemeNote(1, { rating_kw: 15.9, natural_label: "x" })).not.toContain("border");
  });

  it("names no internal parameter in the proposal", () => {
    for (const c of [cases.proposed_sized, cases.proposed_flow]) {
      const html = render(c);
      const note = html.slice(html.indexOf('data-testid="hydro-proposal"'), html.indexOf("</div>", html.indexOf('data-testid="hydro-proposal"')));
      expect(note).not.toMatch(/hydro_|slice/);
    }
  });
});

describe("Water, in full", () => {
  // a reach that fails on dry-season power, with the run's share, reserve and their notes
  const failing = {
    parameters: {
      hydro_share: { value: 0.2, note: "the share of each day's natural flow that may be taken, the centre case: 0.20 (Richter et al. 2012), a placeholder (D)" },
      hydro_reserve_fraction: { value: 0.2, note: "the environmental reserve, a share of each day's natural flow: 0.20" },
    },
    hydro_reaches: {
      status: "read",
      counted: 2,
      admitted: 0,
      radius_km: 5,
      proposal: { reach_id: 7, rank: 1, status: "not_sized", needs: "flow", sentence: "Reach 1 is proposed, not sized. The flow it could take in the dry season, 0.0028 m3/s, is below the 0.005 m3/s a scheme needs. Enter a measured flow if you have one." },
      reaches: [
        { reach_id: 7, rank: 1, outcome: "fails", border: "inside", gate: { head: "pass", q95: "fail", dry_kw: "fail", distance: "pass" }, fall_m: 44.5, line_fall_m: 25, over_m: 990, distance_m: 4171, flow: { outcome: "evaluated", lowest_month_m3s: 0.014 }, cases: [{ share: 0.2, dry_kw: 0.4, residual_q95_m3s: 0.0028 }] },
        { reach_id: 8, rank: 2, outcome: "fails", border: "inside", gate: { head: "fail", q95: "pass", dry_kw: "pass", distance: "pass" }, fall_m: 30, line_fall_m: 21.7, over_m: 960, distance_m: 587, flow: { outcome: "evaluated", lowest_month_m3s: 0.9 }, cases: [{ share: 0.2, dry_kw: 9.1, residual_q95_m3s: 0.18 }] },
      ],
    },
  };

  it("says why a reach that fails is proposed anyway, from its stored checks (point 4)", () => {
    // the fall the order reads is the smaller of the two readings: 25 m, against reach 2's 21.7 m
    expect(proposalReason(failing)).toBe(
      "Reach 1 has the largest fall of the reaches that fail a check, 25 m, so it is proposed for a measured flow; it fails on dry-season flow and dry-season power.",
    );
    // where a reach beyond the border has the larger fall, the sentence says which reaches it means
    const beyond = { ...failing, hydro_reaches: { ...failing.hydro_reaches, reaches: [...failing.hydro_reaches.reaches, { reach_id: 9, rank: 3, outcome: "fails", border: "outside", gate: { head: "pass" }, fall_m: 80, line_fall_m: 80, flow: {}, cases: [] }] } };
    expect(proposalReason(beyond)).toContain("of the reaches that fail a check in the country or near its border, 25 m");
    // and with a stored fall that doesn't bear "largest" out, it names the order instead
    const odd = { ...failing, hydro_reaches: { ...failing.hydro_reaches, reaches: [{ ...failing.hydro_reaches.reaches[0] }, { ...failing.hydro_reaches.reaches[1], fall_m: 60, line_fall_m: 60 }] } };
    expect(proposalReason(odd)).toContain("comes first of the reaches that fail a check in the study's order, by fall and then nearness");
  });

  it("names the take where the sentence gives it: the lowest month, the share and the take (point 5)", () => {
    const html = render(failing);
    expect(html).toContain(
      "The flow it could take in the dry season (lowest month 0.014 m³/s, of which 20% may be taken = 0.0028 m³/s) is below the 0.005 m³/s a scheme needs.",
    );
    // the table's lowest month is the same 0.014
    expect(html).toContain("0.014 m³/s");
    // the power's column names the share, read from the run, and the note says what it is
    expect(html).toContain('<span class="nw">Dry-season power,</span><br/><span class="nw">taking 20% of each day\'s flow</span>');
    expect(html).toContain(
      "20% is the share of each day's natural flow that may be taken (Richter et al. 2012), and the take never leaves less than the environmental reserve, 20% of the day's flow, in the river; both are the run's settings.",
    );
    // a note that carries its own references gives the author and year only
    const noted = { ...failing, parameters: { ...failing.parameters, hydro_share: { value: 0.2, note: "the share that may be taken: 0.20 (Richter et al. 2012), a placeholder (D)" } } };
    expect(render(noted)).toContain("may be taken (Richter et al. 2012), and");
    // a take that isn't the share of the lowest month alone says so, never a wrong product
    expect(takeWords("The flow it could take in the dry season, 0.002 m3/s, is below the 0.005 m3/s a scheme needs.", failing.hydro_reaches.reaches[0], 0.2)).toContain(
      "0.002 m³/s of the lowest month's 0.014 m³/s, after the environmental reserve and any other committed use",
    );
    expect(flowText(0.0028)).toBe("0.0028");
    expect(flowText(0.014)).toBe("0.014");
  });

  it("says in words what the second fall is (point 6)", () => {
    const html = render(failing);
    expect(html.replace(/<!-- -->/g, "")).toContain("25\u00a0m on the mapped stream line");
    expect(html).not.toMatch(/>line \d/);
  });
});

