// Portfolio's Programme: a view over the two figures every batch row stores on the planner's lens,
// the subsidy per connection at the site's own affordable tariff and the connections at it. The
// finished sites, cheapest per connection first, make a supply curve; a budget or a target reads
// off it, paying each site its own need or one flat grant. Arithmetic in the page (programme.ts),
// no model step and no new figure from the run.
//
// The ask opens on the whole batch, a figure the batch gives, so the page types no budget.

import { useEffect, useMemo, useState } from "react";
import { ScatterplotLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { fmt, fmtCount, fmtGrouped } from "../components/Num";
import { useNarrativeExtra } from "../narrativeExtra";
import { Headline, ScrollBox, Tile } from "../components/ui";
import { SupplyCurve } from "../components/SupplyCurve";
import { programmeAnswer } from "../answers";
import { num } from "../batch";
import { atOrBelow, curve, readOff, standing, usdLike, usdShort, wholeCost, type AllocationPolicy, type Ask, type Grant, type Step } from "../programme";
import { CORRECTIONS, beforeCorrections, runIdDate, runInfo, runText, type RunInfo } from "../studyCard";
import type { PageProps } from "../App";
import type { BatchRow } from "../types";
import { Legend, usePageMap } from "./maps";
import { BatchPicker, NoBatch, type BatchState } from "./PortfolioBatch";
import { RwiLicence } from "../components/RwiLicence";

const IN: [number, number, number, number] = [0, 114, 178, 230];
const OUT: [number, number, number, number] = [150, 140, 130, 200];
const FAILED: [number, number, number, number] = [213, 94, 0, 220];

/** A number typed in the ask's field: "2,000,000", "2000000" or "2m". */
export function parseAmount(field: string): number | null {
  const t = field.trim().toLowerCase().replace(/[, ]/g, "").replace(/^usd/, "");
  if (!t) return null;
  const m = /^(\d+(?:\.\d+)?)(k|m)?$/.exec(t);
  if (!m) return null;
  const v = Number(m[1]) * (m[2] === "m" ? 1e6 : m[2] === "k" ? 1e3 : 1);
  return Number.isFinite(v) && v > 0 ? v : null;
}

export function ProgrammeSection({ setMap, b }: { setMap: PageProps["setMap"]; b: BatchState }) {
  const { table, error } = b;
  const rows = useMemo(() => table?.rows ?? [], [table]);
  const steps = useMemo(() => curve(rows), [rows]);
  const refs = useMemo(() => (table?.references ?? []).map((r) => r.value), [table]);
  const [kind, setKind] = useState<Ask["kind"]>("budget");
  const [field, setField] = useState("");
  const [allocation, setAllocation] = useState<Grant | "exact">("need");
  const grant: Grant = allocation === "flat" ? "flat" : "need";
  const allocationPolicy: AllocationPolicy = allocation === "exact" && kind === "budget" ? "exact" : "prefix";
  // a batch picked anew opens on its whole curve
  useEffect(() => setField(""), [b.id]);

  const last = steps[steps.length - 1];
  // the finding sentence's figures, from what the tab already reads
  useNarrativeExtra(
    "portfolio/programme",
    last ? { n_connections: fmtGrouped(last.to), n_sites: fmtGrouped(steps.length), subsidy_total_usd: fmtGrouped(steps.reduce((t, s) => t + s.paid, 0)) } : null,
  );
  const typed = parseAmount(field);
  const ask: Ask = useMemo(
    () => kind === "budget"
      ? { kind, usd: typed ?? Math.ceil(wholeCost(steps, grant)) }
      : { kind, connections: typed ?? (last?.to ?? 0) },
    [kind, typed, last, grant, steps],
  );
  const read = useMemo(() => readOff(steps, ask, grant, allocationPolicy), [steps, ask, grant, allocationPolicy]);
  const inside = useMemo(() => new Set(read.funded.map((s) => s.n)), [read.funded]);
  const k = read.funded.length;
  const paid = grant === "need" ? read.paid : (read.flatTotal ?? 0);
  const otherPaid = grant === "need" ? read.flatTotal : read.paid;
  const dares = refs.length ? Math.max(...refs) : null;
  const askLabel = ask.kind === "budget" ? `At ${usdShort(ask.usd)}` : `For ${fmtCount(ask.connections)} connections`;
  const left = read.left !== null && ask.kind === "budget" ? `, ${usdLike(read.left, ask.usd)} left` : "";

  // each site's run: its date and engine, and whether it ran before the corrections
  const [infos, setInfos] = useState<Record<string, RunInfo>>({});
  useEffect(() => {
    let live = true;
    for (const s of steps) {
      const id = s.runId;
      if (id) void runInfo(id).then((i) => live && setInfos((x) => ({ ...x, [id]: i })));
    }
    return () => {
      live = false;
    };
  }, [steps]);
  const created = (s: Step) => (s.runId ? (infos[s.runId]?.createdAt ?? runIdDate(s.runId)) : null);
  const before = steps.filter((s) => beforeCorrections(created(s))).length;

  const layers = useMemo(() => {
    const pts = rows.filter((r) => num(r, "lon") !== null && num(r, "lat") !== null);
    if (!pts.length) return [];
    return [
      new ScatterplotLayer<BatchRow>({
        id: "programme-sites",
        data: pts,
        getPosition: (r) => [num(r, "lon") as number, num(r, "lat") as number],
        getFillColor: (r) => (r.status === "failed" ? FAILED : inside.has(r.n) ? IN : OUT),
        getRadius: 7,
        radiusUnits: "pixels",
        stroked: true,
        getLineColor: [255, 255, 255, 230],
        lineWidthMinPixels: 1,
        pickable: true,
        updateTriggers: { getFillColor: [inside] },
      }),
    ];
  }, [rows, inside]);
  const legend = useMemo(
    () =>
      rows.length ? (
        <Legend
          title={askLabel}
          items={[
            ["inside the ask", "rgb(0,114,178)", "dot"],
            ["outside it, or no figure", "rgb(150,140,130)", "dot"],
            ["failed", "rgb(213,94,0)", "dot"],
          ]}
        />
      ) : undefined,
    [rows.length, askLabel],
  );
  const bySite = useMemo(() => new Map(steps.map((s) => [s.n, s])), [steps]);
  usePageMap(setMap, layers, null, legend, {
    tooltip: (info: PickingInfo) => {
      const r = info.object as BatchRow | undefined;
      if (!r || info.layer?.id !== "programme-sites") return null;
      const s = bySite.get(r.n);
      return [r.name ?? `site ${r.n}`, s ? `${fmtCount(s.connections)} connections, USD ${fmt(s.subsidy)} per connection` : "no figure on the planner's lens", s ? standing(s, read, allocationPolicy) : ""]
        .filter(Boolean)
        .join("\n");
    },
  });

  if (b.batches === null || b.batches.length === 0) return <NoBatch b={b} />;
  return (
    <>
      {table && (
        <Headline
          tiles={
            <>
              <Tile
                label={`connections at ${k} ${k === 1 ? "site" : "sites"} for ${usdShort(paid)}, ${grant === "need" ? "paying each its need" : `at a flat USD ${fmt(read.flat ?? 0)} per connection`}${left}`}
                value={k ? read.connections : null}
                tag={allocationPolicy === "exact" ? "user" : "default"}
              />
              <Tile
                label={grant === "need" ? `for the same ${k} at a flat USD ${fmt(read.flat ?? 0)} per connection, the last one's need` : `for the same ${k}, paying each its need`}
                value={k && otherPaid !== null ? usdShort(otherPaid) : null}
                tag="default"
              />
              <Tile
                label={dares === null ? "no reference line" : `sites that need no more than DARES's USD ${fmt(dares)} per connection, Nigeria's grant`}
                value={dares === null ? null : atOrBelow(steps, dares)}
                tag="reference"
              />
            </>
          }
        >
          {programmeAnswer(steps.length, k, read.connections, ask, grant, read.left, allocationPolicy, read.funded.filter((s) => s.surplus > 0).length, read.surplus)}
        </Headline>
      )}
      {table && steps.length > 0 && <RunsLine steps={steps} infos={infos} before={before} created={created} />}
      {table && <RwiLicence where />}
      <div className="row programme-ask" style={{ gap: 10, flexWrap: "wrap" }} data-testid="programme-ask">
        <select
          value={kind}
          onChange={(e) => {
            setKind(e.target.value as Ask["kind"]);
            if (e.target.value === "target" && allocation === "exact") setAllocation("need");
          }}
          aria-label="what the programme asks"
        >
          <option value="budget">I have a budget of</option>
          <option value="target">I want to connect</option>
        </select>
        <label className="row" style={{ gap: 6 }}>
          {kind === "budget" && <span>USD</span>}
          <input
            value={field}
            onChange={(e) => setField(e.target.value)}
            inputMode="decimal"
            style={{ width: 120 }}
            aria-label={kind === "budget" ? "the budget, USD" : "the connections wanted"}
            placeholder={kind === "budget" ? fmt(ask.kind === "budget" ? ask.usd : 0, 0) : fmt(last?.to ?? 0)}
          />
          {kind === "target" && <span>connections</span>}
        </label>
        <span className="seg" data-setting="ws10.allocation_policy">
          {(
            [
              ["need", "Each site its need"],
              ["flat", "One flat grant"],
              ["exact", "Exact"],
            ] as [Grant | "exact", string][]
          ).map(([g, l]) => (
            <button
              key={g}
              className={allocation === g ? "on" : ""}
              aria-pressed={allocation === g}
              disabled={g === "exact" && kind !== "budget"}
              onClick={() => setAllocation(g)}
              title={g === "exact" ? "Most whole connections within the budget, each site paid its stored need. The default funds sites in rank order until the budget runs out." : undefined}
            >
              {l}
            </button>
          ))}
        </span>
        <BatchPicker b={b} />
      </div>
      {error && <div className="error">{error}</div>}
      {!table && !error && <p className="note">Reading the batch&rsquo;s runs…</p>}
      {table && <SupplyCurve steps={steps} refs={refs} read={read} ask={ask} allocationPolicy={allocationPolicy} />}
      {table && (
        <ScrollBox label="The batch's sites along the curve">
          <table className="t" data-testid="programme-table">
            <thead>
              <tr>
                <th>Site</th>
                <th className="n">Connections</th>
                <th className="n">USD per connection</th>
                <th>{askLabel}</th>
                <th>Run, engine</th>
              </tr>
            </thead>
            <tbody>
              {steps.map((s) => (
                <tr key={s.n} className={inside.has(s.n) ? undefined : "sub"}>
                  <td>{s.name}</td>
                  <td className="n">{fmtCount(s.connections)}</td>
                  <td className="n">{fmt(s.subsidy)}</td>
                  <td>{standing(s, read, allocationPolicy)}</td>
                  <td className="runcell">
                    {runText(s.runId ? infos[s.runId] : undefined, created(s), true)}
                    {beforeCorrections(created(s)) && (
                      <>
                        {" "}
                        <span className="stale" title={CORRECTIONS.title}>
                          earlier version
                        </span>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollBox>
      )}
    </>
  );
}

/** The runs behind the curve: their dates and engines, and how many ran before the corrections,
 * beside the headline. */
function RunsLine({
  steps,
  infos,
  before,
  created,
}: {
  steps: Step[];
  infos: Record<string, RunInfo>;
  before: number;
  created: (s: Step) => string | null;
}) {
  const dates = [...new Set(steps.map((s) => created(s)).filter((x): x is string => Boolean(x)).map((x) => x.slice(0, 10)))].sort();
  const shas = [...new Set(steps.map((s) => (s.runId ? infos[s.runId]?.sha?.slice(0, 7) : undefined)).filter((x): x is string => Boolean(x)))];
  const day = (d: string) => new Date(`${d}T12:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  return (
    <p className="note" data-testid="programme-runs">
      The {steps.length} runs: {dates.length ? dates.map(day).join(" to ") : "dates being read"}
      {shas.length ? `, ${shas.length === 1 ? "engine" : "engines"} ${shas.slice(0, 3).join(", ")}${shas.length > 3 ? ` and ${shas.length - 3} more` : ""}` : ""}
      {before > 0 && (
        <>
          {" "}
          ·{" "}
          <span className="stale" title={CORRECTIONS.title}>
            {CORRECTIONS.label}
          </span>
          {before < steps.length ? ` (${before} of ${steps.length})` : ""}
        </>
      )}
    </p>
  );
}
