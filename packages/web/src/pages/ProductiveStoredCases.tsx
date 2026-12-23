import { useEffect, useState } from "react";
import type { Study } from "../study";
import { api } from "../api";
import { BarChart } from "../charts/kit";
import { fmt, TagChip } from "../components/Num";
import { Narrative } from "../components/Narrative";
import { PlannedHere } from "../components/Planned";
import { Block, Callout, Parts, Story } from "../components/ui";
import { MapspamLicence } from "../components/MapspamLicence";
import { readsMapspam } from "../content/licences";
import { numberOf, productiveNarrativeValues, rowsOf, words } from "../productiveView";
import { discountedWords, inRunWords, paybackWords, referenceWords } from "./ProductiveV2";
import { ProductiveFacts, ProductivePlaceholder } from "./ProductiveRedesign";
import { usd, type Rec } from "./common";

export function ProductiveCases({ study }: { study: Study }) {
  const [result, setResult] = useState<Rec | null>(null);
  const [failed, setFailed] = useState(false);
  const ready = Boolean(study.blocks.block4);
  const priced = Boolean(study.blocks.block9);
  // the sentence, then the one Coming later line above the parts: the page places it, as on every
  // waiting return too (PLACED_BY_PAGE)
  const intro = <>
    <Narrative page="productive" tab="business-cases" values={productiveNarrativeValues(study)} computing={null} />
    <PlannedHere page="productive" tab="business-cases" tight />
  </>;
  useEffect(() => {
    setResult(null);
    setFailed(false);
    if (!study.runId || !ready) return;
    let active = true;
    api.productiveCases(study.runId, study.lens)
      .then((r) => { if (active) setResult(r); })
      .catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [study.runId, study.lens, ready, priced]);
  if (failed) return <>
    {intro}
    <Story>The saved business cases could not be read. The other sub-pages still show the run's recorded businesses and loads.</Story>
    <Callout kind="info">Business-case results are temporarily unavailable. No new calculation has been started.</Callout>
  </>;
  if (!result) return <>{intro}<p role="status">Reading saved business cases...</p></>;
  if (!result.stored) return <>
    {intro}
    <Story>This run has no saved business cases. A proposed business needs buyers and enough margin to cover its equipment and electricity costs; the map alone cannot establish that.</Story>
    <ProductivePlaceholder id="productive-stored-cases" title="Saved business cases">
      Revenue, costs, payback and bills will appear when the study stores them. Opening this page does not calculate new cases.
    </ProductivePlaceholder>
  </>;
  return <StoredBusinessCases result={result} study={study} />;
}

export function StoredBusinessCases({ result, study }: { result: Rec; study?: Study }) {
  const cases = rowsOf(result.business_cases);
  const [chosen, setChosen] = useState(String(cases[0]?.activity_id ?? ""));
  const current = cases.find((c) => c.activity_id === chosen) ?? cases[0];
  const tariff = numberOf(result.tariff_usd_kwh);
  const bills = (result.bills ?? {}) as Rec;
  return <>
    <Narrative page="productive" tab="business-cases" values={productiveNarrativeValues(study ?? { blocks: {} } as Study, [], current)} computing={null} />
    <PlannedHere page="productive" tab="business-cases" tight />
    {/* one line: the Activity select below says what to do, and the Coming later line above needs the room */}
    <p className="note">Saved cases at {tariff === null ? "the study's electricity tariff" : `USD ${fmt(tariff, 3)}/kWh`}: potential outcomes, not profit forecasts.</p>
    {!current ? <p className="note">No activity cases are stored.</p> : <>
      <label className="productive-select">Activity <select value={String(current.activity_id)} onChange={(e) => setChosen(e.target.value)}>
        {cases.map((c) => <option key={String(c.activity_id)} value={String(c.activity_id)}>{words(c.name) || "Unclassified activity"}</option>)}
      </select></label>
      <CaseDetails key={String(current.activity_id)} c={current} result={result} />
    </>}
    {rowsOf(bills.rows).length > 0 && <p className="note">All billed productive electricity, year {String(bills.year)}: <b>{fmt(numberOf(bills.kwh) ?? NaN, 0)} kWh</b>. Gross annual bills: <b>{usd(numberOf(bills.usd_year))}</b>. Collected: <b>{usd(numberOf(bills.collected_usd_year))}</b>. <TagChip tag="default" /></p>}
  </>;
}

function CaseDetails({ c, result }: { c: Rec; result: Rec }) {
  const service = c.model === "service" || (c.capability as Rec | undefined)?.status === "no sales ledger";
  const financed = ((c.finance ?? {}) as Rec).status === "pre-finance case";
  const inputs = rowsOf(c.inputs);
  const source = (key: string) => words(inputs.find((i) => i.key === key || i.name === key)?.source) || null;
  const money = (key: string) => <>{usd(numberOf(c[key]))} <TagChip tag="default" source={source(key)} /></>;
  const quantity = (key: string, unit: string) => <>{financed && key === "kwh_year" ? "Withheld: use before finance" : numberOf(c[key]) === null ? "Not available" : `${fmt(Number(c[key]), 1)} ${unit}`} <TagChip tag="default" source={source(key)} /></>;
  const bills = (result.bills ?? {}) as Rec;
  const refs = (result.reference_tariffs ?? {}) as Rec;
  const paybacks = (c.payback_at_tariffs ?? {}) as Rec;
  const rates = Object.keys(refs);
  const share = (key: string) => numberOf(c[key]) === null ? "Not available" : `${fmt(100 * Number(c[key]), 0)}%`;
  const noFinance = financed ? <Callout kind="info">Electricity use, margin, payback and bills are withheld because this case describes use before appliance finance. The saved financed load is on Uptake and load.</Callout> : null;
  return <Parts label="Business case details" parts={[
    { id: "case", title: "Business case", body: <>
      {/* whether the run sized it in and what it compares with: the case's own line, in its part */}
      <p className="note">{inRunWords(c.in_run)}. {words(referenceWords(c.comparability))}</p>
      {noFinance}
      {service ? <>
        <ProductiveFacts rows={[
          ["Electricity per year", quantity("kwh_year", "kWh")],
          ["Electricity bill per month", money("bill_usd_month")],
          ["Generator spending per month", Array.isArray(c.fuel_spend_usd_month) ? (c.fuel_spend_usd_month as number[]).map((v) => usd(numberOf(v))).join(" to ") : "Not available"],
          ["Switches from a generator", typeof c.switches === "boolean" ? (c.switches ? "Yes" : "No") : "Not available"],
        ]} />
        <p className="note">A service case compares electricity use and spending. It does not estimate business profit.</p>
      </> : <>
        <ProductiveFacts rows={[
          ["Production per year", quantity("production", words(c.unit))],
          ["Production limited by", words(c.binding) || "Not available"],
          ["Revenue per year", money("revenue_usd")],
          ["Margin per year", money("margin_usd")],
          ["Electricity per year", quantity("kwh_year", "kWh")],
          ["Equipment cost", money("capex_usd")],
          ["Simple payback", words(paybackWords(c))],
          ["Discounted payback", words(discountedWords(c.discounted_payback))],
        ]} />
        {c.beyond_life === true && <Callout>Simple payback is longer than the machine's {String(c.lifetime_years)}-year life.</Callout>}
      </>}
      {words(c.note) && <p className="note">{words(c.note)}</p>}
      {readsMapspam(inputs.map((i) => String(i.source ?? ""))) && <MapspamLicence />}
    </> },
    ...(!service ? [{ id: "terms", title: "Tariff and payback", body: <>
      {noFinance}
      {!financed && <BarChart title="Simple payback at the saved tariff comparisons" categories={rates.map((r) => `${words(r.replace(/_/g, " "))}: USD ${fmt(numberOf(refs[r]) ?? NaN, 3)}/kWh`)} series={[{ label: "Payback", values: rates.map((r) => numberOf(paybacks[r])), color: "--oi-green" }]} unit="months" />}
      <ProductiveFacts rows={[
        ["Published payback comparison", Array.isArray(c.payback_ref_months) ? `${(c.payback_ref_months as unknown[]).map((v) => numberOf(v) === null ? "not available" : fmt(Number(v), 0)).join(" to ")} months` : "Not available"],
        ["Comparison status", c.outside_ref === true ? "Outside the published range" : c.outside_ref === false ? "Within the published range" : "Not available"],
        ["Daily throughput for 12-month payback", quantity("for_12_months_per_day", words(c.per_day_unit))],
        ["Tariff for 12-month payback", quantity("tariff_for_12_months_usd_kwh", "USD/kWh")],
      ]} />
      <p className="note">An absent bar is unavailable or has no finite payback, not zero months. Discounted payback uses the study's {numberOf(result.lens_rate) === null ? "unavailable" : fmt(100 * Number(result.lens_rate), 1) + "% real"} rate over the machine's life, not the owner's borrowing cost.</p>
    </> }] : []),
    { id: "bills", title: "Bills", body: <ProductiveBills bills={bills} activity={String(c.activity_id)} paymentRate={numberOf(result.payment_rate)} /> },
    { id: "inputs", title: "Case inputs", body: <>
      <ProductiveFacts rows={[
        ["Sold locally", share("local_share")],
        ["Sold outside the area", share("export_share")],
        ["Buyer's monthly electricity bill", money("bill_usd_month")],
        ["Payment models", words(c.payment_models) || "Not available"],
      ]} />
      <CaseInputs inputs={inputs} />
    </> },
  ]} />;
}

export function CaseInputs({ inputs }: { inputs: Rec[] }) {
  const [index, setIndex] = useState(0);
  const row = inputs[index] ?? inputs[0];
  const label = (r: Rec) => words(String(r.name ?? "").replace(/[_.]/g, " ")) || "Unnamed input";
  if (!row) return <p className="note">No individual inputs are stored for this case.</p>;
  const quality: Record<string, string> = { ASSUMPTION: "Placeholder, not yet sourced", D: "Placeholder, not yet sourced", default: "Placeholder, not yet sourced", M: "Measured", measured: "Measured", P: "Proxy", proxy: "Proxy", U: "User supplied", user: "User supplied", R: "Reference", reference: "Reference", "measured SSA": "Measured in sub-Saharan Africa", "other region": "Reference from another region", "reported industry": "Reported by industry" };
  return <>
    <p className="note">These are the saved inputs behind the case. A placeholder needs checking with a local buyer or supplier; it is not a measured site value.</p>
    <label className="productive-select">Input <select value={index} onChange={(e) => setIndex(Number(e.target.value))}>
      {inputs.map((r, i) => <option key={i} value={i}>{label(r)}</option>)}
    </select></label>
    <ProductiveFacts rows={[
      ["Value", typeof row.value === "number" ? fmt(numberOf(row.value) ?? NaN, 3) : words(row.value) || "Not available"],
      ["Unit", words(row.unit) || "Not recorded"],
      ["Source", row.source === "engine default" ? "Not yet sourced" : words(row.source) || "Not recorded"],
      ["Source quality", quality[String(row.quality)] ?? (words(row.quality) || "Not recorded")],
    ]} />
    {readsMapspam(inputs.map((i) => String(i.source ?? ""))) && <MapspamLicence />}
  </>;
}

export function ProductiveBills({ bills, activity, paymentRate }: { bills: Rec; activity: string; paymentRate: number | null }) {
  const rows = rowsOf(bills.rows);
  const [index, setIndex] = useState(Math.max(0, rows.findIndex((r) => r.key === activity)));
  const row = rows[index] ?? rows[0];
  if (!row) return <p className="note">No bills are stored.</p>;
  const label = (r: Rec) => r.kind === "entrepreneurs" ? "Household businesses" : words(r.name) || "Unclassified activity";
  return <Block title={`Bills for year ${String(bills.year ?? "not available")}`}>
    <label className="productive-select">Billed activity <select value={index} onChange={(e) => setIndex(Number(e.target.value))}>
      {rows.map((r, i) => <option key={i} value={i}>{label(r)} ({words(r.kind)})</option>)}
    </select></label>
    <ProductiveFacts rows={[
      ["Activity", label(row)],
      ["Users", numberOf(row.units) === null ? "Not allocated" : fmt(Number(row.units), 0)],
      ["Electricity billed", `${fmt(numberOf(row.kwh) ?? NaN, 0)} kWh/year`],
      ["Gross bill per month", usd(numberOf(row.usd_month))], ["Gross bill per year", usd(numberOf(row.usd_year))],
      ["Collected per year", usd(numberOf(row.collected_usd_year))],
    ]} />
    {row.kind === "unallocated" && <p className="note">This electricity is billed but has no allocated activity. It remains in the total.</p>}
    {bills.mismatch === true && <Callout>The saved activity bills do not reconcile to total productive electricity. Check the study before relying on this breakdown.</Callout>}
    {bills.reconciliation === "reconciled within the display threshold" && numberOf(bills.residual_kwh) !== null && bills.residual_kwh !== 0 && <p className="note">Activity rows differ from the billed total by {fmt(Number(bills.residual_kwh), 2)} kWh, below the 0.5 kWh display threshold. The billed total is retained.</p>}
    <p className="note">A flat energy tariff is applied to the electricity billed. Collection applies the saved payment rate {paymentRate === null ? "(not available)" : `of ${fmt(paymentRate * 100, 0)}%`} once. No fixed or demand charge is included.</p>
  </Block>;
}
