import { useEffect, useMemo, useState, type ReactNode } from "react";
import { summaryPlantLines, summaryPlantShort } from "./grantPlant";
import type { PageProps } from "../App";
import { api, REPORT_WAIT_MS } from "../api";
import { fmt, fmtCount, sourceText, TagChip } from "../components/Num";
import { Planned } from "../components/Planned";
import { siteLayer } from "../map/MapView";
import { RwiMark } from "../components/RwiLicence";
import { wealthReadsIndex } from "../rwiCredit";
import { deskShare } from "../deskShare";
import { BEFORE_GRANT_SHORT, SHORTFALL_LABEL, SHORTFALL_LABEL_CAP } from "../grant";
import { pageHash } from "../route";
import { summaryEvidence } from "../summaryEvidence";
import type { Lens, Tag } from "../types";
import { useViews, viewQuery } from "../views";
import { at } from "./common";
import { fieldWords } from "./fieldPlanContent";
import { usePageMap } from "./maps";
import { LevelChip, riskWords } from "./Risks";
import {
  comparisonBasis, comparisonBasisBoth, finite, lensAnswers, ratePercent, sensitivityDrivers, summaryBlocks, summaryGrid,
  summaryLenses, summarySizing, topRisks, type LensAnswers,
} from "./summaryData";
import "./summary.css";

const SENSITIVITY_NAMES: Record<string, string> = {
  capex: "capital cost", opex: "running cost", demand: "electricity demand", tariff: "the tariff", connections: "connections",
  payment_rate: "payment rate", wacc: "cost of capital", cost_of_debt: "cost of borrowing",
  inflation_differential: "inflation differences", tax_rate: "tax rate", diesel_price: "diesel price",
};
const sensitivityName = (key: string) => SENSITIVITY_NAMES[key] ?? fieldWords(key);
const UNITS: Record<string, string> = { USD: "United States dollars", "USD/kWh": "United States dollars per kilowatt-hour", kWp: "Kilowatts of peak solar capacity", kW: "Kilowatts of power", kWh: "Kilowatt-hours of usable stored energy" };
const sizeSource = (s: ReturnType<typeof summarySizing>[number] | undefined) =>
  s?.source?.sources?.length ? fieldWords(sourceText(s.source) ?? "") : undefined;

// the two views side by side: the planner's and the investor's
const VIEW: Record<Lens, string> = { planner: "Planner", investor: "Investor" };
const MONEY: Record<Lens, string> = { planner: "public money", investor: "private capital" };
const RATE_HOVER: Record<Lens, string> = {
  planner: "the planner's view, discounted at the country's social rate",
  investor: "the investor's view, discounted at the developer's cost of capital (WACC)",
};

// Each cost-covering figure names its basis on screen: the verdict's tariff, or its "no price", is
// where price and uptake meet, uptake falling as the price rises; the card's is the price that
// covers the saved design's costs with its demand held. The verdict's label is set small inside the
// line, so the line stays one line at 1440.
const MEET = "Where price and uptake meet:";

const meets = (a: LensAnswers) => a.status === "fixed_point" && a.meetingTariff !== null;
/** The views whose verdict says a price, or that no price covers the cost. */
const verdictViews = (answers: LensAnswers[]) => answers.filter(a => meets(a) || a.neverMeets);

/** The verdict on both views, after its label: the tariff that covers the cost with public money
 * and with private capital, or that no price does, in one line at 1440 (Summary fits one screen).
 * A run that holds one lens says its one verdict. */
function verdictOf(answers: LensAnswers[], running: boolean): string {
  const usd = (a: LensAnswers) => `USD ${fmt(a.meetingTariff!, 3)}`;
  const said = verdictViews(answers);
  if (said.length === 2) {
    const [p, i] = said;
    if (meets(p) && meets(i)) return `${usd(p)}/kWh covers the cost with ${MONEY[p.lens]} and ${usd(i)} with ${MONEY[i.lens]}.`;
    if (!meets(p) && !meets(i)) return `no price covers the cost with ${MONEY[p.lens]} or ${MONEY[i.lens]}.`;
    return meets(p) ? `${usd(p)}/kWh covers the cost with ${MONEY[p.lens]}; with ${MONEY[i.lens]}, no price does.`
      : `no price covers the cost with ${MONEY[p.lens]}; with ${MONEY[i.lens]}, ${usd(i)}/kWh does.`;
  }
  if (said.length === 1) {
    const [a] = said;
    return meets(a) ? `${usd(a)}/kWh covers the cost with ${MONEY[a.lens]}.` : `no price covers the cost with ${MONEY[a.lens]}.`;
  }
  return running ? "The study is still running. Its verdict is not ready yet." : "A completed verdict is not available for this study.";
}

/** The card's basis, said under its figures, and why it can stand beside the verdict's "no price";
 * the tariff the saved design is sized at on each view goes on its hover. */
function costBasis(answers: LensAnswers[]): { text: string; hover?: string } {
  const above = verdictViews(answers).length ? " The line above lets uptake fall as the price rises." : "";
  const sized = answers.filter(a => a.designTariff !== null);
  const tariffs = [...new Set(sized.map(a => fmt(a.designTariff!, 3)))];
  const which = tariffs.length === 1 ? `USD ${tariffs[0]}/kWh`
    : sized.map(a => `USD ${fmt(a.designTariff!, 3)}/kWh on the ${a.lens} view`).join(" and ");
  return {
    text: `With demand held at the saved design.${above} This is not a prediction of who would connect at that price.`,
    hover: sized.length ? `The saved design is sized for the households and use at ${which}. This tariff covers its costs with that demand held.` : undefined,
  };
}

/** A card's figure on each view, side by side under the view's name. */
function Views({ answers, figure, label, testid }: {
  answers: LensAnswers[]; figure: (a: LensAnswers) => ReactNode; label?: (a: LensAnswers) => ReactNode; testid?: string;
}) {
  return <div className="summary-views" data-testid={testid}>
    {answers.map(a => <div key={a.lens}><span className="summary-view">{VIEW[a.lens]}{label?.(a)}</span>{figure(a)}</div>)}
  </div>;
}

/** The one chart comparing the two views: the support per connection, the headline, each bar
 * to the same scale and labelled with the rate its view discounts at. */
function SupportChart({ answers, figure }: { answers: LensAnswers[]; figure: (a: LensAnswers) => ReactNode }) {
  const top = Math.max(0, ...answers.map(a => a.support ?? 0));
  return <div className="summary-chart" data-testid="summary-support-chart" role="group" aria-label="The support per connection on each view">
    {answers.map(a => <div key={a.lens}>
      <span className="summary-view" title={RATE_HOVER[a.lens]}>{VIEW[a.lens]}{a.rate !== null && `, ${ratePercent(a.rate)}`}</span>
      <span className="summary-track" aria-hidden><span style={{ width: `${top > 0 && a.support !== null ? Math.max(0, a.support) / top * 100 : 0}%` }} /></span>
      <span className="summary-number">{figure(a)}</span>
    </div>)}
  </div>;
}

type Link = (page: Parameters<typeof pageHash>[0], tab: string, text: ReactNode) => ReactNode;

/** The system on one view in one sentence, solar first, with the battery and the generator:
 * "120.9 kWp of solar, with a 209 kWh battery and a 7.2 kW generator." The year the sizes stand for
 * sits beside the view's name, and the sizing it is from on its hover: the card has no line to
 * spare at 1440. */
function SystemSentence({ a, link }: { a: LensAnswers; link: Link }) {
  const [first, ...rest] = a.sizes;
  if (!first) return <p>No completed system sizes are available.</p>;
  return <>
    <span className="summary-number">{link("supply", "sizes", <Amount value={first.value} unit={first.unit} tag={first.source?.tag ?? null} source={sizeSource(first)} />)}</span>
    <p data-testid={`summary-system-${a.lens}`}>{first.article === "of" ? `of ${first.label}` : first.label}
      {rest.map((s, i) => <span key={s.label}>{i === 0 ? ", with " : i === rest.length - 1 ? " and " : ", "}
        {s.article === "a" && "a "}<Amount value={s.value} unit={s.unit} tag={s.source?.tag ?? null} source={sizeSource(s)} />{" "}{s.article === "of" ? `of ${s.label}` : s.label}</span>)}
.</p>
  </>;
}

/** The grant's plant on one view, in one line under its system; The two sentences on hover. */
function PlantShort({ a }: { a: LensAnswers }) {
  const p = summaryPlantShort({ lens: a.lens, aff: a.blocks.affordable, shown: a.blocks.supply, detailed: a.blocks.sized.swapped });
  return p ? <p className="summary-plant" data-testid={`summary-plant-${a.lens}`} title={p.why}>{p.text}</p> : null;
}

/** The sizing behind one view's sizes and the year they stand for, after the view's name:
 * ", the detailed sizing, from year 6" (every size names the sizing that made
 * it, in the lexicon's words). */
function SizesYearLabel({ a }: { a: LensAnswers }) {
  const sizing = a.blocks.sized.swapped ? "the detailed sizing" : "the quick sizing";
  return <>, <span data-testid={`summary-sizing-${a.lens}`} title={a.year ? `The sizes ${a.year.words}, from ${sizing}` : `The sizes are ${sizing}'s`}>{sizing}{a.year ? `, ${a.year.brief}` : ""}</span></>;
}

function Pending({ id, children }: { id: string; children: string }) {
  return <Planned box={{ id, page: "summary", tabs: [], milestone: "Summary", text: children }} />;
}

function Amount({ value, unit = "", count = false, tag = "default", source }: {
  value: number | null; unit?: string; count?: boolean; tag?: Tag | null; source?: string | null;
}) {
  if (value === null) return <span className="muted">Not available</span>;
  return <span>{count ? fmtCount(value) : fmt(value)}{unit && <> <small title={UNITS[unit]}>{unit}</small></>}{" "}
    <TagChip tag={tag} source={source} hover={tag === "default" && !source ? "Not yet sourced: this modelled result depends on assumed inputs. Review Assumptions for the available sources." : undefined} />
  </span>;
}

export function SummaryPage({ study, bundle, setMap }: PageProps) {
  // the study's outline on the map (Summary drew an empty map)
  const outline = useMemo(() => siteLayer(study.site?.geometry ?? null), [study.site]);
  usePageMap(setMap, outline, outline.length ? "The study's outline: the area every figure on this page covers." : null);
  const blocks = summaryBlocks(study);
  const answers = summaryLenses(study).map(l => lensAnswers(study, l));
  const both = answers.length > 1;
  const { risks, fieldPlan } = summaryEvidence(study);
  const [desk, setDesk] = useState<{ key: string; desk: number; total: number } | null>(null);
  const [downloading, setDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const view = viewQuery(useViews());
  const key = `${study.runId}/${study.lens}`;
  useEffect(() => {
    if (!study.runId) return;
    let live = true;
    void deskShare(study.runId, study.lens).then(d => live && setDesk({ key, ...d })).catch(() => undefined);
    return () => { live = false; };
  }, [study.runId, study.lens, key]);
  useEffect(() => setDownloadError(null), [key]);

  const link: Link = (page, tab, text) =>
    <a href={pageHash(page, tab, study.runId)}>{text}</a>;
  if (!study.runId) return <div className="summary-page">
    <h2>A study brings the answer together here.</h2>
    <p>Open a saved study to see its verdict, system, costs and remaining checks.</p>
    {link("home", "studies", "Choose a study")}
  </div>;

  // the affordable tariff the connections are counted at, said once where both views share it
  const tariffs = [...new Set(answers.flatMap(a => a.tariff === null ? [] : [fmt(a.tariff, 3)]))];
  // the grant per connection heads, the tariff shortfall beside it; a study stored before the grant
  // headline shows the shortfall under its label, and the line above the verdict says so, the page
  // fitting one screen at 1440 x 900
  const perConn = answers[0].perConn;
  const shortfalls = answers.filter(a => a.perConn.shortfall !== null);
  // the grant's plant against the system shown, each view's own
  const plantLines = summaryPlantLines(answers.map(a => ({ lens: a.lens, aff: a.blocks.affordable, shown: a.blocks.supply, detailed: a.blocks.sized.swapped })));
  const verdict = verdictOf(answers, study.status?.run.status === "running");
  const grid = summaryGrid(blocks.business);
  const grids = answers.map(a => summaryGrid(a.blocks.business));
  const basis = both ? comparisonBasisBoth(answers) : comparisonBasis(blocks.business, study.lens);
  const riskRows = topRisks(risks?.rows ?? []);
  const referrals = risks?.rows.filter(r => ["field", "review", "not_assessed"].includes(r.level)).length ?? 0;
  const drivers = sensitivityDrivers(fieldPlan?.items ?? []);
  const sizingCase = at(answers[0].blocks.supply, "bundle") as string | undefined;
  // a view whose detailed sizing has not landed shows the first estimate, and says so
  const preliminary = answers.filter(a => a.sizes.length > 0 && !a.blocks.sized.swapped);
  const download = async () => {
    if (downloading || !study.runId) return;
    setDownloading(true);
    setDownloadError(null);
    try {
      const blob = await api.report(study.runId, "pdf", study.lens, true, undefined, view);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `study-${study.runId}-${study.lens}.pdf`;
      a.click();
      window.setTimeout(() => URL.revokeObjectURL(url), REPORT_WAIT_MS);
    } catch {
      setDownloadError("The PDF could not be prepared. Please try the download again.");
    } finally {
      setDownloading(false);
    }
  };

  // C8: after a site change waiting for Run, the figures stay, greyed, under one line that says so,
  // and Run is the strongest button (summary.css)
  const siteChanged = (study.pending ?? []).some(c => c.page === "site" || c.page === "community");
  return <div className={`summary-page${siteChanged ? " stale" : ""}`} data-testid="summary">
    <header className="summary-verdict" data-tour="summary">
      <p className="summary-context">{both ? "Planner and investor views" : `${VIEW[answers[0].lens]} view`} · Selected demand case: {bundle}
        {" "}· Saved system case: {sizingCase ?? "not recorded"}{perConn.beforeGrant && ` · ${BEFORE_GRANT_SHORT}`}</p>
      <h2 data-testid="summary-verdict">{verdictViews(answers).length > 0 && <><span className="summary-basis">{MEET}</span>{" "}</>}{verdict}</h2>
      {/* the stale line takes the guidance's place, so the page keeps its one screen */}
      {siteChanged
        ? <p className="summary-stale" role="status" data-testid="summary-stale">The site has changed since this run: these figures are from before the change. Press Run at the top to update them.</p>
        : <p>Read these estimates with the checks below before committing funds. Change inputs in Assumptions, then use Run at the top.</p>}
    </header>

    {/* The three questions in plain English: the connections, the support and the cost-covering
       tariff; the system's stays */}
    <div className="summary-answers" aria-label="Four answers">
      <article>
        <h3>How many households connect at an affordable price?</h3>
        <Views answers={answers} testid="summary-connections" figure={a => <span className="summary-number">{link("demand", "who-connects", <Amount value={a.connections} count />)}</span>} />
        <p>Connections in year 5{tariffs.length === 1 ? <>, at USD {tariffs[0]}/kWh</> : tariffs.length > 1 && <>, at USD {answers.map(a => a.tariff === null ? "" : `${fmt(a.tariff, 3)}/kWh (${a.lens})`).filter(Boolean).join(" and ")}</>}. Households, businesses and public facilities.</p>
      </article>
      <article>
        <h3>What support is needed if households pay what they can afford?</h3>
        <SupportChart answers={answers} figure={a => link("business", "the-verdict", <Amount value={a.support} unit="USD" />)} />
        {/* which plant the grant is costed on: a few words on the card, each view's two sentences
           on the hover, as Summary has no line to spare at 1440 */}
        <p title={plantLines ?? undefined} data-testid={plantLines ? "summary-grant-plant" : undefined}>{perConn.beforeGrant ? `${SHORTFALL_LABEL_CAP}, per year-5 connection.`
          : `Grant per connection${plantLines ? ", on the plant sized at the affordable tariff" : ""}${shortfalls.length ? `; ${SHORTFALL_LABEL}: USD ${shortfalls.map(a => `${fmt(a.perConn.shortfall!, 0)}${both ? ` (${a.lens})` : ""}`).join(", ")}` : ""}.`} {wealthReadsIndex(study.blocks) && <RwiMark />}</p>
      </article>
      <article>
        <h3>What tariff would cover all costs?</h3>
        <Views answers={answers} testid="summary-cost-tariff" figure={a => <span className="summary-number">{link("business", "tariff-and-uptake", <Amount value={a.costTariff} unit="USD/kWh" />)}</span>} />
        <p data-testid="summary-cost-basis" title={costBasis(answers).hover}>{costBasis(answers).text}
          {answers.some(a => !a.converged) && ` The solve did not converge${both ? ` on the ${answers.filter(a => !a.converged).map(a => a.lens).join(" and ")} view` : ""}; this is its last estimate.`}</p>
      </article>
      <article className="summary-system">
        <h3>What system supplies the power?</h3>
        {/* solar first, with the battery and the generator, and the year the sizes stand for
           , on each view side by side */}
        <Views answers={answers} testid="summary-system" label={a => <SizesYearLabel a={a} />} figure={a => <>
          <SystemSentence a={a} link={link} />
          {/* the grant's plant beside these sizes, one line a view */}
          <PlantShort a={a} />
        </>} />
        {preliminary.length > 0 && <p>Preliminary sizing{both && preliminary.length < answers.length ? ` on the ${preliminary.map(a => a.lens).join(" and ")} view` : ""}.</p>}
      </article>
    </div>

    <div className="summary-pending">
    <Pending id="summary-comparisons">Not available yet: lower and upper complete system cases, and comparisons at local, district, province and country levels over named reference sets.</Pending>
    </div>

    <div className="summary-details">
      <section className="summary-card" aria-labelledby="summary-alternatives">
        {/* each view's name and rate head its column on the title's line: the card has no line to
            spare at 1440; the table's own head says the same to a screen reader */}
        <div className="summary-card-head">
          <h3 id="summary-alternatives">How do the alternatives compare?</h3>
          {both && answers.map(a => <span key={a.lens} aria-hidden title={RATE_HOVER[a.lens]}>{VIEW[a.lens]}{a.rate !== null && `, ${ratePercent(a.rate)}`}</span>)}
        </div>
        <p data-testid="summary-alternatives-basis" title={basis.hover}>{basis.text}</p>
        <table className="summary-comparison">
          {both && <thead className="sr-only"><tr><th scope="col">Option</th>{answers.map(a => <th key={a.lens} scope="col">{VIEW[a.lens]}{a.rate !== null && `, ${ratePercent(a.rate)}`}</th>)}</tr></thead>}
          <tbody>
            <tr><th scope="row">This study's mini-grid</th>{answers.map(a => <td key={a.lens}>{link("business", "the-verdict", <Amount value={finite(a.blocks.business, "grid_comparison", "options", "minigrid", "per_connection_usd")} unit="USD" />)}</td>)}</tr>
            <tr><th scope="row">Grid extension{grid && <small>{grid.key === "gridfinder" ? "Predicted line" : grid.key === "hv_corridor" ? "High-voltage corridor" : "Mapped grid"}{finite(grid, "km") !== null && `, ${fmt(finite(grid, "km")!, 1)} km from site`}</small>}</th>{answers.map((a, i) => <td key={a.lens}>{link("business", "the-verdict", <Amount value={finite(grids[i], "grid_per_connection_usd")} unit="USD" />)}</td>)}</tr>
            <tr><th scope="row">Solar home system<small>Per household; proxy kit, service unconfirmed</small></th>{answers.map(a => <td key={a.lens}>{link("business", "the-verdict", <Amount value={finite(a.blocks.business, "grid_comparison", "options", "shs", "per_household_usd")} unit="USD" />)}</td>)}</tr>
          </tbody>
        </table>
        {link("business", "the-verdict", "Compare the options and their service →")}
      </section>

      <section className="summary-card" aria-labelledby="summary-risks">
        <h3 id="summary-risks">The three biggest assessed risks</h3>
        {risks ? <>
          <p>Highest assessed severity first; ties keep the register’s order.</p>
          <ol className="summary-risk-list">{riskRows.map(r => <li key={r.id}>
            <LevelChip level={r.level} /> {link("risks", "the-register", riskWords(r.item))}
            <TagChip tag={(["measured", "proxy", "default", "user", "reference"].includes(r.value_tag ?? "") ? r.value_tag : null) as Tag | null} hover={riskWords(r.evidence)} />
          </li>)}</ol>
          {!riskRows.length && <p>No high, medium or low risk is assessed in this register.</p>}
          {referrals > 0 && <p>{referrals} other items need field checks, review or assessment; they are not ranked as low risk.</p>}
        </> : <Pending id="summary-risks-pending">The three assessed risks and their evidence will appear here when saved risk results are available. No risk ranking is available on this visit.</Pending>}
        {link("risks", "the-register", "Read the risk register →")}
      </section>
    </div>

    <section className="summary-confidence" aria-labelledby="summary-confidence">
      <h3 id="summary-confidence">How sure is this?</h3>
      <p>{desk?.key === key ? <>{desk.desk} of {desk.total} listed inputs are desk based (assumptions, proxies or references).</> : "The count of desk-based inputs is not available yet."}
        {" "}This is a pre-feasibility estimate, not a measured probability of success. {link("settings", "assumptions", "Review the inputs")}.</p>
      {drivers.length ? <p>Most sensitive to {drivers.map(sensitivityName).join(", ")}, in the field plan’s existing order of checks. These priorities mix financial measures. {link("fieldplan", "what-to-check-in-order", "See what to check first →")}</p>
        : <Pending id="summary-sensitivity">The most sensitive inputs will appear here when saved field-plan rankings are available. No drivers are inferred.</Pending>}
    </section>

    {/* Next page, at the panel's foot, is the strongest button: the PDF is a plain button, and the
       field plan is reached from "See what to check first" above */}
    <div className="summary-actions">
      <button className="btn" disabled={downloading} onClick={() => void download()} data-testid="summary-download">
        {downloading ? "Preparing the PDF…" : `Download the study (PDF, ${study.lens} view)`}
      </button>
      <span role="status">{downloading && "Preparing the saved study for download."}</span>
      {downloadError && <p role="alert">{downloadError}</p>}
    </div>
  </div>;
}
