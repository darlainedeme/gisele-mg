import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";

vi.mock("./api", () => ({ api: {}, apiHost: "test", apiUrl: (p: string) => p }));

import { PvLayoutView } from "./pages/PvLayout";
import { RANKS, lineText, reasonText, stateText, type PvCandidate, type PvSiting } from "./pvLayout";

const plot = (id: string, usd: number, voltage: string, length: number): PvCandidate => ({
  candidate_id: id,
  fitted_kwp: 132,
  target_kwp: 130.0,
  fence_area_m2: 1474.7,
  fence_length_m: 160,
  flags: [],
  evidence: { minimum_hand_m: 3.904, wet_season_evidence_missing: false },
  cost: {
    total_usd: usd,
    site_works_usd: { access_track: 1439.1, fence: 4956.9, earthworks: 3839.6, flood_margin_penalty: 3651.5, tree_crowns: 0 },
    breakdown_usd: {},
    connection: { voltage, length_m: length },
  },
});

const DONE: PvSiting = {
  status: "complete",
  candidates: [
    plot("P16dbff79961e", 28463.66, "LV 0.4 kV", 457.0),
    plot("P50f1acc51ad7", 44294.93, "MV 11 kV with two transformer endpoints", 910.5),
    plot("P3218a85265bc", 50698.73, "MV 11 kV with two transformer endpoints", 1267.1),
  ],
  field_checks: [{ reasons: ["minimum HAND under 5 m"], alternative: "P50f1acc51ad7", effect_usd: 15831.27 }],
};

describe("PV layout", () => {
  it("says the plots are being computed until they land, and never shows an error's text", () => {
    for (const status of ["not_started", "running"]) {
      expect(stateText({ status }, null)).toContain("being computed");
    }
    const html = renderToStaticMarkup(<PvLayoutView pv={null} error="HTTP 404 /api/runs/x/pv-siting" />);
    expect(html).toContain("preview&#x27;s plot stands");
    expect(html).not.toContain("HTTP");
  });

  it("over the bound says it is too large and the preview's plot stands; off says so too", () => {
    expect(stateText({ status: "too_large", reason: "x" }, null)).toBe("Too large for PV siting: the preview's plot stands.");
    expect(stateText({ status: "off" }, null)).toContain("the preview's plot stands");
  });

  it("labels the three plots 1st, 2nd and 3rd: one built, the others fallbacks", () => {
    const html = renderToStaticMarkup(<PvLayoutView pv={DONE} error={null} />);
    for (const r of RANKS) expect(html).toContain(`<b>${r.label}</b> ${r.caption}`);
    expect(RANKS[0].caption).toBe("Built here");
    expect(html).toContain("One is built; the others are fallbacks");
    expect(html).toContain("LV, 457 m straight-line estimate");
    expect(html).toContain("MV, 911 m straight-line estimate");
    expect(html).toContain("from 30 m ground heights, a coarse screen");
    expect(html).toContain("Moving to the 2nd plot adds USD 15,831");
    // no plot ids or code names reach the reader
    expect(html).toContain("its lowest ground is less than 5 m above the nearest drainage");
    expect(html).not.toMatch(/P16dbff79961e|_usd|flood_margin|site_works|HAND|DEM/);
  });
  it("says where a pv-siting/6 line goes and how it crosses water, with no acronym but LV and MV", () => {
    const base = plot("Pa", 4004.59, "LV 0.4 kV", 24.7);
    const at = (route: "straight" | "lv_routed" | "mv_long_span", voltage: string) =>
      lineText({
        ...base,
        cost: { ...base.cost, connection: { ...base.cost.connection, voltage, route, target: { kind: "load_centre" } } },
      });
    // Every line goes to the centre of the load, as before pv-siting/6
    expect(at("straight", "LV 0.4 kV")).toBe("LV, 25 m to the centre of the load");
    expect(at("straight", "MV 11 kV with two transformer endpoints")).toBe("MV, 25 m to the centre of the load");
    expect(at("lv_routed", "LV 0.4 kV")).toBe("LV, 25 m via a mapped crossing");
    expect(at("mv_long_span", "MV 11 kV with two transformer endpoints")).toBe(
      "MV, 25 m, a long span",
    );
    // a result from before pv-siting/6 keeps its words
    expect(lineText(base)).toBe("LV, 25 m straight-line estimate");
    expect(reasonText("connection crosses mapped water")).toBe("its line to the village crosses a river or lake");
    expect(reasonText("connection crosses mapped water on a mapped road or path")).toBe(
      "its line crosses water on a mapped road or path (is it a bridge, a ford or a culvert a line can follow?)",
    );
    expect(reasonText("connection crosses mapped water on a long span")).toContain("not yet sourced");
    const span = { ...base, cost: { ...base.cost, connection: { ...base.cost.connection, voltage: "MV 11 kV", route: "mv_long_span" as const, target: { kind: "load_centre" as const }, crossing_usd: 1492.48 } } };
    expect(lineText(span)).toBe("MV, 25 m, a long span (USD 1,492 not yet sourced)");
  });
  it("words the caption by the result: the centre of the load round water from pv-siting/6, straight lines before", () => {
    const before = renderToStaticMarkup(<PvLayoutView pv={DONE} error={null} />);
    expect(before).toContain("The LV and MV lines are straight-line estimates");
    expect(before).not.toContain("round mapped water");
    const routed = (c: PvCandidate): PvCandidate => ({
      ...c,
      cost: { ...c.cost, connection: { ...c.cost.connection, route: "straight", target: { kind: "load_centre" } } },
    });
    const after = renderToStaticMarkup(
      <PvLayoutView pv={{ ...DONE, candidates: (DONE.candidates ?? []).map(routed) }} error={null} />,
    );
    expect(after).toContain(
      "to the centre of the load, round mapped water, on Network&#x27;s cable rule for the village&#x27;s peak",
    );
    expect(after).not.toContain("straight-line estimate");
    // the crossing check's reason joins the waterlogging check's in one sentence
    const both = renderToStaticMarkup(
      <PvLayoutView
        pv={{
          ...DONE,
          field_checks: [
            ...(DONE.field_checks ?? []),
            { reasons: ["connection crosses mapped water"], alternative: "P50f1acc51ad7", effect_usd: 15831.27 },
          ],
        }}
        error={null}
      />,
    );
    expect(both).toContain("less than 5 m above the nearest drainage; its line to the village crosses a river or lake");
    // two crossings on mapped ways read once
    const twice = renderToStaticMarkup(
      <PvLayoutView
        pv={{
          ...DONE,
          field_checks: [1, 2].map(() => ({
            reasons: ["connection crosses mapped water on a mapped road or path"],
            alternative: "P50f1acc51ad7",
            effect_usd: 237.71,
          })),
        }}
        error={null}
      />,
    );
    expect(twice.split("a bridge, a ford or a culvert").length).toBe(2);
    expect(both).toContain("Moving to the 2nd plot adds USD 15,831");
  });
});
