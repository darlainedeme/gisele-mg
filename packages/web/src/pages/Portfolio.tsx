// The Portfolio page: a batch's sites in one table (`PortfolioBatch.tsx`), the batch as a
// programme's supply curve (`PortfolioProgramme.tsx`), then two stored runs of the same site or of
// different sites side by side. What differs in the assumptions comes first, then whether the two
// read the same data snapshot, then every headline in two columns with the difference and the block
// it comes from. It reads what the runs stored and recomputes nothing.

import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import { Block, PageHead } from "../components/ui";
import { LENSES, cell, diffText, flagList, rowsFor, runLabel, type Lens } from "../compare";
import type { Comparison, CompareRow, RunSummary } from "../types";
import type { PageProps } from "../App";
import { BatchSection, useBatch } from "./PortfolioBatch";
import { ProgrammeSection } from "./PortfolioProgramme";
import { AcrossSection } from "./PortfolioAcross";
import { FindSitesSection } from "./PortfolioFindSites";
import { InternalSwitch } from "../components/InternalSwitch";
import { useNarrativeExtra } from "../narrativeExtra";
import { SolarLine } from "../components/SolarLine";
import { datasetReaderName } from "./biomassReading";

export function PortfolioPage({ study, setMap, tab, go }: PageProps) {
  const on = (t: string) => tab === t;
  const [runs, setRuns] = useState<RunSummary[]>([]);
  // the runs of studies, until the switch adds the internal runs: the sweeps and the timing runs
  // are worth comparing too
  const [internal, setInternal] = useState(false);
  const [a, setA] = useState<string>("");
  const [b, setB] = useState<string>("");
  const [lens, setLens] = useState<Lens>("planner");
  const [cmp, setCmp] = useState<Comparison | null>(null);
  // the finding sentence's figures, from what the tab already reads
  const runA = runs.find((r) => r.run_id === a);
  const runB = runs.find((r) => r.run_id === b);
  useNarrativeExtra("portfolio/compare-two-runs", on("compare-two-runs") && runA && runB && a !== b ? { run_a: runLabel(runA), run_b: runLabel(runB) } : null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // the batch on screen, the same on Sites on one basis and Programme
  const batch = useBatch();

  useEffect(() => {
    let live = true;
    // the newest 50 finished runs, of studies or of every kind: the server filters, then caps
    api
      .runs(internal, "done")
      .then(({ runs }) => {
        if (!live) return;
        const done = runs.filter((r) => r.status === "done");
        setRuns(done);
        const first = study.runId && done.some((r) => r.run_id === study.runId) ? study.runId : done[0]?.run_id ?? "";
        // a pick the list no longer holds (the switch turned off) goes back to the default
        const kept = (x: string) => (x && done.some((r) => r.run_id === x) ? x : "");
        setA((x) => kept(x) || first);
        setB((x) => kept(x) || (done.find((r) => r.run_id !== first)?.run_id ?? ""));
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [study.runId, internal]);

  useEffect(() => {
    if (!a || !b) return;
    let live = true;
    setBusy(true);
    setError(null);
    api
      .compare(a, b)
      .then((c) => live && setCmp(c))
      .catch((e: Error) => live && setError(e.message))
      .finally(() => live && setBusy(false));
    return () => {
      live = false;
    };
  }, [a, b]);

  const groups = useMemo(() => {
    const out = new Map<string, CompareRow[]>();
    for (const r of cmp ? rowsFor(cmp.rows, lens) : []) (out.get(r.group) ?? out.set(r.group, []).get(r.group)!).push(r);
    return [...out.entries()];
  }, [cmp, lens]);

  const picker = (label: string, value: string, set: (v: string) => void) => (
    <label className="row" style={{ gap: 8 }}>
      <span>{label}</span>
      <select value={value} onChange={(e) => set(e.target.value)} aria-label={`run ${label}`}>
        <option value="">choose a run</option>
        {runs.map((r) => (
          <option key={r.run_id} value={r.run_id}>
            {runLabel(r)}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <>
      <PageHead n={null} title="Portfolio" question="Which sites need how much, and how do two runs compare?" page="portfolio" />
      {on("sites-on-one-basis") && <BatchSection setMap={setMap} b={batch} />}
      {on("programme") && <ProgrammeSection setMap={setMap} b={batch} />}
      {on("across-countries") && <AcrossSection />}
      {on("find-sites") && <FindSitesSection study={study} go={go} setMap={setMap} />}
      {on("compare-two-runs") && (
        <>
      <h3>Two runs side by side</h3>
      <div className="row" style={{ gap: 16, flexWrap: "wrap" }}>
        {picker("A", a, setA)}
        {picker("B", b, setB)}
        <InternalSwitch on={internal} set={setInternal} />
        <span className="seg">
          {LENSES.map((l) => (
            <button key={l} className={lens === l ? "on" : ""} aria-pressed={lens === l} onClick={() => setLens(l)}>
              {l === "planner" ? "Planner" : "Investor"}
            </button>
          ))}
        </span>
      </div>
      {runs.length < 2 && !error && <p className="note">Two finished runs are needed. Run a second site, or the same site with other assumptions.</p>}
      {error && <div className="error">{error}</div>}
      {busy && <p className="note">Reading both runs…</p>}
      {cmp && (
        <>
          <Block title="What differs in the assumptions">
            <p className="note">
              {cmp.same_site ? "The same site." : "Two different sites."} {cmp.same_code ? "The same code version." : "Different code versions, so method changes can explain part of the gap."}
            </p>
            {cmp.assumption_differences.length === 0 ? (
              <p>The same settings and assumptions.</p>
            ) : (
              <table className="t">
                <thead>
                  <tr>
                    <th>Setting</th>
                    <th>A</th>
                    <th>B</th>
                  </tr>
                </thead>
                <tbody>
                  {cmp.assumption_differences.map((d) => (
                    <tr key={d.key}>
                      <td>{d.key}</td>
                      <td>{cell(d.a, "")}</td>
                      <td>{cell(d.b, "")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Block>
          {cmp.solar && (
            <Block title="Solar year">
              {cmp.solar.same ? (
                <p>
                  Both runs sized on <SolarLine s={cmp.solar.a} />.
                </p>
              ) : (
                <>
                  <p className="warn" data-testid="solar-differs">
                    The two runs sized on different solar years, so their supply, costs and verdicts differ for that
                    reason alone.
                  </p>
                  <table className="t">
                    <tbody>
                      <tr>
                        <td>A</td>
                        <td>
                          <SolarLine s={cmp.solar.a} />
                        </td>
                      </tr>
                      <tr>
                        <td>B</td>
                        <td>
                          <SolarLine s={cmp.solar.b} />
                        </td>
                      </tr>
                    </tbody>
                  </table>
                </>
              )}
            </Block>
          )}
          <Block title="Data snapshot">
            {cmp.same_snapshot ? (
              <p>Both runs read the same datasets at the same versions.</p>
            ) : (
              <>
                <p>The two runs read different data. A like-for-like comparison needs the same snapshot, so read the gaps below with that in mind.</p>
                <table className="t">
                  <thead>
                    <tr>
                      <th>Dataset</th>
                      <th>A</th>
                      <th>B</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cmp.snapshot_differences.map((d) => (
                      <tr key={d.dataset_id}>
                        <td>{datasetReaderName(d.dataset_id)}</td>
                        <td>{d.a.join(", ") || "not read"}</td>
                        <td>{d.b.join(", ") || "not read"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            )}
          </Block>
          <Block title="Flags raised">
            <table className="t">
              <tbody>
                <tr>
                  <td>A</td>
                  <td>{flagList(cmp.flags.a)}</td>
                </tr>
                <tr>
                  <td>B</td>
                  <td>{flagList(cmp.flags.b)}</td>
                </tr>
              </tbody>
            </table>
          </Block>
          <Block title="Headlines side by side">
            <table className="t">
              <thead>
                <tr>
                  <th>Headline</th>
                  <th>A</th>
                  <th>B</th>
                  <th>B minus A</th>
                  <th>From</th>
                </tr>
              </thead>
              {groups.map(([g, rows]) => (
                <tbody key={g}>
                  <tr>
                    <th colSpan={5}>{g}</th>
                  </tr>
                  {rows.map((r) => (
                    <tr key={`${r.block}:${r.label}`}>
                      <td>
                        {r.label} <span className="note">{r.unit === "share" || r.unit === "count" ? "" : r.unit}</span>
                        {r.note && <div className="note">{r.note}</div>}
                      </td>
                      <td>{cell(r.a, r.unit)}</td>
                      <td>{cell(r.b, r.unit)}</td>
                      <td>{diffText(r)}</td>
                      <td className="note">{r.block}</td>
                    </tr>
                  ))}
                </tbody>
              ))}
            </table>
          </Block>
        </>
      )}
        </>
      )}
    </>
  );
}
