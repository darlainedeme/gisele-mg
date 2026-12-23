// Site and resource, PV layout (activation part 2b): the PV job's three plots after the run, a
// placeholder until they land, or why the preview's plot stands.

import { fmt } from "../components/Num";
import { Block, Callout } from "../components/ui";
import { RANKS, lineText, reasonText, stateText, usePvSiting, worksLabel, type PvCandidate, type PvSiting } from "../pvLayout";
import { wholeTables } from "../pvLayoutMap";
import { useNarrativeExtra } from "../narrativeExtra";

function works(c: PvCandidate): string {
  const parts = Object.entries(c.cost.site_works_usd)
    .filter(([, v]) => v > 0.5)
    .map(([k, v]) => `${worksLabel(k)} USD ${fmt(v, 0)}`);
  return parts.length ? parts.join(", ") : "none";
}

export function PvLayout({ runId }: { runId: string | null }) {
  const { pv, error } = usePvSiting(runId);
  // the second wording on PV layout, only while PV siting is off
  useNarrativeExtra("resource/pv-layout", pv?.status === "off" ? { siting_off: "" } : null);
  return <PvLayoutView pv={pv} error={error} />;
}

export function PvLayoutView({ pv, error }: { pv: PvSiting | null; error: string | null }) {
  const waiting = stateText(pv, error);
  if (waiting !== null || !pv) {
    return (
      <div data-testid="pv-layout">
        <Callout kind="info">{waiting}</Callout>
      </div>
    );
  }
  const plots = pv.candidates ?? [];
  // the waterlogging check and, from pv-siting/6, the crossing check: both name the same
  // next separated plot, so one sentence carries their reasons and the cost of moving
  const checks = pv.field_checks ?? [];
  const check = checks[0];
  // one sentence: each reason once, however many crossings carry it
  const reasons = [...new Set(checks.flatMap((c) => c.reasons))];
  const first = plots[0];
  // pv-siting/6 says where each line goes; a result from before keeps its words
  const routed = plots.some((c) => c.cost.connection.route !== undefined);
  return (
    <div data-testid="pv-layout">
      <Block title="Where the panels go">
        <p>
          The panels, fence, power house and access track fitted on mapped open land, three plots at least 300 m apart,
          ranked by their cost. One is built; the others are fallbacks.
        </p>
        <table className="tbl" data-testid="pv-plots">
          <thead>
            <tr>
              <th>Choice</th>
              <th>Cost (USD)</th>
              <th>Panels (kWp)</th>
              <th>Fenced area (m²)</th>
              <th>Line to the village</th>
              <th>Site works</th>
            </tr>
          </thead>
          <tbody>
            {plots.map((c, i) => {
              // well over the system: whole tables, with why on hover
              const whole = wholeTables(c);
              return (
                <tr key={c.candidate_id}>
                  <td>
                    <b>{RANKS[i]?.label}</b> {RANKS[i]?.caption}
                  </td>
                  <td>{fmt(c.cost.total_usd, 0)}</td>
                  <td>
                    {fmt(c.fitted_kwp, 1)} for {fmt(c.target_kwp, 1)}
                    {whole && (
                      <span className="note" data-testid="pv-whole-tables" title={whole.why}>
                        , {whole.cell}
                      </span>
                    )}
                  </td>
                  <td>{fmt(c.fence_area_m2, 0)}</td>
                  <td>{lineText(c)}</td>
                  <td>{works(c)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {plots.length < 3 && <p>Only {plots.length} separated plot{plots.length === 1 ? "" : "s"} fit on mapped open land.</p>}
        {routed ? (
          <p className="muted">
            Lines are estimates used only to rank the plots: to the centre of the load, round mapped water, on
            Network's cable rule for the village's peak. Network routes the chosen one.
          </p>
        ) : (
          <p className="muted">
            The LV and MV lines are straight-line estimates, used only to rank the plots: Network routes the line from
            the chosen power house.
          </p>
        )}
      </Block>
      {check && first && (
        <Block title="What to check on the ground">
          <p data-testid="pv-check">
            The 1st plot: {reasons.map(reasonText).join("; ")}. Its lowest ground stands{" "}
            <b>{fmt(first.evidence.minimum_hand_m, 1)} m</b> above the nearest drainage, from 30 m ground heights, a
            coarse screen.
            {check.effect_usd !== null && (
              <> Moving to the 2nd plot adds USD {fmt(check.effect_usd, 0)}.</>
            )}{" "}
            Field plan lists it under What to check.
          </p>
        </Block>
      )}
    </div>
  );
}
