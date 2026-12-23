// Business model, Bankability: the run as an investor and a lender read it, sections A to H, from
// `GET /api/runs/{id}/bankability`. The Finance sub-page became this one: block 9's stored
// financing record is its last part, as it was.
//
// Every figure, label and sentence is the route's; the page arranges them. Each acronym explains
// itself from the lexicon on hover (term hints), each benchmark names its source, and each table
// downloads as CSV. The route reads the investor lens; the planner's grant is B's
// public-economics figure, and the split of the gap between the lenses stays on The verdict.

import { columnSizingLine } from "./bankSizing";
import { linkSpans } from "./bankLinks";
import { summaryBlocks } from "./summaryData";
import { useEffect, useState, type ReactNode } from "react";
import type { PageProps } from "../App";
import { LineChart } from "../charts/kit";
import { fmt } from "../components/Num";
import { Callout, Parts, ScrollBox } from "../components/ui";
import { PlannedHere } from "../components/Planned";
import { useWide } from "./supplyWeek";
import "./bankability.css";
import { COST_COVERING } from "../drawnAt";
import type { Study } from "../study";
import {
  benchmarkParts,
  benchmarkValue,
  csv,
  csvHref,
  irrWords,
  list,
  num,
  pct,
  rec,
  str,
  TERM_BOUNDS,
  termsQuery,
  usd,
  useBankability,
  type Column,
  type Rec,
  type Terms,
} from "../bankability";

const AFFORDABLE = "the affordable tariff";
// the methods record behind every figure, linked from the page
const METHODS = "https://github.com/darlainedeme/gisele-mg/blob/main/docs/methods/11-business-model.md";
// a value's tag in the reader's words: D is a placeholder with no source yet
const TAG_WORDS: Record<string, string> = { default: "placeholder (D)", proxy: "estimate (P)", reference: "reference", measured: "measured (M)" };

function MethodsLink() {
  return (
    <a href={METHODS} target="_blank" rel="noreferrer" data-testid="bank-methods">
      the methods record
    </a>
  );
}

/** A table's CSV link, named for the table. */
function CsvLink({ name, text }: { name: string; text: string }) {
  return (
    <a className="csv" download={`bankability-${name}.csv`} href={csvHref(text)} data-testid={`bank-csv-${name}`}>
      Download (CSV)
    </a>
  );
}

/** A benchmark as a line: its label and figure, its source on hover and in the Assumptions part. */
function Bench({ b }: { b: Rec }) {
  const source = str(b.source);
  return (
    <li className="bank-bench" title={source ? `Source: ${source}` : undefined} data-testid="bank-bench">
      {str(b.label)}: <b>{benchmarkValue(b)}</b>
    </li>
  );
}

function Benches({ all, keys }: { all: Rec; keys: string[] }) {
  const rows = keys.map((k) => rec(all[k])).filter((b) => str(b.label));
  return rows.length ? (
    <ul className="bank-benches" aria-label="Benchmarks">
      {rows.map((b, i) => (
        <Bench key={i} b={b} />
      ))}
    </ul>
  ) : null;
}

function Card({ id, title, sub, children }: { id: string; title: string; sub?: string | null; children: ReactNode }) {
  return (
    <section className="bank-card" data-testid={`bank-${id}`}>
      <h3>{title}</h3>
      {sub && <p className="note bank-sub">{sub}</p>}
      {children}
    </section>
  );
}

/** An IRR line: "Project IRR: 8.1% real, ..." where there is a rate; the route's own sentence
 * where there is none or several ("IRR not unique (4 sign changes): ..."), so no line reads
 * "IRR: no IRR". */
function IrrLine({ irr, what }: { irr: ReturnType<typeof irrWords>; what: string }) {
  if (irr.status === "unique" || irr.status === "one_found")
    return (
      <>
        {what}: <b>{irr.figure}</b>
      </>
    );
  const s = irr.figure.charAt(0).toUpperCase() + irr.figure.slice(1);
  return (
    <>
      <b>{s}</b>
      {/with the grant/.test(what) ? " (with the grant)" : ""}
    </>
  );
}

// ---- A to E, one card each

function CardA({ col, all, notes }: { col: Rec; all: Rec; notes: string[] }) {
  const a = rec(col.a_returns);
  const irr = irrWords(a.irr);
  const atHurdles = list(a.npv_at_hurdles);
  const why = notes.find((n) => /^After a grant/i.test(n)) ?? null;
  return (
    <Card id="a" title="A. Returns before support" sub="The project's own flows, with every public payment taken out">
      <p className="bank-fig" data-testid="bank-a-irr" data-status={irr.status}>
        <IrrLine irr={irr} what="Project IRR" />
      </p>
      {irr.note && <p className="note">{irr.note}</p>}
      <p>
        NPV at the WACC ({pct(a.wacc_real)} real): <b>{usd(a.npv_wacc_usd)}</b>
      </p>
      {atHurdles.length > 0 && (
        <p>
          NPV at {atHurdles.map((h) => pct(h.hurdle_nominal, 0)).join(", ")} nominal:{" "}
          {atHurdles.map((h) => usd(h.npv_usd)).join("; ")}
        </p>
      )}
      {num(a.payback_year) !== null && <p>Payback in year {fmt(num(a.payback_year) ?? 0, 0)}</p>}
      <Benches all={all} keys={["owner_hurdle", "developer_hurdle", "base_case_irr"]} />
      {why && <p className="note">{why}</p>}
    </Card>
  );
}

function hurdleRow(r: Rec): string[] {
  const reaches = r.reaches === true || str(r.status) === "computed";
  if (reaches) return [pct(r.hurdle_nominal, 0), usd(r.grant_per_connection_usd), pct(r.capital_grant_share, 0)];
  const op = num(r.operating_support_usd_kwh);
  return [
    pct(r.hurdle_nominal, 0),
    str(r.status) === "operating_not_covered" ? "no capital grant reaches it" : "not reachable",
    op !== null ? `and USD ${fmt(op, 2)}/kWh a year` : "–",
  ];
}

function CardB({ col, all, head, go }: { col: Rec; all: Rec; head: Rec; go: PageProps["go"] }) {
  const b = rec(col.b_support);
  const rows = list(b.rows);
  const wacc = rec(b.at_wacc);
  const table = rows.map(hurdleRow);
  const planner = num(head.planner_grant_per_connection_usd);
  return (
    <Card id="b" title="B. Support needed" sub="The grant per connection that brings the return to each hurdle">
      {str(b.summary) && (
        <p className="bank-fig" data-testid="bank-b-summary">
          <b>{str(b.summary)}</b>
        </p>
      )}
      {table.length > 0 && (
        <>
          <table className="t bank-t" data-testid="bank-b-hurdles">
            <thead>
              <tr>
                <th>Hurdle, nominal</th>
                <th>Grant per connection</th>
                {/* two whole lines in the half-width card, never past its edge */}
                <th>
                  <span className="nw">Share of capex,</span>
                  <br />
                  <span className="nw">or operating support</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {table.map((r, i) => (
                <tr key={i} title={str(rows[i].message) ?? undefined}>
                  {r.map((c, j) => (
                    <td key={j}>{c}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <CsvLink name="b-hurdles" text={csv(["hurdle_nominal", "grant_per_connection", "share_of_capex_or_operating_support"], table)} />
        </>
      )}
      {num(wacc.grant_per_connection_usd) !== null && (
        <p title={str(wacc.label) ?? undefined}>
          At the WACC ({pct(wacc.rate_real)} real), the investor's grant: <b>{usd(wacc.grant_per_connection_usd)}</b> per connection,{" "}
          {pct(wacc.capital_grant_share, 0)} of capex
        </p>
      )}
      <p data-testid="bank-b-planner" title={str(head.planner_label) ?? undefined}>
        The planner's grant, the public-economics figure: <b>{planner !== null ? usd(planner) : "none at this tariff"}</b>.{" "}
        <button className="link" onClick={() => go("business", "the-verdict")}>
          The verdict
        </button>{" "}
        splits the gap between the lenses.
      </p>
      <Benches all={all} keys={["grant_per_connection", "uef_grant", "brookings_grant", "grant_share_cap"]} />
    </Card>
  );
}

function CardC({ col, all }: { col: Rec; all: Rec }) {
  const c = rec(col.c_operating);
  const u = rec(c.unit_economics);
  const years = Array.isArray(c.recovery_by_year) ? c.recovery_by_year.length : 20;
  return (
    <Card id="c" title="C. Can it run itself" sub="Revenue against the running costs, before any support">
      <p className="bank-fig">
        Operating cost recovery in year 5: <b>{num(c.recovery_year5) !== null ? fmt(num(c.recovery_year5) ?? 0, 2) : "–"}</b>
        {num(c.recovery_year5) !== null && ((num(c.recovery_year5) ?? 0) >= 1 ? ", above 1.0" : ", below 1.0")}
      </p>
      <p>
        Operating margin in year 5: <b>{pct(c.margin_year5, 0)}</b>; costs covered in {fmt(num(c.years_covered) ?? 0, 0)} of {years} years
      </p>
      <p>
        ARPU: <b>USD {fmt(num(c.arpu_levelised_usd_month) ?? NaN, 2)}</b> a month, against <b>USD {fmt(num(c.break_even_arpu_usd_month) ?? NaN, 2)}</b> to break even
        (USD {fmt(num(c.running_only_arpu_usd_month) ?? NaN, 2)} for the running costs alone)
      </p>
      <p className="note">
        Capex {usd(u.capex_per_connection_usd)} and running costs {usd(u.running_cost_per_connection_year5_usd)} a year per connection; revenue USD{" "}
        {fmt(num(u.revenue_per_kwh_usd) ?? NaN, 3)}/kWh
      </p>
      <Benches all={all} keys={["operating_recovery", "operating_margin", "arpu", "opex_per_connection"]} />
    </Card>
  );
}

function TermsForm({ terms, setTerms, reset, d }: { terms: Terms; setTerms: (t: Terms) => void; reset: () => void; d: Rec }) {
  const t = rec(d.terms);
  const field = (k: "dscr" | "tenor_years" | "rate_real" | "gearing_cap", label: string, scale = 1, step = 0.1) => (
    <label className="bank-term">
      {label}
      <input
        type="number"
        step={step}
        min={TERM_BOUNDS[k][0] * scale}
        max={TERM_BOUNDS[k][1] * scale}
        aria-label={label}
        defaultValue={num(t[k]) !== null ? String(Math.round((num(t[k]) ?? 0) * scale * 1000) / 1000) : ""}
        onChange={(e) => {
          const v = Number(e.target.value);
          setTerms({ ...terms, [k]: e.target.value === "" || !Number.isFinite(v) ? undefined : v / scale });
        }}
      />
    </label>
  );
  return (
    <div className="bank-terms" data-testid="bank-terms">
      {field("dscr", "DSCR", 1, 0.1)}
      {field("tenor_years", "Tenor, years", 1, 1)}
      {field("rate_real", "Rate, % real", 100, 0.5)}
      {field("gearing_cap", "Gearing cap, %", 100, 5)}
      <label className="bank-term">
        Currency
        <select aria-label="Currency" value={terms.currency ?? str(t.currency) ?? "hard"} onChange={(e) => setTerms({ ...terms, currency: e.target.value as "hard" | "local" })}>
          <option value="hard">hard</option>
          <option value="local">local</option>
        </select>
      </label>
      {Object.keys(termsQuery(terms)).length > 0 && (
        <button className="link" onClick={reset} data-testid="bank-terms-reset">
          Back to the run's terms
        </button>
      )}
    </div>
  );
}

function CardD({ col, all, terms, setTerms, reset, gen, whatIf, refused }: { col: Rec; all: Rec; terms: Terms; setTerms: (t: Terms) => void; reset: () => void; gen: number; whatIf: boolean; refused: string | null }) {
  const d = rec(col.d_debt);
  const t = rec(d.terms);
  const cover = rec(d.cover);
  const s = rec(col.structure);
  return (
    <Card id="d" title="D. Debt it can carry" sub="The site's contribution to a portfolio facility, not a standalone loan">
      <p className="bank-fig" data-testid="bank-d-debt">
        Debt: <b>{usd(d.debt_usd)}</b>, {pct(d.share_of_capex, 0)} of capex, limited by {str(d.limited_by) ?? "–"}
        {whatIf && <span className="note"> (on the terms you set; nothing is stored)</span>}
      </p>
      {str(s.d) && <p className="note">{str(s.d)}</p>}
      <p>
        At a {fmt(num(t.dscr) ?? NaN, 1)}x DSCR over {fmt(num(t.tenor_years) ?? NaN, 0)} years, {pct(t.rate_real)} real ({pct(t.rate_nominal)} nominal),{" "}
        {str(t.currency) === "local" ? "local currency" : "hard currency"}, gearing capped at {pct(t.gearing_cap, 0)}
      </p>
      {cover.drawn === true && (
        <p>
          DSCR lowest <b>{fmt(num(cover.dscr_min) ?? NaN, 2)}</b>, average {fmt(num(cover.dscr_avg) ?? NaN, 2)}; LLCR {fmt(num(cover.llcr) ?? NaN, 2)}
          {num(cover.repaid_year) !== null && `; repaid in year ${fmt(num(cover.repaid_year) ?? 0, 0)}`}
        </p>
      )}
      {/* remounted on reset, so the inputs show the run's terms again */}
      <TermsForm key={gen} terms={terms} setTerms={setTerms} reset={reset} d={d} />
      {refused && (
        <p className="note bank-refused" data-testid="bank-terms-refused">
          These terms were refused, in the route's words: {refused}. The figures are the run's own.
        </p>
      )}
      <Benches all={all} keys={["dscr_sizing", "dscr_contracted", "debt_to_ebitda", "moz_lending_rate", "moz_debt_crevani"]} />
    </Card>
  );
}

function CardE({ col, all }: { col: Rec; all: Rec }) {
  const e = rec(col.e_equity);
  const s = rec(col.structure);
  const eq = rec(e.equity_irr);
  const proj = irrWords(e.project_irr);
  const eqFig = num(eq.real) !== null ? `${pct(eq.real)} real, ${pct(eq.nominal_usd)} nominal in USD` : str(eq.reason) ?? "–";
  return (
    <Card id="e" title="E. Equity return with grant and debt" sub="After the grant, the debt service and tax">
      <p className="bank-fig" data-testid="bank-e-equity">
        Equity IRR: <b>{eqFig}</b>
      </p>
      <p data-testid="bank-e-project" data-status={proj.status}>
        <IrrLine irr={proj} what="Project IRR with the grant" />
        {proj.note && <span className="note"> ({proj.note})</span>}
      </p>
      <p>
        Grant {usd(e.grant_per_connection_usd)} per connection; debt {usd(e.debt_usd)}; equity {usd(Math.max(0, num(e.equity_year0_usd) ?? 0))}
      </p>
      {str(s.e_f) && <p className="note">{str(s.e_f)}</p>}
      {str(e.grant_timing) && <p className="note">{str(e.grant_timing)}</p>}
      <Benches all={all} keys={["equity_irr", "developer_hurdle", "kenya_cost_of_equity"]} />
    </Card>
  );
}

// ---- F, G, H

function PartF({ col }: { col: Rec }) {
  // a wide drawing on a wide panel, so the chart keeps its height low and the tables keep room
  const wide = useWide();
  const f = rec(col.f_sources_uses);
  const gap = rec(f.cash_gap);
  const months = list(gap.months);
  const uses = list(f.uses);
  const total = num(f.uses_total_usd) ?? 0;
  const sources = list(f.sources);
  const SRC: Record<string, string> = { grant: "Grant", debt: "Debt", equity: "Equity" };
  const useRows = uses.map((u) => [str(u.use) ?? "", fmt(num(u.usd) ?? 0, 0)]);
  const srcRows = sources.map((s) => [SRC[str(s.source) ?? ""] ?? str(s.source) ?? "", fmt(num(s.usd) ?? 0, 0), pct(s.share, 0)]);
  return (
    <div className="block" data-testid="bank-f">
      <p className="answer" data-testid="bank-f-line">
        The developer pre-finances the build: the funding need peaks at <b>{usd(gap.peak_funding_need_usd)}</b>, bridged at a cost of{" "}
        <b>{usd(gap.bridge_cost_usd)}</b>, {usd(gap.grant_delay_cost_usd)} of it from waiting for the grant, paid in month {fmt(num(gap.grant_paid_month) ?? NaN, 0)}
        {num(gap.approval_lag_months) ? ` after a ${fmt(num(gap.approval_lag_months) ?? 0, 0)}-month approval` : ""}.
      </p>
      {months.length > 0 && (
        <LineChart
          title="The cash gap, month by month: what the developer must fund until the grant is paid"
          x={months.map((m) => `month ${fmt(num(m.month) ?? 0, 0)}`)}
          unit="USD"
          digits={0}
          w={wide ? 800 : undefined}
          series={[
            { label: "funding need", values: months.map((m) => num(m.need_usd) ?? 0), color: "--oi-vermillion" },
            { label: "bridge drawn", values: months.map((m) => num(m.bridge_usd) ?? 0), color: "--oi-blue", dashed: true },
            { label: "grant received", values: months.map((m) => num(m.receipts_usd) ?? 0), color: "--oi-green" },
          ]}
        />
      )}
      <ScrollBox label="Sources and uses">
        <div className="bank-two">
          <div>
            <table className="t bank-t" data-testid="bank-f-uses">
              <thead>
                <tr>
                  <th>Uses</th>
                  <th className="n">USD</th>
                </tr>
              </thead>
              <tbody>
                {useRows.map((r, i) => (
                  <tr key={i}>
                    <td>{r[0]}</td>
                    <td className="n">{r[1]}</td>
                  </tr>
                ))}
                {total > 0 && (
                  <tr>
                    <td>
                      <b>Total</b>
                    </td>
                    <td className="n">
                      <b>{fmt(total, 0)}</b>
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
            <CsvLink name="f-uses" text={csv(["use", "usd"], [...uses.map((u) => [str(u.use), num(u.usd)]), ["total", num(f.uses_total_usd)]])} />
            {num(f.later_capex_usd) ? <p className="note">Later capex, not in the build: {usd(f.later_capex_usd)}</p> : null}
          </div>
          <div>
            <table className="t bank-t" data-testid="bank-f-sources">
              <thead>
                <tr>
                  <th>Sources</th>
                  <th className="n">USD</th>
                  <th className="n">Share</th>
                </tr>
              </thead>
              <tbody>
                {srcRows.map((r, i) => (
                  <tr key={i}>
                    <td>{r[0]}</td>
                    <td className="n">{r[1]}</td>
                    <td className="n">{r[2]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <CsvLink name="f-sources" text={csv(["source", "usd", "share"], sources.map((s) => [str(s.source), num(s.usd), num(s.share)]))} />
            {str(gap.rule) && <p className="note">{str(gap.rule)}</p>}
          </div>
        </div>
      </ScrollBox>
    </div>
  );
}

const STRESS_WORDS: Record<string, string> = {
  demand: "Demand",
  tariff: "Tariff",
  om: "O&M",
  collection: "Collection",
  devaluation: "Devaluation",
  catch_up: "Devaluation, tariff catches up",
};

function PartG({ col, all }: { col: Rec; all: Rec }) {
  const rows = list(col.g_stresses);
  const published = rec(rec(all.stress_deltas));
  const words = (g: Rec) => `${STRESS_WORDS[str(g.stress) ?? ""] ?? str(g.label) ?? ""} ${(num(g.change) ?? 0) > 0 ? "+" : ""}${pct(g.change, 0)}`;
  const table = rows.map((g) => {
    const p = irrWords(g.project_irr);
    const e = rec(g.equity_irr);
    return [
      words(g),
      p.status === "unique" || p.status === "one_found" ? pct(rec(g.project_irr).real) : p.figure,
      num(g.project_irr_points) !== null ? fmt(num(g.project_irr_points) ?? 0, 1) : "–",
      num(g.published_points) !== null ? fmt(num(g.published_points) ?? 0, 1) : "–",
      num(g.npv_change_usd) !== null ? fmt(num(g.npv_change_usd) ?? 0, 0) : "–",
      num(g.dscr_min) !== null ? fmt(num(g.dscr_min) ?? 0, 2) : "no loan",
      num(e.real) !== null ? pct(e.real) : "no equity at risk",
    ];
  });
  return (
    <div className="block" data-testid="bank-g">
      <p className="answer">What breaks it: each stress on its own, on the stored design, with no re-dispatch.</p>
      {str(col.g_note) && <p className="note" data-testid="bank-g-note">{str(col.g_note)}</p>}
      <p className="note" title={str(published.source) ?? undefined}>
        The published points are CrossBoundary's ±25% case on another portfolio: a guide, not like for like.
      </p>
      <ScrollBox label="Stresses">
        <table className="t bank-t" data-testid="bank-g-table">
          <thead>
            <tr>
              <th>Stress</th>
              <th>Project IRR, real</th>
              <th className="n">Change, points</th>
              <th className="n">Published, points</th>
              <th className="n">
                <span className="nw">NPV at the WACC,</span>
                <br />
                <span className="nw">change (USD)</span>
              </th>
              <th className="n">Lowest DSCR</th>
              <th>Equity IRR, real</th>
            </tr>
          </thead>
          <tbody>
            {/* the stress and the two returns in words on two lines at most, at the widths set
               beside them */}
            {table.map((r, i) => (
              <tr key={i} title={str(rows[i].rule) ?? undefined}>
                {r.map((c, j) => (
                  <td key={j} className={j >= 2 && j <= 5 ? "n" : undefined}>
                    {j === 0 || j === 1 || j === 6 ? (
                      <span className="two" style={{ minWidth: j === 6 ? "10ch" : "20ch" }}>
                        {c}
                      </span>
                    ) : (
                      c
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <CsvLink
          name="g-stresses"
          text={csv(
            ["stress", "change", "project_irr_real", "project_irr_points", "published_points", "npv_change_usd", "dscr_min", "equity_irr_real"],
            rows.map((g) => [str(g.stress), num(g.change), num(rec(g.project_irr).real), num(g.project_irr_points), num(g.published_points), num(g.npv_change_usd), num(g.dscr_min), num(rec(g.equity_irr).real)]),
          )}
        />
      </ScrollBox>
    </div>
  );
}

function PartH({ data, col }: { data: Rec; col: Rec }) {
  const c = rec(data.country);
  const rules = list(c.rules);
  const h = rec(col.h_arrival_cover);
  const years = list(h.years);
  const notAssessed = Array.isArray(c.not_assessed) ? (c.not_assessed as unknown[]).map(String) : [];
  const art = rec(h.article);
  return (
    <div className="block" data-testid="bank-h">
      <p className="answer">
        The rules of the country{str(c.country) ? `, ${str(c.country)}` : ""}: how the tariff is set and reviewed, and what the grid's arrival pays.
      </p>
      <p data-testid="bank-h-cover">
        {str(h.status) === "computed"
          ? `Cover of the arrival compensation over the loan: lowest ${fmt(num(h.min_cover_sales) ?? NaN, 1)} on sales, ${fmt(num(h.min_cover_ebitda) ?? NaN, 1)} on EBITDA.`
          : "No loan to cover, so the arrival compensation's cover does not apply."}
        {str(h.small_loan_note) && ` ${str(h.small_loan_note)}.`}
        {h.applies === false && " The compensation rule is Mozambique's; this site is elsewhere."}
      </p>
      <ScrollBox label="The rules of the country">
        {rules.length > 0 && (
          <>
            <table className="t bank-t" data-testid="bank-h-rules">
              <thead>
                <tr>
                  <th>Topic</th>
                  <th>Rule</th>
                  <th>Source</th>
                </tr>
              </thead>
              <tbody>
                {rules.map((r, i) => (
                  <tr key={i}>
                    <td>{str(r.topic)}</td>
                    <td>{str(r.rule)}</td>
                    <td className="note">{linkSpans(str(r.source) ?? "")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <CsvLink name="h-rules" text={csv(["topic", "rule", "source"], rules.map((r) => [str(r.topic), str(r.rule), str(r.source)]))} />
          </>
        )}
        {years.length > 0 && (
          <>
            <table className="t bank-t" data-testid="bank-h-years">
              <thead>
                <tr>
                  <th className="n">Year</th>
                  <th className="n">Book value (USD)</th>
                  <th className="n">Loan (USD)</th>
                  <th className="n">Cover, sales</th>
                  <th className="n">Cover, EBITDA</th>
                </tr>
              </thead>
              <tbody>
                {years.map((y, i) => (
                  <tr key={i}>
                    <td className="n">{fmt(num(y.year) ?? 0, 0)}</td>
                    <td className="n">{fmt(num(y.book_value_usd) ?? 0, 0)}</td>
                    <td className="n">{fmt(num(y.debt_usd) ?? 0, 0)}</td>
                    <td className="n">{fmt(num(y.cover_sales) ?? NaN, 2)}</td>
                    <td className="n">{fmt(num(y.cover_ebitda) ?? NaN, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <CsvLink name="h-cover" text={csv(["year", "book_value_usd", "sales_usd", "ebitda_usd", "debt_usd", "cover_sales", "cover_ebitda"], years.map((y) => [y.year, y.book_value_usd, y.sales_usd, y.ebitda_usd, y.debt_usd, y.cover_sales, y.cover_ebitda]))} />
          </>
        )}
        {[str(h.reading), str(h.loan_basis), str(h.book_value_owner), str(art.citation)].filter(Boolean).map((t, i) => (
          <p key={i} className="note">
            {t}
          </p>
        ))}
        {notAssessed.length > 0 && (
          <p data-testid="bank-h-not-assessed">
            <b>What this page does not assess:</b> {notAssessed.join(", ")}.
          </p>
        )}
      </ScrollBox>
    </div>
  );
}

function PartYears({ col }: { col: Rec }) {
  const c = rec(col.c_operating);
  const rec5 = Array.isArray(c.recovery_by_year) ? (c.recovery_by_year as number[]) : [];
  const margin = Array.isArray(c.margin_by_year) ? (c.margin_by_year as number[]) : [];
  const arpu = Array.isArray(c.arpu_by_year) ? (c.arpu_by_year as number[]) : [];
  const cover = rec(rec(col.d_debt).cover);
  const dscr = Array.isArray(cover.dscr_by_year) ? (cover.dscr_by_year as (number | null)[]) : [];
  const de = Array.isArray(cover.debt_to_ebitda_by_year) ? (cover.debt_to_ebitda_by_year as (number | null)[]) : [];
  const x = rec5.map((_, i) => `year ${i + 1}`);
  return (
    <div className="block" data-testid="bank-years">
      {rec5.length > 0 && (
        <LineChart
          title="C by year: operating cost recovery (1.0 covers the running costs) and the operating margin"
          x={x}
          digits={2}
          series={[
            { label: "operating cost recovery", values: rec5, color: "--oi-blue" },
            { label: "operating margin", values: margin, color: "--oi-orange" },
          ]}
        />
      )}
      <ScrollBox label="By year">
        <table className="t bank-t" data-testid="bank-years-table">
          <thead>
            <tr>
              <th className="n">Year</th>
              <th className="n">Recovery</th>
              <th className="n">Margin</th>
              <th className="n">ARPU, USD a month</th>
              {cover.drawn === true && <th className="n">DSCR</th>}
              {cover.drawn === true && <th className="n">Debt/EBITDA</th>}
            </tr>
          </thead>
          <tbody>
            {rec5.map((r, i) => (
              <tr key={i}>
                <td className="n">{i + 1}</td>
                <td className="n">{fmt(r, 2)}</td>
                <td className="n">{pct(margin[i], 0)}</td>
                <td className="n">{fmt(arpu[i] ?? NaN, 2)}</td>
                {cover.drawn === true && <td className="n">{dscr[i + 1] !== null && dscr[i + 1] !== undefined ? fmt(dscr[i + 1] as number, 2) : "–"}</td>}
                {cover.drawn === true && <td className="n">{de[i + 1] !== null && de[i + 1] !== undefined ? fmt(de[i + 1] as number, 2) : "–"}</td>}
              </tr>
            ))}
          </tbody>
        </table>
        <CsvLink
          name="by-year"
          text={csv(
            ["year", "recovery", "margin", "arpu_usd_month", "dscr", "debt_to_ebitda"],
            rec5.map((r, i) => [i + 1, r, margin[i], arpu[i], dscr[i + 1] ?? null, de[i + 1] ?? null]),
          )}
        />
      </ScrollBox>
    </div>
  );
}

function PartSources({ data, col }: { data: Rec; col: Rec }) {
  const assumptions = Object.entries(rec(data.assumptions));
  const benches = Object.values(rec(data.benchmarks)).map(rec).filter((b) => str(b.label));
  const gaps = list(data.gaps);
  const rates = list(col.rates);
  const notes = Array.isArray(data.notes) ? (data.notes as unknown[]).map(String) : [];
  const carbon = rec(col.carbon);
  const name = (k: string) => k.replace(/_/g, " ");
  const placeholders = assumptions.filter(([, v]) => str(rec(v).tag) === "default").map(([k]) => name(k));
  return (
    <div className="block" data-testid="bank-sources">
      <p className="answer">What the figures rest on: each assumption, rate and benchmark with its source, and what no public source gives.</p>
      {placeholders.length > 0 && (
        <p className="note" data-testid="bank-placeholders">
          Placeholders (D), defaults with no source yet: {placeholders.join(", ")}. The formulas are in <MethodsLink />.
        </p>
      )}
      <ScrollBox label="Assumptions and sources">
        <h4>Not sourced: what the page assumes in their place</h4>
        <table className="t bank-t" data-testid="bank-gaps">
          <thead>
            <tr>
              <th>Not sourced</th>
              <th>Used instead</th>
            </tr>
          </thead>
          <tbody>
            {gaps.map((g, i) => (
              <tr key={i}>
                <td>{str(g.missing)}</td>
                <td>{str(g.used)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <CsvLink name="gaps" text={csv(["not_sourced", "used_instead"], gaps.map((g) => [str(g.missing), str(g.used)]))} />
        <h4>Rates</h4>
        <table className="t bank-t" data-testid="bank-rates">
          <thead>
            <tr>
              <th>Rate</th>
              <th className="n">Value</th>
              <th>
                <span className="nw">Currency,</span>
                <br />
                <span className="nw">basis</span>
              </th>
              <th className="n">
                <span className="nw">Real</span>
                <br />
                <span className="nw">equivalent</span>
              </th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            {rates.map((r, i) => (
              <tr key={i}>
                <td>{str(r.rate)}</td>
                <td className="n">{pct(r.value)}</td>
                <td>
                  {str(r.currency)}, {str(r.basis)}
                </td>
                <td className="n">{num(r.real_equivalent) !== null ? pct(r.real_equivalent) : str(r.basis) === "real" ? pct(r.value) : "–"}</td>
                <td className="note">{linkSpans(str(r.source) ?? "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <CsvLink name="rates" text={csv(["rate", "value", "currency", "basis", "nominal", "real_equivalent", "source"], rates.map((r) => [str(r.rate), num(r.value), str(r.currency), str(r.basis), num(r.nominal), num(r.real_equivalent), str(r.source)]))} />
        <h4>Benchmarks</h4>
        <table className="t bank-t" data-testid="bank-benchmarks">
          <thead>
            <tr>
              <th>Benchmark</th>
              <th className="n">Value</th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            {benches.map((b, i) => (
              <tr key={i}>
                <td>{str(b.label)}</td>
                <td className="n">
                  {benchmarkParts(b).fig}
                  {benchmarkParts(b).unit && <div className="note">{benchmarkParts(b).unit}</div>}
                </td>
                <td className="note">{linkSpans(str(b.source) ?? "")}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <CsvLink name="benchmarks" text={csv(["benchmark", "value", "low", "high", "unit", "tag", "source"], benches.map((b) => [str(b.label), num(b.value), num(b.low), num(b.high), str(b.unit), str(b.tag), str(b.source)]))} />
        <h4>Assumptions</h4>
        <table className="t bank-t" data-testid="bank-assumptions">
          <thead>
            <tr>
              <th>Assumption</th>
              <th>Value</th>
              <th>Tag</th>
              <th>Source</th>
            </tr>
          </thead>
          <tbody>
            {assumptions.map(([k, v]) => {
              const a = rec(v);
              return (
                <tr key={k}>
                  <td>{name(k)}</td>
                  <td>
                    {typeof a.value === "object" ? JSON.stringify(a.value) : String(a.value ?? "–")} {str(a.unit) ?? ""}
                  </td>
                  <td>{TAG_WORDS[str(a.tag) ?? ""] ?? str(a.tag)}</td>
                  <td className="note">{linkSpans((Array.isArray(a.sources) ? (a.sources as unknown[]).map(String) : []).join("; ") || "illustrative, not sourced")}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <CsvLink
          name="assumptions"
          text={csv(["assumption", "value", "unit", "tag", "sources"], assumptions.map(([k, v]) => [k, JSON.stringify(rec(v).value ?? null), str(rec(v).unit), str(rec(v).tag), (Array.isArray(rec(v).sources) ? (rec(v).sources as unknown[]).map(String) : []).join("; ")]))}
        />
        {str(carbon.note) && (
          <p className="note" data-testid="bank-carbon">
            Carbon credits, optional and in no figure here: about {usd(carbon.usd_per_connection_year, 2)} per connection a year; {str(carbon.note)}.
          </p>
        )}
        {notes.length > 0 && (
          <ul className="note">
            {notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        )}
      </ScrollBox>
    </div>
  );
}

/** A to E, one card each, from the answer and the column read. */
export function BankabilityCards({
  data,
  col,
  go,
  terms = {},
  setTerms = () => undefined,
  reset = () => undefined,
  gen = 0,
  whatIf = false,
  refused = null,
}: {
  data: Rec;
  col: Rec;
  go: PageProps["go"];
  terms?: Terms;
  setTerms?: (t: Terms) => void;
  reset?: () => void;
  gen?: number;
  whatIf?: boolean;
  refused?: string | null;
}) {
  const all = rec(data.benchmarks);
  const head = rec(data.headline);
  const notes = Array.isArray(data.notes) ? (data.notes as unknown[]).map(String) : [];
  return (
    <div className="bank-cards" data-testid="bank-cards">
      <CardA col={col} all={all} notes={notes} />
      <CardB col={col} all={all} head={head} go={go} />
      <CardC col={col} all={all} />
      <CardD col={col} all={all} terms={terms} setTerms={setTerms} reset={reset} gen={gen} whatIf={whatIf} refused={refused} />
      <CardE col={col} all={all} />
    </div>
  );
}

/** The first line: the investor's case before support, and what support it needs. */
export function bankAnswer(col: Rec): string | null {
  const a = rec(col.a_returns);
  const irr = irrWords(a.irr);
  const npv = num(a.npv_wacc_usd);
  const b = str(rec(col.b_support).summary);
  if (npv === null && !b) return null;
  const value = `the NPV at the WACC is ${npv !== null ? `USD ${fmt(npv, 0)}` : "not known"}`;
  const first =
    irr.status === "unique" || irr.status === "one_found"
      ? `Before any support, the project IRR is ${irr.figure}, and ${value}.`
      : irr.status === "not_unique"
        ? `Before any support, the project's ${irr.figure.split(":")[0].replace(/^IRR not unique/, "IRR is not unique")}, and ${value}.`
        : `Before any support, no rate brings the project's value to zero (no IRR), and ${value}.`;
  return b ? `${first} ${b}` : first;
}

export function BankabilityTab({ study, go, financeTab }: { study: Study; go: PageProps["go"]; financeTab: ReactNode }) {
  const [terms, setTerms] = useState<Terms>({});
  const [gen, setGen] = useState(0);
  const reset = () => {
    setTerms({});
    setGen((g) => g + 1);
  };
  // what a reader types is asked once they pause, so each keystroke is not a request
  const [asked, setAsked] = useState<Terms>({});
  useEffect(() => {
    const t = setTimeout(() => setAsked(terms), 500);
    return () => clearTimeout(t);
  }, [terms]);
  const running = study.status?.run.status === "running";
  // the run's own answer, read once (the server keeps it), and a what-if only while the reader has terms
  // set: a refusal keeps the run's own figures and says why in the route's words
  const trying = Object.keys(termsQuery(asked)).length > 0;
  const base = useBankability(running ? null : study.runId, {});
  const tried = useBankability(running || !trying ? null : study.runId, asked);
  const data = trying && tried.data ? tried.data : base.data;
  const error = base.error;
  const refused = trying ? tried.error : null;
  const [chosen, setChosen] = useState<Column>("affordable");
  const asRun = { id: "as-run", title: "Financing as run", body: <div className="block">{financeTab}</div> };
  if (!study.runId || running) {
    return (
      <>
        <p className="note">Bankability reads the finished run: it fills in when the run is done.</p>
        <Parts label="Parts of Bankability" parts={[asRun]} />
      </>
    );
  }
  if (error) {
    return (
      <>
        <Callout>Bankability could not be read just now: {error}</Callout>
        <Parts label="Parts of Bankability" parts={[asRun]} />
      </>
    );
  }
  if (!data) return <p className="note">Reading the run's bankability…</p>;
  if (str(data.status) !== "computed") {
    return (
      <>
        <p className="note" data-testid="bank-unavailable">
          {str(data.message) ?? "Bankability is not available for this run."}
        </p>
        <Parts label="Parts of Bankability" parts={[asRun]} />
      </>
    );
  }
  const cols = rec(data.columns);
  const cc = rec(cols.cost_covering);
  const ccOk = str(cc.status) === "computed";
  const which: Column = chosen === "cost_covering" && ccOk ? "cost_covering" : "affordable";
  const col = rec(cols[which]);
  const all = rec(data.benchmarks);
  const whatIf = trying && tried.data !== null;
  const tariffOf = (c: Rec) => (num(c.tariff_usd_kwh) !== null ? `, USD ${fmt(num(c.tariff_usd_kwh) ?? 0, 3)}/kWh` : "");
  const answer = bankAnswer(col);
  // which sizing the shown column's plant and cost come from, read from the investor's stored
  // affordability points
  const inv = summaryBlocks(study, "investor");
  const sizingLine = columnSizingLine(which, inv.affordable, inv.sized.blocks.block6_mgpy);
  const columns = (
    <div className="bank-columns" data-testid="bankability" data-column={which}>
      <span className="seg" role="group" aria-label="The tariff the figures are read at" data-testid="bank-columns">
        <button className={which === "affordable" ? "on" : ""} aria-pressed={which === "affordable"} onClick={() => setChosen("affordable")}>
          {`At ${AFFORDABLE}${tariffOf(rec(cols.affordable))}`}
        </button>
        <button
          className={which === "cost_covering" ? "on" : ""}
          aria-pressed={which === "cost_covering"}
          disabled={!ccOk}
          title={ccOk ? undefined : str(cc.message) ?? undefined}
          onClick={() => setChosen("cost_covering")}
        >
          {`At ${COST_COVERING}${ccOk ? tariffOf(cc) : ""}`}
        </button>
      </span>
      {sizingLine && (
        <p className="note" data-testid="bank-sizing">
          {sizingLine}
        </p>
      )}
      {!ccOk && str(cc.message) && (
        <span className="note" data-testid="bank-cc-why">
          {" "}
          {COST_COVERING[0].toUpperCase() + COST_COVERING.slice(1)}: {str(cc.message)}
        </span>
      )}
    </div>
  );
  const cards = (
    <div className="block">
      {answer && (
        <p className="answer" data-testid="bank-answer">
          {answer}
        </p>
      )}
      <p className="note" data-testid="bank-lens">
        Read on the investor's lens, the figures an owner and its lenders would see{study.lens === "planner" ? "; the planner's grant is in B" : ""}. How
        each figure is made is in <MethodsLink />.
      </p>
      <ScrollBox label="A to E">
        <BankabilityCards data={data} col={col} go={go} terms={terms} setTerms={setTerms} reset={reset} gen={gen} whatIf={whatIf} refused={refused} />
      </ScrollBox>
    </div>
  );
  // a fragment, so each part's block is the panel's own child and its box takes the height left
  return (
    <>
      {columns}
      {/* the Coming later line above the parts: each part ends in its scroll box */}
      <PlannedHere page="business" tab="bankability" tight />
      <Parts
        label="Parts of Bankability"
        parts={[
          { id: "a-to-e", title: "A to E", body: cards },
          { id: "sources-and-uses", title: "Sources and uses", body: <PartF col={col} /> },
          { id: "what-breaks-it", title: "What breaks it", body: <PartG col={col} all={all} /> },
          { id: "country", title: "Country rules", body: <PartH data={data} col={col} /> },
          { id: "by-year", title: "By year", body: <PartYears col={col} /> },
          { id: "sources", title: "Assumptions and sources", body: <PartSources data={data} col={col} /> },
          asRun,
        ]}
      />
    </>
  );
}
