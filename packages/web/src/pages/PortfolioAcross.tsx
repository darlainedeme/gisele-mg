import { Fragment, useEffect, useState } from "react";
import { api } from "../api";
import { COVERAGE_READS, PIPELINE_CHECK, PIPELINE_CHECK_WHY, POOLED, POOLED_NAME, TAKE_UP, TAKE_UP_BAR, TAKE_UP_KEY, batchesOf, clearingText, curveOf, flipsText, observedText, sizeBasisText, takeUpText, usdSigned } from "../across";
import { fmt, fmtCount, fmtGrouped, TagChip } from "../components/Num";
import { useNarrativeExtra } from "../narrativeExtra";
import { RwiLicence } from "../components/RwiLicence";
import { Block } from "../components/ui";
import { useFitWidth } from "../charts/fitWidth";
import { ChartFrame, type Bind } from "../charts/frame";
import type { AcrossLens, AcrossStep, AcrossView as View } from "../types";

const COLOURS = ["--oi-blue", "--oi-orange", "--oi-green", "--oi-purple", "--oi-vermillion", "--oi-sky"];

export function AcrossCurve({ steps, view, label }: { steps: AcrossStep[]; view: View; label: string }) {
  const [W, fitRef] = useFitWidth(620, 480);
  const H = 210, L = 58, R = 12, T = 18, B = 44;
  const total = Math.max(1, ...steps.map((s) => s.to));
  const low = Math.min(0, ...steps.map((s) => s.subsidy));
  const high = Math.max(0, ...steps.map((s) => s.subsidy));
  const span = high - low || 1;
  const x = (v: number) => L + v / total * (W - L - R);
  const y = (v: number) => T + (high - v) / span * (H - T - B);
  const draw = (bind: Bind) => (
    <svg ref={fitRef} className="chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`${label}, ${view.lens} lens`} data-testid="across-curve">
      {steps.map((s, i) => {
        const country = view.countries.findIndex((c) => c.batch_id === s.batch_id && c.iso3 === s.iso3);
        // a repeat of an area already on the curve is a scenario observation, drawn paler
        const repeat = s.repeat_of ? `, a repeat of the site at rank ${s.repeat_of}: a scenario observation` : "";
        // a site on the take-up basis keeps its bar, outlined dashed
        const takeUp = s.basis === TAKE_UP;
        const tip = `${s.name}, ${view.countries[country]?.name ?? "country not recorded"}: ${fmtCount(s.connections)} connections, ${usdSigned(s.subsidy)} per connection${repeat}${takeUp ? `, ${TAKE_UP_BAR}` : ""}`;
        return (
          <rect key={i} x={x(s.from)} y={Math.min(y(0), y(s.subsidy))} width={x(s.to) - x(s.from)} height={Math.abs(y(0) - y(s.subsidy))} data-basis={s.basis ?? undefined} style={{ fill: `var(${COLOURS[Math.max(0, country) % COLOURS.length]})`, fillOpacity: s.repeat_of ? 0.4 : undefined, ...(takeUp ? { stroke: "var(--ink)", strokeWidth: 1.5, strokeDasharray: "3 2" } : {}) }} {...bind(tip)}>
            <title>{`${s.name}, ${view.countries[country]?.name ?? s.iso3 ?? "country not recorded"}: ${fmtCount(s.connections)} connections, ${usdSigned(s.subsidy)} per connection${repeat}${takeUp ? `, ${TAKE_UP_BAR}` : ""}`}</title>
          </rect>
        );
      })}
      <line x1={x(0)} x2={x(total)} y1={y(0)} y2={y(0)} style={{ stroke: "var(--ink-3)" }} />
      <line x1={x(0)} x2={x(0)} y1={T} y2={H - B} style={{ stroke: "var(--ink-3)" }} />
      {[...new Set([low, 0, high])].map((v) => (
        <text key={v} x={L - 4} y={y(v) + 4} textAnchor="end" style={{ fill: "var(--ink-3)" }}>{fmt(v)}</text>
      ))}
      <text x={x(total)} y={H - 28} textAnchor="end">{steps.length ? fmtCount(Math.max(...steps.map((s) => s.to))) : "0"}</text>
      <text x={L} y={H - 16}>Connections, cumulative</text>
      <text x={L} y={H - 3}>USD per connection, present value, {view.lens} lens</text>
    </svg>
  );
  return (
    <ChartFrame compact title={`${label}, ${view.lens} lens`} data={{
      name: `supply-curve-${view.lens}`,
      header: ["Site", "Connections", "Cumulative connections", "Present value per connection (USD)"],
      rows: steps.map((s) => [s.name, s.connections, s.to, s.subsidy]),
    }}>
      {draw}
    </ChartFrame>
  );
}

export function AcrossView({ view, pick, onPick, onLens, scheduleUrl }: {
  view: View;
  pick: string;
  onPick?: (pick: string) => void;
  onLens?: (lens: AcrossLens) => void;
  scheduleUrl: string;
}) {
  const country = view.countries.find((c) => c.batch_id === pick);
  const totals = pick === POOLED ? view.pooled : country?.lenses[view.lens];
  const steps = curveOf(view, pick);
  const label = pick === POOLED ? POOLED_NAME : `${country?.name ?? "Country"} (${pick})`;
  return (
    <>
      <div className="callout banner" role="note" data-testid="across-banner">
        <div className="t">{PIPELINE_CHECK}</div>
        {PIPELINE_CHECK_WHY}
      </div>
      <span className="seg" data-testid="across-lens">
        {(["planner", "investor"] as const).map((lens) => (
          <button key={lens} className={view.lens === lens ? "on" : ""} aria-pressed={view.lens === lens} onClick={() => onLens?.(lens)}>
            {lens === "planner" ? "Planner" : "Investor"}
          </button>
        ))}
      </span>
      <Block title="The countries side by side" how={
        <>
          <p>The key is {view.key_label}. Each country ranks against its own threshold.</p>
          <p>{view.need_rule.rule}. {view.need_rule.beside}. <TagChip tag={view.need_rule.tag} /></p>
          <p>The flips and rank correlation are between the two lenses over the same sites. {view.scenarios_note}</p>
        </>
      }>
        <div className="tw">
          <table className="t" data-testid="across-countries">
            <thead>
              <tr>
                <th>Country, batch</th><th>Sites</th><th>Threshold</th>
                <th className="n">P10</th><th className="n">P50</th><th className="n">P90</th><th>Clearing</th><th className="n">Connections</th>
                <th className="n">Paid</th><th className="n">Surplus</th><th className="n">Surplus sites</th><th>Lens flips</th><th className="n">Rank correlation</th>
              </tr>
            </thead>
            <tbody>
              {view.countries.map((c, i) => {
                const f = c.lenses[view.lens];
                const money = paidOf(f);
                const takeUp = takeUpText(f);
                // a short label on one line, a longer phrase on two, a figure with its unit, and
                // the take-up note on its own line across the table
                return (
                  <Fragment key={c.batch_id ?? i}>
                    <tr data-testid="across-country" data-iso3={c.iso3 ?? undefined} className={takeUp ? "lead" : undefined}>
                      <td className="nw">{c.name}<div className="note">{c.batch_id}</div></td>
                      <td className="nw">{c.done} done of {c.sites}, {c.failed} failed{f.repeats ? `, ${f.repeats} repeated` : ""}</td>
                      <td title={c.threshold.basis}><span className="two" style={{ minWidth: "15ch" }}>{c.threshold.label} <TagChip tag={c.threshold.tag} /></span></td>
                      <td className="n" data-k="p10">{f.p10 === null ? "–" : fmt(f.p10)}</td>
                      <td className="n" data-k="p50">{f.p50 === null ? "–" : fmt(f.p50)}</td>
                      <td className="n" data-k="p90">{f.p90 === null ? "–" : fmt(f.p90)}</td>
                      <td data-k="clearing"><span className="two" style={{ minWidth: "18ch" }}>{clearingText(c, view.lens)}</span></td>
                      <td className="n" data-k="connections">{fmtCount(f.connections)}</td>
                      <td className="n" data-k="paid">{usdSigned(money.paid)}</td>
                      <td className="n" data-k="surplus">{usdSigned(money.surplus)}</td>
                      <td className="n" data-k="surplus-sites">{money.surplusSites}</td>
                      <td data-k="flips"><span className="two" style={{ minWidth: "22ch" }}>{flipsText(c)}</span></td>
                      <td className="n" data-k="rank" title={c.flips.rank_correlation_method}>{c.flips.rank_correlation === null ? "–" : fmt(c.flips.rank_correlation, 2)}</td>
                    </tr>
                    {takeUp && (
                      <tr className="follow method" data-take-up={c.iso3 ?? undefined}>
                        <td colSpan={13} className="note" data-k="take-up" title={(f.take_up_sites ?? []).join(", ") || undefined}>
                          {takeUp}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
        <ul className="note" data-testid="across-coverage">
          {view.countries.map((c, i) => <li key={c.batch_id ?? i}>{c.coverage.line}</li>)}
        </ul>
        {view.asymmetry && <p className="note" data-testid="across-asymmetry">{`${view.asymmetry}.`}</p>}
        {view.countries.some((c) => c.size_basis) && (
          <ul className="note" data-testid="across-size">
            {view.countries.map((c, i) => c.size_basis && (
              <li key={c.batch_id ?? i} data-iso3={c.iso3 ?? undefined} title={c.size_basis.note}>{sizeBasisText(c)} <TagChip tag={c.size_basis.tag} /></li>
            ))}
          </ul>
        )}
        <p className="note" data-testid="across-coverage-reads">{COVERAGE_READS}</p>
      </Block>
      <Block title="Supply curves">
        <select data-testid="across-pick" aria-label="Supply curve" value={pick} onChange={(e) => onPick?.(e.target.value)} style={{ maxWidth: "100%" }}>
          {view.countries.map((c, i) => <option key={c.batch_id ?? i} value={c.batch_id ?? ""}>{`${c.name} (${c.batch_id})`}</option>)}
          <option value={POOLED}>{POOLED_NAME}</option>
        </select>
        {pick === POOLED && <p className="note" data-testid="across-pooled">{view.pooled.label + ". Pipeline samples, not a programme's ranking across countries."}</p>}
        <AcrossCurve steps={steps} view={view} label={label} />
        {!steps.length && <p className="note">No sites on this curve.</p>}
        {steps.some((s) => s.basis === TAKE_UP) && <p className="note" data-testid="across-take-up-key">{TAKE_UP_KEY}</p>}
        {totals && <p className="note" data-testid="across-totals">{totalsText(totals)} <TagChip tag={view.need_rule.tag} /></p>}
        {totals && observedText(totals) && <p className="note" data-testid="across-observed">{observedText(totals)}</p>}
        {totals && takeUpText(totals) && <p className="note" data-testid="across-take-up">{takeUpText(totals)}</p>}
        {pick === POOLED && <a href={scheduleUrl} download data-testid="across-schedule">Download the pooled schedule (CSV), pipeline samples</a>}
        {/* the index's credit once on the page, under the curve that reads it */}
        <RwiLicence where />
      </Block>
    </>
  );
}

export function AcrossSection() {
  const [lens, setLens] = useState<AcrossLens>("planner");
  const [pick, setPick] = useState("");
  const [view, setView] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setView(null);
    setError(null);
    api.across(lens)
      .then((answer) => {
        if (!live) return;
        setPick((p) => p === POOLED || answer.countries.some((c) => c.batch_id === p) ? p : answer.countries[0]?.batch_id ?? "");
        setView(answer);
      })
      .catch((e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [lens]);
  // the finding sentence's figures, from what the tab already reads
  useNarrativeExtra(
    "portfolio/across-countries",
    view && view.countries.length ? { n_countries: fmtGrouped(view.countries.length), n_sites: fmtGrouped(view.pooled.curve.length) } : null,
  );
  if (error) return <div className="error">{error}</div>;
  if (!view || view.lens !== lens) return <p className="note">Reading each country's newest batch…</p>;
  return <AcrossView view={view} pick={pick} onPick={setPick} onLens={setLens} scheduleUrl={api.acrossScheduleUrl(lens, batchesOf(view))} />;
}

/** A country's or the pool's money: from the view's version 2 fields, or from version 1's as a view
 * kept from before it holds them (a recording), where what is paid is the positive need and the
 * surplus what the signed sum lacks of it. */
export function paidOf(f: {
  paid_usd?: number;
  surplus_usd?: number;
  surplus_sites?: number;
  need_signed_usd?: number;
  need_usd?: number;
  need_positive_usd?: number;
  negative_sites?: number;
}): { paid: number; surplus: number; surplusSites: number; signed: number } {
  if (typeof f.paid_usd === "number") {
    return { paid: f.paid_usd, surplus: f.surplus_usd ?? 0, surplusSites: f.surplus_sites ?? 0, signed: f.need_signed_usd ?? f.paid_usd - (f.surplus_usd ?? 0) };
  }
  const paid = f.need_positive_usd ?? 0;
  const signed = f.need_usd ?? 0;
  return { paid, surplus: paid - signed, surplusSites: f.negative_sites ?? 0, signed };
}

/** The curve's totals in words: what is paid, and the surplus beside it, never spent on another
 * site. */
export function totalsText(t: Parameters<typeof paidOf>[0] & { connections: number }): string {
  const m = paidOf(t);
  const beside =
    m.surplusSites > 0
      ? `${usdSigned(m.surplus)} surplus at ${m.surplusSites} ${m.surplusSites === 1 ? "site" : "sites"}, never spent on another site`
      : "no site with a surplus";
  return `${fmtCount(t.connections)} connections, ${usdSigned(m.paid)} paid, ${beside}`;
}
