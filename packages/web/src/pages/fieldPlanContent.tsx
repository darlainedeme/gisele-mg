import type { ReactNode } from "react";
import { apiUrl } from "../api";
import { toCsv, type ChartData } from "../charts/frame";
import { fmt, TagChip } from "../components/Num";
import { Planned } from "../components/Planned";
import { Block, ScrollBox } from "../components/ui";
import type { Values } from "../narrative";
import { readerTracked, tracked } from "../readerMode";
import type { FieldPlan, SwingBasis, SwingMeasure } from "../types";

/** API prose uses the same public vocabulary even with working notes enabled. */
export function fieldWords(text: string): string {
  return readerTracked(tracked(text.replace(/\bblock(\d+)\b/g, "block $1")), true).text
    .replace(
      /^([\d.e+-]+) points at ([\d.e+-]+)% confidence, finite-population corrected against ([\d,]+) households\.?$/i,
      "The number of interviews accounts for the $3 households in this section. The survey aims to estimate the share that would connect to within $1 percentage points, with $2% confidence.",
    )
    .replace(/catalogue\.<line>/g, "the matching price line")
    .replace(/\bnot_assessed\b/g, "not assessed")
    .replace(/\bdefaults?\b/gi, "assumptions")
    .replace(/mobile-money agents/gi, "mobile-money providers")
    .replace(/_/g, " ");
}

const DESK_LABELS: Record<string, string> = {
  wacc: "Cost of capital", cost_of_debt: "Cost of borrowing", inflation_differential: "Difference in inflation rates",
  tax_rate: "Tax rate", equity_share: "Equity share", debt_tenor: "Loan term", discount_rate: "Discount rate",
};
export const deskLabel = (parameter: string) => DESK_LABELS[parameter] ?? fieldWords(parameter);

/** Desk rows have a swing but no width or score. Do not invent a field-priority score. */
export function rankedDesk(rows: FieldPlan["desk_only"]): FieldPlan["desk_only"] {
  return [...rows].sort((a, b) => Math.abs(b.swing_usd) - Math.abs(a.swing_usd));
}

export function fieldHref(runId: string, path: string, q: Record<string, string> = {}): string {
  const qs = new URLSearchParams(q).toString();
  return apiUrl(`/api/runs/${runId}/fieldplan/${path}${qs ? `?${qs}` : ""}`);
}

export function SwingBar({ score, max }: { score: number | null; max: number }) {
  if (score === null || !Number.isFinite(score)) return <span className="muted">no number</span>;
  const percent = max > 0 ? Math.max(0, Math.min(100, score / max * 100)) : 0;
  const label = `Priority score ${fmt(score, 2)}, ${fmt(percent, 0)}% of the largest field score`;
  return <span className="swing" role="img" aria-label={label} title={label}><i style={{ width: `${percent}%` }} /></span>;
}

export function FieldPending({ id, children }: { id: string; children: string }) {
  return <Planned box={{ id, page: "fieldplan", tabs: [], milestone: "Field plan", text: children }} />;
}

// the shares a swing is multiplied by, by check: the network walk's by the network and connections'
// share of the capital cost, the business survey's by productive use's share of the year's demand
const MULTIPLIER: Record<string, string> = {
  network_walk: "the network and connections' share of the capital cost",
  business_survey: "productive use's share of the year's demand",
};

const measureName = (m: SwingMeasure) =>
  m.outcome === "capital gap" ? "the capital gap per connection" : m.outcome === "net present value" ? "the net present value per connection" : fieldWords(m.outcome);

/** Which measure a swing is, in one line: the capital gap or the net present value per connection
 * across the input's range, whichever it moves more, and the share it is multiplied by where the
 * check has one; null where the plan names none or the swing is not tested. */
export function basisWords(b: SwingBasis | undefined, id: string | null, swing: number | null): string | null {
  if (!b || swing === null || swing === 0) return null;
  if (b.status !== "identified" || !b.measures.length) return "its measure is not identified: the study did not record both ends of the input's range";
  const what = b.measures.length > 1 ? `${measureName(b.measures[0])}, and equally ${measureName(b.measures[1])},` : measureName(b.measures[0]);
  const m = b.multiplier?.value;
  const times = typeof m === "number" ? `, times ${(id && MULTIPLIER[id]) ?? "a share"} (${fmt(m * 100, 0)}%)` : "";
  return `its swing is ${what} across the input's range${times}`;
}

/** How each measure is counted, for the line's hover: the route's own words for its time basis
 * and its connections. */
export function basisDetail(b: SwingBasis | undefined): string | undefined {
  if (!b?.measures.length) return undefined;
  return b.measures
    .map((m) => {
      const n = m.denominator.value;
      const name = measureName(m);
      const over = n !== null ? `${fmt(n, 0)} ${m.denominator.unit} (${m.denominator.basis})` : m.denominator.basis;
      return fieldWords(`${name[0].toUpperCase()}${name.slice(1)}: ${m.time_basis}, over ${over}.`);
    })
    .join(" ");
}

function BasisLine({ b, id, swing }: { b: SwingBasis | undefined; id: string | null; swing: number | null }) {
  const words = basisWords(b, id, swing);
  if (!words) return null;
  return (
    <p className="muted" data-testid="swing-basis" title={basisDetail(b)}>
      Why it ranks here: {words}.
    </p>
  );
}

const outcomes = (b: SwingBasis | undefined) => (b?.measures ?? []).map((m) => m.outcome).join(" and ");

export function checksData(plan: FieldPlan): ChartData {
  return {
    name: "field-plan-checks",
    header: ["List", "Rank", "Check", "Reported swing (USD/connection)", "Relative range width", "Priority score", "Range basis", "Required", "Included", "Method", "What it informs", "Return file", "Swing measure", "Swing multiplier"],
    rows: [
      ...rankedDesk(plan.desk_only).map((d, i) => {
        const b = plan.swing_bases?.desk_only[d.parameter];
        return ["Desk", i + 1, deskLabel(d.parameter), d.swing_usd, null, null, fieldWords(d.range), "", "", fieldWords(d.why), "", "", outcomes(b), b?.multiplier?.value ?? null];
      }),
      ...plan.items.map(i => {
        const b = plan.swing_bases?.items[i.id];
        return ["Field", i.rank, fieldWords(i.title), i.swing_usd, i.width, i.score, fieldWords(i.width_basis ?? ""), i.prerequisite ? "yes" : "no", i.dropped ? "no" : "yes", fieldWords(i.method), fieldWords(i.sets), fieldWords(i.returns_to), outcomes(b), b?.multiplier?.value ?? null];
      }),
    ],
  };
}

/** The checklist's provisional label for zero while the sensitivity basis is being reviewed. */
function swingLabel(swing: number | null): string {
  if (swing === 0) return "not tested in this run";
  return swing === null ? "not supplied" : `${fmt(swing, 2)} USD/connection`;
}

export function CheckLists({ plan }: { plan: FieldPlan }) {
  const max = Math.max(0, ...plan.items.map(i => i.score ?? 0));
  return <>
    <p className="note field-explanation">
      Swing is the reported change in the financial result across an input range, labelled USD per connection by the study.
      The blue bar shows the field priority score: the swing, which already spans each input's range, compared with the largest field score. The range width is shown for information.
      Required checks come first. A missing score does not mean a check is unimportant.
      {plan.swing_bases
        ? "Reported swings mix capital-gap and investment-value sensitivities; each check names its measure, and how it is counted is on hover."
        : "Reported swings mix capital-gap and investment-value sensitivities; comparable measures are still pending."}
      {" "}<a download="field-plan-checks.csv" href={`data:text/csv;charset=utf-8,${encodeURIComponent(toCsv(checksData(plan)))}`}>Download checks (CSV)</a>
    </p>
    <ScrollBox label="Desk and field checks">
      <div className="field-check-columns">
        <section aria-labelledby="desk-checks-title">
          <h2 id="desk-checks-title">At the desk</h2>
          <p className="note">Largest reported swing first. These finance and tax assumptions need documentary checks.</p>
          {plan.desk_only.length ? <ol className="field-checks" data-testid="desk-checks">
            {rankedDesk(plan.desk_only).map(d => <li key={d.parameter}>
              <h3>{deskLabel(d.parameter)}</h3>
              <p className="field-metric">Reported swing: {swingLabel(d.swing_usd)}</p>
              <BasisLine b={plan.swing_bases?.desk_only[d.parameter]} id={null} swing={d.swing_usd} />
              <p>Range: {fieldWords(d.range) || "not supplied"}.</p><p>{fieldWords(d.why)}</p>
            </li>)}
          </ol> : <p>No desk checks were returned for this study.</p>}
        </section>
        <section aria-labelledby="field-checks-title">
          <h2 id="field-checks-title">In the field</h2>
          <p className="note">Required checks, then the study's priority order. Each item says what to ask and where its answers belong.</p>
          {plan.items.length ? <ol className="field-checks" data-testid="field-checks">
            {plan.items.map(i => <li key={i.id} value={i.rank} className={i.dropped ? "dropped" : ""}>
              <h3>{fieldWords(i.title)}</h3>
              <span className="chip">{i.prerequisite ? "Required" : i.dropped ? "Not scheduled" : "Included"}</span>
              <p>{fieldWords(i.method)}</p>
              <p className="field-metric">Reported swing: {swingLabel(i.swing_usd)}
                {i.width !== null && <> · Range width: <span title={fieldWords(i.width_basis ?? "")}>{fmt(i.width * 100, 1)}%</span></>}
              </p>
              {i.width_basis && <p className="muted">Range basis: {fieldWords(i.width_basis)}</p>}
              <BasisLine b={plan.swing_bases?.items[i.id]} id={i.id} swing={i.swing_usd} />
              {i.swing_usd !== 0 && <SwingBar score={i.score} max={max} />}
              <p><b>Informs:</b> {fieldWords(i.sets)}.</p>
              <p><b>Return:</b> {fieldWords(i.returns_to)}.</p>
            </li>)}
          </ol> : <p>No field checks were returned for this study.</p>}
        </section>
      </div>
      <FieldPending id="field-score-basis">Comparable swings on one financial measure will appear here. The current scores mix capital-gap and investment-value sensitivities; they are not a forecast saving from a visit.</FieldPending>
      <FieldPending id="field-saved-plan">A plan saved with the study, with changes to checks and visit options collected by the Run button, is not available yet. The plan shown uses the current service's planning assumptions.</FieldPending>
    </ScrollBox>
  </>;
}

export function coverage(sample: number, households: number): string {
  return households > 0 ? `${fmt(sample / households * 100, 1)}% of households` : "no household count to compare";
}

export function HouseholdSample({ plan, hasSections }: { plan: FieldPlan; hasSections: boolean }) {
  const households = plan.samples.reduce((n, s) => n + s.households, 0);
  const { precision, confidence, floor } = plan.parameters;
  return <>
    {households > 0 && <p className="note">The sample covers {coverage(plan.sample_total, households)} in the returned sections.</p>}
    {hasSections && <p className="note">Hover a survey section on the map for its household count and interviews.</p>}
    {(precision || confidence || floor) && <p className="note">Sampling targets <TagChip tag={precision?.tag ?? confidence?.tag ?? floor?.tag ?? null} /> are adjusted for each section's household count. Published validation is not yet sourced.</p>}
    {!hasSections && <FieldPending id="field-sections">Survey boundaries will appear on the map when they are available for this study.</FieldPending>}
    <ScrollBox label="Household sample by section">
      {plan.samples.length ? <ul className="field-samples" data-testid="household-sections">
        {plan.samples.map(s => <li key={s.section}>
          <h3>Section {s.section + 1}</h3>
          <p><b>{s.sample} interviews</b> from {s.households} households ({coverage(s.sample, s.households)}).</p>
          <p className="muted">{fieldWords(s.rule)}</p>
        </li>)}
      </ul> : <p>No household sample was returned for this study.</p>}
    </ScrollBox>
  </>;
}

const FORMS = [
  { id: "household", title: "Household survey", text: "Ask about energy use, appliances, spending and willingness to connect at the offered price. Keep hypothetical price questions separate from a real expression of interest." },
  { id: "business", title: "Business survey", text: "Record the activity, equipment, working hours and fuel spending of existing businesses, and discuss demand with potential operators." },
  { id: "key_informant", title: "Key informants", text: "Guide discussions about land, acceptance, permits, grid plans and who would operate the system. Record the answers and who supplied them." },
  { id: "prices", title: "Price sheet", text: "Collect local equipment, labour, fuel and transport prices with their units and supplier, to check the study's cost assumptions." },
];

const interviewList = new Intl.ListFormat("en", { style: "long", type: "conjunction" });

export function fieldNarrativeValues(plan: FieldPlan, tab: string, hasSections: boolean): Values {
  const number = (x: unknown) => typeof x === "number" && Number.isFinite(x) ? x : null;
  if (tab === "what-to-check-in-order") {
    const largest = plan.items.find((item) => !item.prerequisite && item.swing_usd !== 0 && number(item.swing_usd) !== null);
    return {
      desk_check_count: fmt(plan.desk_only.length, 0),
      field_check_count: fmt(plan.items.length, 0),
      largest_check: largest ? fieldWords(largest.title) : null,
      check_swing_usd: largest?.swing_usd != null ? fmt(largest.swing_usd, 2) : null,
    };
  }
  if (tab === "household-sample") {
    const precision = number(plan.parameters.precision?.value);
    const confidence = number(plan.parameters.confidence?.value);
    const floor = number(plan.parameters.floor?.value);
    return {
      household_sample_count: fmt(plan.sample_total, 0),
      survey_section_count: fmt(plan.samples.length, 0),
      survey_section_map: hasSections ? ", shown on the map" : "",
      sample_precision_statement: precision !== null && confidence !== null && floor !== null
        ? `a margin of plus or minus ${fmt(precision * 100)} percentage points at ${fmt(confidence * 100)}% confidence, with at least ${fmt(floor, 0)} interviews per section where possible`
        : null,
    };
  }
  if (tab === "who-to-meet") {
    // inside the sentence a group's leading article reads lower-case ("including the chief or
    // community leader"); a name or an acronym keeps its capitals
    const groups = plan.informants.slice(0, 4).map((item) => fieldWords(item.who).replace(/^(The|A|An)\b/, (m) => m.toLowerCase()));
    return {
      interview_group_count: fmt(plan.informants.length, 0),
      priority_interview_groups: groups.length ? interviewList.format(groups) : null,
      productive_interview_count: fmt(plan.businesses.length, 0),
    };
  }
  if (tab === "schedule-and-budget") {
    const days = number(plan.parameters.days?.value);
    const team = number(plan.parameters.team?.value);
    const budget = number(plan.budget.central_usd);
    return {
      field_days: days === null ? null : fmt(days, 0),
      field_team_size: team === null ? null : fmt(team, 0),
      field_budget_usd: budget === null ? null : fmt(budget, 0),
    };
  }
  return tab === "forms" ? { form_count: fmt(FORMS.length, 0) } : {};
}

export function FormDownloads({ plan, runId, lens, children }: { plan: FieldPlan; runId: string; lens: string; children?: ReactNode }) {
  return <>
    <p className="note">In <a href="https://support.kobotoolbox.org/xlsform.html" target="_blank" rel="noreferrer">KoboToolbox</a>, create a project by uploading the XLSForm workbook, preview it and deploy it for collection. Each workbook also works with Open Data Kit. Forms open with consent wording; the field team is responsible for consent and any required ethics approval.</p>
    <ScrollBox label="Forms and field downloads">
      <div className="field-forms">
        {FORMS.map(f => <section key={f.id}>
          <h3>{f.title}</h3><p>{f.text}</p>
          <p>Open this workbook as a new KoboToolbox project.</p>
          <div className="row">
            {[['en', 'English'], ['pt', 'Português']].map(([lang, label]) => <a key={lang} className="btn" aria-label={`${f.title}, ${label}`} href={fieldHref(runId, `forms/${f.id}.xlsx`, { lang, lens })}>{label}</a>)}
          </div>
        </section>)}
      </div>
      <p className="note">The Portuguese forms are a first translation, to be reviewed before the visit.</p>
      <Block title="Points and cells">
        <p>Load GPX into a phone navigation app, or open GeoJSON in a mapping tool. Each place carries a question to check.</p>
        <div className="row"><a className="btn" href={fieldHref(runId, "points.gpx", { lens })} title="GPS Exchange Format for navigation apps">GPX</a><a className="btn" href={fieldHref(runId, "points.geojson", { lens })} title="Geographic features for mapping tools">GeoJSON</a></div>
        {children}
      </Block>
      <Block title="Return templates">
        <p>Copy collected answers into the matching CSV template, then upload it on Field returns. A direct KoboToolbox export is not yet supported.</p>
        <div className="row">{plan.schemas.map(s => <a key={s.kind} className="btn" href={fieldHref(runId, `templates/${s.kind}.csv`, { lens })}>{fieldWords(s.title)}</a>)}</div>
      </Block>
    </ScrollBox>
  </>;
}
