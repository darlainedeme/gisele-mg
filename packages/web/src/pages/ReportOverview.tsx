import type { Study } from "../study";
import type { Lens, Value } from "../types";
import { fmt, fmtCount, fmtGrouped, TagChip, sourceText } from "../components/Num";
import { CASE_LABEL, REPORT_CASES, reportCase, reportDemand, reportHeadline } from "../reportSummary";
import { readerText } from "../readerMode";
import { BEFORE_GRANT_SHORT, GRANT_LABEL, SHORTFALL_LABEL, SHORTFALL_LABEL_CAP } from "../grant";

function DemandValue({ value, share = false }: { value: Value<number> | null; share?: boolean }) {
  if (!value) return <span className="muted">Not supplied</span>;
  const source = sourceText(value);
  return <>{share ? `${fmt(Number(value.value) * 100, 1)}%` : fmt(Number(value.value), 0)} <TagChip tag={value.tag} source={source ? readerText(source) : null} /></>;
}

export function ReportOverview({ study, lens, viewedCase }: { study: Study; lens: Lens; viewedCase: string }) {
  const savedCase = reportCase(study.status?.run.params);
  const current = study.lensView(lens);
  // The previous run can remain in memory while a new one starts. Never label it as this run.
  const fresh = (block: "block3" | "affordability") => current.blockRun[block] === study.runId;
  const h = reportHeadline(fresh("affordability") ? current.unswapped.affordability : null);
  const demand = fresh("block3") ? current.blocks.block3 : null;
  const title = study.site?.site.name || "This site";
  return <section className="report-overview" aria-label="Executive summary">
    <p className="report-kicker">Single-site pre-feasibility study</p>
    <h2>{title}</h2>
    <p className="answer" data-testid="report-headline">
      {h.grant === null && h.shortfall === null ? "The affordable-tariff result is not supplied for this run yet."
        : h.beforeGrant ? `${SHORTFALL_LABEL_CAP}: USD ${fmtGrouped(h.shortfall ?? 0)} per connection at the affordable tariff. ${BEFORE_GRANT_SHORT}`
          : h.grant === null ? `${GRANT_LABEL}: not reachable at the affordable tariff.`
            : `${GRANT_LABEL}: USD ${fmtGrouped(h.grant)} in present value at the affordable tariff.`}
      {!h.beforeGrant && h.shortfall !== null && ` Beside it, ${SHORTFALL_LABEL}: USD ${fmtGrouped(h.shortfall)} per connection.`}
    </p>
    <dl className="report-facts">
      <div><dt>Affordable tariff</dt><dd>{h.tariff === null ? "Not supplied" : `${h.tariff.toFixed(4)} USD/kWh`}</dd></div>
      <div><dt>Connections, year 5</dt><dd>{h.connections === null ? "Not supplied" : fmtCount(h.connections)}</dd></div>
      <div><dt>Report scenario</dt><dd>{savedCase ? CASE_LABEL[savedCase] : "Not recorded"}</dd></div>
    </dl>
    <p className="muted">{lens === "planner" ? "Planner" : "Investor"} lens. The report follows the saved design scenario.
      {savedCase && viewedCase !== savedCase && ` The app is viewing ${viewedCase} demand; that view does not change the saved design.`}
      {" "}The affordable-tariff figures use the run's quick sizing; the document identifies the sizing behind each result.</p>
    <h3>Low, central and high</h3>
    <p className="muted">Demand estimates at the saved offer, shown together. These are named scenarios, not uncertainty bounds or three fully sized designs.</p>
    <table className="t report-scenarios" data-testid="report-scenarios">
      <thead><tr><th scope="col">Demand at the offer</th>{REPORT_CASES.map(name => <th scope="col" key={name}>{CASE_LABEL[name]}{savedCase === name && <small>Report scenario</small>}</th>)}</tr></thead>
      <tbody>{[
        ["Connected households", "connections", false],
        ["Share connecting", "share", true],
        ["kWh / connection / month", "consumption", false],
      ].map(([label, metric, share]) => <tr key={String(metric)}><th scope="row">{label}</th>{REPORT_CASES.map(name => <td key={name}><DemandValue value={reportDemand(demand, name)[metric as "connections" | "share" | "consumption"]} share={Boolean(share)} /></td>)}</tr>)}</tbody>
    </table>
  </section>;
}

export function ReportComparisonsNote() {
  return <div className="planned report-placeholder"><b>Comparisons.</b> Where this place sits among its district's, province's and country's settlements is in the report's Site and context, from the stored ranks. The low and high cases sized end to end come in a later version of the tool: the report shows the cases the run stores.</div>;
}
