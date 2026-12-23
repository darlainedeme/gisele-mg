// The preview-first design on the pages: the chip says where MicroGridsPy is, the verdict's figures
// carry the engine they came from, the banner shows both values when a headline moves by more than
// 3% or the outcome turns, and a run saved before the design shows none of it.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { SizingBanner, SizingChip } from "./components/Sizing";
import { OFF, PENDING, chipText, sizingOf } from "./sizing";
import type { BlockStatus, RunParams } from "./types";

const NEW: Partial<RunParams> = { supply_engine: "preview" };
const POINT = {
  tariff_usd_kwh: 0.5,
  cost_reflective_usd_kwh: 0.62,
  lifetime_cost_usd: 150000,
  supply: { pv_kwp: 40, battery_kwh: 120, genset_kw: 10, npc_usd: 140000 },
  gap: { capital: { per_connection_usd: 400 } },
};
const AFF = {
  status: "never_meet",
  at_offer: POINT,
  verdict_supply: { kind: "offer", tariff_usd_kwh: 0.5, rule: "the offer", on: "run" },
};
const T0 = Date.parse("2026-09-28T10:00:00+00:00");

function row(status: string, extra: Partial<BlockStatus> = {}): BlockStatus {
  return {
    block: "block6_mgpy",
    status,
    cache_key: null,
    output_sha256: null,
    started_at: "2026-09-28T10:00:00+00:00",
    finished_at: null,
    duration_ms: null,
    error: null,
    ...extra,
  };
}

function mgpy(flips: boolean, npcChange = 0.0714) {
  const mg = { ...POINT, cost_reflective_usd_kwh: flips ? 0.48 : 0.63, supply: { ...POINT.supply, pv_kwp: 44, npc_usd: 150000 } };
  return {
    status: "computed",
    verdict: {
      status: "computed",
      kind: "offer",
      tariff_usd_kwh: 0.5,
      mgpy: mg,
      banner: true,
      rows: [
        { key: "npc_usd", preview: 140000, mgpy: 150000, change: npcChange, over_banner_share: npcChange > 0.03 },
        { key: "pv_kwp", preview: 40, mgpy: 44, change: 0.1, over_banner_share: false },
      ],
      outcome: {
        preview: "does not meet",
        mgpy: flips ? "meets" : "does not meet",
        flips,
        statement: flips ? "At USD 0.500/kWh MicroGridsPy's system needs USD 0.480/kWh." : "The outcome holds.",
      },
      rerun: flips ? { supply_engine: "mgpy" } : null,
    },
  };
}

describe("MicroGridsPy's sizing of the verdict's point", () => {
  it("shows nothing on a run saved before the design", () => {
    const s = sizingOf({ mode: "cost_reflective" }, undefined, null, AFF);
    expect(s.state).toBe("absent");
    expect(renderToStaticMarkup(<SizingChip s={s} />)).toBe("");
    expect(chipText(s, T0)).toBe("");
  });

  it("says MicroGridsPy is off on a batch run left on the quick sizing, never pending", () => {
    for (const r of [undefined, row("pending", { started_at: null }), row("done")]) {
      const s = sizingOf({ ...NEW, supply_engine: "preview_only" }, r, null, AFF);
      expect(s.state).toBe("off");
      expect(s.engine).toBe("preview");
      expect(s.note).toBe(OFF);
      expect(chipText(s, T0)).toBe("MicroGridsPy sizing: off for this batch run");
    }
  });

  it("tags the preview's figures until MicroGridsPy is done, and says it is pending", () => {
    const waiting = sizingOf(NEW, row("pending", { started_at: null }), null, AFF);
    expect(waiting.state).toBe("waiting");
    expect(waiting.note).toBe(PENDING);
    const s = sizingOf(NEW, row("running"), null, AFF);
    expect(s.state).toBe("running");
    expect(s.note).toBe("preview sizing, MicroGridsPy pending");
    const npc = s.figures.find((f) => f.key === "npc_usd");
    expect(npc?.value).toBe(140000);
    expect(npc?.engine).toBe("preview");
    expect(chipText(s, T0 + 42_000)).toBe("MicroGridsPy sizing: running, 42 s");
    expect(chipText(s, T0 + 185_000)).toBe("MicroGridsPy sizing: running, 3 min 05 s");
  });

  it("swaps to MicroGridsPy's numbers when done, with the time it took", () => {
    const s = sizingOf(NEW, row("done", { duration_ms: 150_000 }), mgpy(false), AFF);
    expect(s.state).toBe("done");
    expect(s.engine).toBe("MicroGridsPy");
    const npc = s.figures.find((f) => f.key === "npc_usd");
    expect(npc?.value).toBe(150000);
    expect(npc?.preview).toBe(140000);
    expect(npc?.engine).toBe("MicroGridsPy");
    expect(chipText(s, T0)).toBe("MicroGridsPy sizing: done in 2 min 30 s");
  });

  it("shows both values and what changed, and offers the loop re-run when the outcome turns", () => {
    const moved = sizingOf(NEW, row("done"), mgpy(false), AFF);
    const html = renderToStaticMarkup(<SizingBanner s={moved} onRerun={() => undefined} />);
    expect(html).toContain('data-testid="mgpy-banner"');
    expect(html).toContain("Net present cost");
    expect(html).toContain("140,000 USD");
    expect(html).toContain("150,000 USD");
    expect(html).toContain("+7.1%");
    expect(html).not.toContain("Add the loop on the detailed sizing to the run");
    const turned = sizingOf(NEW, row("done"), mgpy(true), AFF);
    const out = renderToStaticMarkup(<SizingBanner s={turned} onRerun={() => undefined} />);
    expect(out).toContain('data-flips="yes"');
    expect(out).toContain("The loop&#x27;s outcome");
    expect(out).toContain("does not meet");
    expect(out).toContain("Add the loop on the detailed sizing to the run");
    expect(turned.rerun).toEqual({ supply_engine: "mgpy" });
  });

  it("withholds the loop re-run where the verdict does and says why in plain words", () => {
    const turned = sizingOf(NEW, row("done"), mgpy(true), AFF);
    const note = "The detailed sizing isn't offered as a re-run here: this run includes wind or biomass.";
    const withheld = { ...turned, rerun: null, rerunNote: note };
    // the page passes no handler when the verdict offers none
    const out = renderToStaticMarkup(<SizingBanner s={withheld} />);
    expect(out).not.toContain("Add the loop on the detailed sizing to the run");
    expect(out).toContain('data-testid="rerun-withheld"');
    expect(out).toContain("isn&#x27;t offered as a re-run here");
  });

  it("keeps the preview on a failure, with the reason in the chip", () => {
    const s = sizingOf(NEW, row("failed", { error: "lost the container", duration_ms: 9000 }), null, AFF);
    expect(s.state).toBe("failed");
    expect(s.engine).toBe("preview");
    expect(s.figures.every((f) => f.engine === "preview")).toBe(true);
    expect(chipText(s, T0)).toBe("MicroGridsPy sizing: failed after 9 s: lost the container");
    const solve = sizingOf(NEW, row("done"), { status: "failed", message: "MicroGridsPy could not solve: TimeoutError" }, AFF);
    expect(solve.state).toBe("failed");
    expect(solve.note).toBe("preview sizing, MicroGridsPy failed: MicroGridsPy could not solve: TimeoutError");
    expect(renderToStaticMarkup(<SizingChip s={solve} />)).toContain('data-state="failed"');
  });

  it("keeps the preview's sizing when the re-cost with a held hydro scheme is a diagnostic", () => {
    // MicroGridsPy's plant fails the floor block 6 imposes, so its figures never stand as the
    // verdict's, with no banner and no re-run
    const m = mgpy(true);
    const why = "MicroGridsPy's re-cost with the held hydro scheme is a diagnostic only: its plant falls 2.0 kW short of the power floor at step 1";
    const diag = { ...m, verdict: { ...m.verdict, status: "diagnostic", message: why, banner: false, rerun: null } };
    const s = sizingOf(NEW, row("done"), diag, AFF);
    expect(s.state).toBe("not_run");
    expect(s.engine).toBe("preview");
    expect(s.figures.every((f) => f.engine === "preview")).toBe(true);
    expect(s.banner).toBe(false);
    expect(s.rerun).toBeNull();
    expect(s.note).toBe(`preview sizing: ${why}`);
    expect(renderToStaticMarkup(<SizingBanner s={s} />)).toBe("");
  });

  it("reads the loop re-run on MicroGridsPy as MicroGridsPy throughout", () => {
    const b6: BlockStatus = { ...row("done"), block: "block6", started_at: "2026-09-28T10:00:00+00:00" };
    const s = sizingOf(
      { supply_engine: "mgpy" },
      row("done", { finished_at: "2026-09-28T10:04:00+00:00" }),
      { status: "computed", verdict: { status: "engine" } },
      AFF,
      b6,
    );
    expect(s.state).toBe("engine");
    expect(s.runEngine).toBe("mgpy");
    expect(s.figures.find((f) => f.key === "npc_usd")?.engine).toBe("MicroGridsPy");
    expect(chipText(s, T0)).toBe("MicroGridsPy sizing: done in 4 min 00 s, the loop included");
  });
});
