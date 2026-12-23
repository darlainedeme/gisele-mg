// The preview-first design on the supply and business-model pages: the chip that says where
// MicroGridsPy's sizing of the verdict's point is, the verdict's figures tagged with the engine
// they came from, and the banner that shows both values when MicroGridsPy moves a headline by more
// than 3% or turns the outcome. Nothing swaps silently, and nothing re-runs by itself: the banner
// offers the loop re-run.

import { useMemo, type ReactNode } from "react";
import { api } from "../api";
import { fmt, type EngineName } from "../components/Num";
import { SizingBanner, SizingChip } from "../components/Sizing";
import { Tile } from "../components/ui";
import { sizingOf, type Sizing } from "../sizing";
import type { Study } from "../study";
import type { Rec } from "./common";
import { KIND } from "../tariffNames";


/** MicroGridsPy's state and the verdict's figures under the lens on screen, for the run on
 * screen: an output still shown from the run before counts as not yet landed. */
export function useSizing(study: Study): Sizing {
  const params = study.status?.run.params;
  const rows = study.status?.blocks;
  const row = rows?.find((b) => b.block === "block6_mgpy");
  const b6 = rows?.find((b) => b.block === "block6");
  const now = (step: "block6_mgpy" | "affordability") => study.blockRun[step] === study.runId;
  const mg = now("block6_mgpy") ? ((study.blocks.block6_mgpy ?? null) as Rec | null) : null;
  const aff = now("affordability") ? ((study.blocks.affordability ?? null) as Rec | null) : null;
  return useMemo(() => sizingOf(params, row, mg, aff, b6), [params, row, mg, aff, b6]);
}

/** The engine the page's own supply-derived figures carry: MicroGridsPy on a run whose
 * loop ran on it, the preview otherwise; none on a run saved before the design. */
export function pageEngine(s: Sizing): EngineName | null {
  if (s.state === "absent") return null;
  return s.runEngine === "mgpy" ? "MicroGridsPy" : "preview";
}


/** MicroGridsPy's plant failing block 6's power floor, said plainly where its figures are read (on
 * the Supply page and in the verdict, not only in the data); nothing when it passes or was not
 * checked. */
export function PowerCheckNotice({ s }: { s: Sizing }): ReactNode {
  const c = s.check;
  if (!c || c.status !== "fail") return null;
  return (
    <div className="callout" role="alert" data-testid="power-check-fail">
      <b>{c.head}.</b> {c.body}
    </div>
  );
}

const SHOWN: Record<"supply" | "business", string[]> = {
  supply: ["pv_kwp", "battery_kwh", "genset_kw", "npc_usd", "lcoe_usd_kwh"],
  business: ["npc_usd", "lifetime_cost_usd", "gap_per_connection_usd", "cost_reflective_usd_kwh"],
};

/** The verdict's figures, tagged with their engine, the chip, the banner or the words
 * that say the swap happened; on the supply and business-model pages. */
export function VerdictSizing({
  study,
  s,
  page,
  figures = true,
}: {
  study: Study;
  s: Sizing;
  page: "supply" | "business";
  // false where the page's own headline tiles already show the verdict's sizes
  figures?: boolean;
}): ReactNode {
  if (s.state === "absent") return null;
  const figs = figures ? s.figures.filter((f) => SHOWN[page].includes(f.key)) : [];
  const any = figs.some((f) => f.value !== null);
  // only where the verdict offers it: none with wind, biomass or a held hydro scheme in the run the
  // engine choice, held for the top bar's one run
  const engine = (e: "mgpy" | "preview", label: string) => () =>
    study.stage({ id: "supply.engine", label, page: "supply", keys: ["run.supply_engine"], value: e, apply: () => ({ supply_engine: e }) });
  const rerun = study.site && s.rerun ? engine("mgpy", "The loop on the detailed sizing, every pass") : undefined;
  const back = study.site ? engine("preview", "The loop back on the quick sizing first") : undefined;
  return (
    <div className="verdict-sizing" data-testid="verdict-sizing" data-engine={s.engine}>
      <div className="sizing-row">
        <SizingChip s={s} />
        {study.runId && (
          <a className="link" href={api.verdictCsvUrl(study.runId)} download>
            Export the verdict (CSV)
          </a>
        )}
      </div>
      {any && (
        <>
          <div className="vs-head">
            The verdict's point{s.tariff !== null ? `, USD ${fmt(s.tariff, 3)}/kWh` : ""}
            {s.kind ? ` (${KIND[s.kind] ?? s.kind})` : ""}:{" "}
            {s.state === "engine"
              ? "every sizing of this run, the loop's passes included, is MicroGridsPy's."
              : s.engine === "MicroGridsPy"
                ? "MicroGridsPy's sizing, costed again through blocks 8 and 9."
                : s.state === "failed"
                  ? "the preview's sizing stays; MicroGridsPy failed (the chip says why)."
                  : "the preview's sizing; MicroGridsPy's replaces it when done."}
          </div>
          <div className="tiles">
            {figs.map((f) => (
              <Tile key={f.key} label={f.quantity} value={f.value} unit={f.unit} digits={f.digits} tag="default" engine={f.engine} />
            ))}
          </div>
        </>
      )}
      <SizingBanner s={s} onRerun={rerun} />
      {s.state === "done" && !s.banner && (
        <div className="note" data-testid="mgpy-swapped">
          MicroGridsPy's sizing replaced the preview's here: no headline moved by more than 3% and the outcome holds (
          {s.outcome?.preview ?? "–"} on both).
        </div>
      )}
      {s.state === "engine" && back && (
        <div className="note">
          This run's loop ran on MicroGridsPy.{" "}
          <button className="link" onClick={back}>
            Back to the preview first, in the next run
          </button>
        </div>
      )}
    </div>
  );
}
