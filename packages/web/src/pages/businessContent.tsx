// Display the saved finance results. Missing amounts stay missing.
import { BarChart, LineChart, Waterfall } from "../charts/kit";
import { fmt, fmtShare, TagChip } from "../components/Num";
import { Planned } from "../components/Planned";
import type { EngineName } from "../components/Num";
import { Tile } from "../components/ui";
import { BusinessBlock as Block } from "./businessSections";
import { annualTotal } from "./businessData";
import type { Annual } from "../narrativeSystem";
import { readerText } from "../readerMode";
import { at, num, str, type Rec } from "./common";
import { deskLabel, fieldWords } from "./fieldPlanContent";

export function BusinessPlaceholder({ id, title, children }: { id: string; title: string; children: string }) {
  return <Planned box={{ id, page: "business", tabs: [], milestone: title, text: children }} />;
}

export const INSTRUMENTS: Record<string, { name: string; text: string }> = {
  rbf: { name: "Payment for each connection", text: "Public funding arrives as connections are delivered. It changes project receipts." },
  vgf: { name: "Upfront capital grant", text: "Public funding pays part of the initial construction cost. It reduces the money the project must raise." },
  concessional: { name: "Lower-interest loan", text: "A lender offers cheaper debt for part of the investment. It changes the borrowing rate." },
  guarantee: { name: "Loan guarantee", text: "A guarantor covers part of the lender's risk. The model tests a lower borrowing spread." },
  hedge: { name: "Currency protection", text: "Protection against exchange-rate changes reduces the currency risk allowed for in the borrowing rate." },
  arrival_rule: { name: "Compensation if the grid arrives", text: "A compensation agreement reduces the risk allowance for assets that could lose their use when the grid arrives." },
};

export const SUPPORT_NAMES: Record<string, string> = {
  capital_grant: "Upfront capital grant", rbf: INSTRUMENTS.rbf.name,
  buy_down: "Support for each unit of electricity sold", operating_subsidy: "Ongoing operating support",
};

export function supportName(row: Rec): string {
  return ((row.instruments ?? []) as string[]).map((k) => SUPPORT_NAMES[k] ?? readerText(k.replace(/_/g, " "))).join(" + ");
}

export function PaymentFlows({ annual }: { annual: Annual | null }) {
  const bills = annualTotal(annual, "sales_real_usd");
  const support = annualTotal(annual, "public_support_real_usd");
  const grants = annualTotal(annual, "grants_real_usd");
  const lenders = annualTotal(annual, "debt_service_real_usd");
  const owners = annualTotal(annual, "equity_real_usd", true);
  const publicMoney = support === null || grants === null ? null : support + grants;
  const horizon = annual?.year?.at(-1);
  const flows = [
    { from: "Customers", to: "Project", amount: bills, text: "Electricity bills collected from homes, businesses and public facilities." },
    { from: "Public funders", to: "Project", amount: publicMoney, text: "Grants and operating support recorded in this run." },
    { from: "Project", to: "Lenders", amount: lenders, text: "Loan principal and interest repaid over the study period." },
    { from: owners !== null && owners < 0 ? "Owners" : "Project", to: owners !== null && owners < 0 ? "Project" : "Owners", amount: owners === null ? null : Math.abs(owners), text: owners !== null && owners < 0 ? "Further money owners must put in after construction, after debt payments and tax." : "Cash left for owners after construction, debt payments and tax." },
  ];
  return <section aria-label="Who pays and who receives" data-testid="payment-flows">
    <h2>Who pays and who receives</h2>
    <p className="note">{typeof horizon === "number" ? `${horizon} operating years plus construction. ` : ""}Totals are in real USD, without discounting. Receipts and payments overlap: do not add the four amounts together.</p>
    <div className="business-flow-list">{flows.map((f, i) => <article key={i}>
      <h3>{f.from} <span aria-label="pays">→</span> {f.to}</h3>
      <strong>{f.amount === null ? "Not available in this run" : `USD ${fmt(f.amount, 0)}`}</strong>
      <p>{f.text}</p>
    </article>)}</div>
    {flows.some((f) => f.amount === null) && <BusinessPlaceholder id="payment-record" title="Payment flows">The missing payment totals will appear here when the saved annual accounts include them. A missing amount is not treated as zero.</BusinessPlaceholder>}
  </section>;
}

export function OfferComparison({ aff, offered }: { aff: Rec | undefined; offered: number | null }) {
  const cost = str(aff, "status") === "fixed_point" ? at(aff, "fixed_point") as Rec | undefined : undefined;
  const offer = at(aff, "at_offer") as Rec | undefined;
  const fixedTariff = num(offer, "tariff_usd_kwh") ?? offered;
  const costTariff = num(cost, "tariff_usd_kwh");
  const costShare = num(cost, "connection_share_p50");
  const offerShare = num(offer, "connection_share_p50");
  const showShare = (s: number | null) => s === null ? "The expected share connecting is not available in this run." : `${fmtShare(s)} of households expected to connect.`;
  return <section aria-label="Two offers compared" data-testid="offer-comparison">
    <div className="business-offers">
      <article><h2>Cost-reflective offer</h2><p>The price where the cost of supplying power and the demand at that price meet.</p>
        <strong>{costTariff === null ? "No cost-covering offer found in this run" : `USD ${fmt(costTariff, 3)} / kWh`}</strong>
        <p>{costTariff === null ? "The lowest subsidy result is a shortfall, not a price that covers costs." : showShare(costShare)}</p>
      </article>
      <article><h2>Fixed offer</h2><p>The price entered for the study. The saved result shows who connects and what support it needs.</p>
        <strong>{fixedTariff === null ? "Not available in this run" : `USD ${fmt(fixedTariff, 3)} / kWh`}</strong><p>{showShare(offerShare)}</p>
      </article>
    </div>
    <p className="note">Both cases are shown from the saved run. Change the fixed offer and connection-payment terms in Settings, Assumptions.</p>
  </section>;
}

export function CashChart({ annual }: { annual: Annual | null }) {
  const years = annual?.year;
  const cash = annual?.project_real_usd;
  if (!years?.length || years.some((x) => typeof x !== "number" || !Number.isFinite(x)) || !cash || cash.length !== years.length || cash.some((x) => typeof x !== "number" || !Number.isFinite(x))) {
    return <BusinessPlaceholder id="cash-record" title="Cash over the years">The saved annual project account will show construction, receipts, running costs and replacements here.</BusinessPlaceholder>;
  }
  let balance = 0;
  const cumulative = (cash as number[]).map((v) => balance += v);
  return <div data-testid="business-cash">
    <LineChart title="Annual project cash and the cumulative balance" x={years as number[]} xAt={years as number[]} yLabel="USD, real" series={[
      { label: "Cash paid in or left over each year", values: cash as number[], color: "--oi-blue" },
      { label: "Cumulative project cash", values: cumulative, color: "--oi-vermillion" },
    ]} unit="USD, real" digits={0} />
    <p className="note business-span">Year 0 pays for construction. Later years include the saved receipts, running costs and replacements. This is the project account before borrowing, distinct from the owners' cash after debt and tax.</p>
  </div>;
}

export function DeRisking({ toggles }: { toggles: Rec }) {
  const order = (toggles.order ?? []) as string[];
  if (!order.length) return <BusinessPlaceholder id="risk-instruments" title="Financing instruments">The saved results will list the financing instruments evaluated and the cost or payment each changes.</BusinessPlaceholder>;
  return <section data-testid="de-risking-text"><h2>De-risking instruments</h2>
    <p className="note">These describe the saved sequence of financing tests. Their assumed effects are placeholders, not yet sourced; they are not offers of funding.</p>
    <ol className="business-instruments">{order.map((k) => <li key={k}><b>{INSTRUMENTS[k]?.name ?? readerText(k.replace(/_/g, " "))}.</b> {INSTRUMENTS[k]?.text ?? "The saved record does not describe this instrument's effect."}</li>)}</ol>
  </section>;
}

export function GapWaterfall({ toggles }: { toggles: Rec }) {
  const rows = (toggles.waterfall ?? []) as Rec[];
  const start = num(rows[0], "capital_gap_before_usd");
  const valid = rows.length > 0 && start !== null && rows.every((r, i) => {
    const before = num(r, "capital_gap_before_usd");
    const after = num(r, "capital_gap_after_usd");
    const previous = i > 0 ? num(rows[i - 1], "capital_gap_after_usd") : before;
    return before !== null && after !== null && Number.isFinite(before) && Number.isFinite(after) && previous !== null && Math.abs(before - previous) < .01;
  });
  if (!valid) return <BusinessPlaceholder id="gap-sequence" title="Support sequence">The saved sequence will show how each financing instrument changes the capital gap. Unreachable or missing amounts are not drawn as zero.</BusinessPlaceholder>;
  return <div data-testid="gap-waterfall">
    <Waterfall title="How the tested instruments change the capital gap (USD per connection)" unit="USD per connection" start={{ label: "Before", value: start }} total="After" steps={[
      ...rows.map((r, i) => ({ axisLabel: String(i + 1), label: INSTRUMENTS[String(r.toggle)]?.name ?? readerText(String(r.label)), value: num(r, "capital_gap_after_usd")! - num(r, "capital_gap_before_usd")! })),
    ]} />
    <p className="note">The numbered steps match the instruments listed here. This saved illustration applies them in sequence, using placeholder effects. It is separate from the evaluated packages below. Operating support is a recurring payment and is not added to this capital amount.</p>
  </div>;
}

/** The financing rows the planner lens doesn't use: it discounts at the public rate, so the cost of
 * capital, the cost of borrowing, the inflation difference and the tax rate move nothing there. */
export const FINANCING_ROWS = ["wacc", "cost_of_debt", "inflation_differential", "tax_rate"];

const SENSITIVITY_NAMES: Record<string, string> = { capex: "Construction cost", opex: "Running costs", demand: "Electricity demand", tariff: "Customer price", connections: "Connections", payment_rate: "Share of bills collected" };
const sensitivityName = (r: Rec) => SENSITIVITY_NAMES[String(r.parameter)] ?? deskLabel(String(r.parameter));
const andList = (names: string[]) => names.join(", ").replace(/, ([^,]*)$/, " and $1");

export function SensitivityChart({ rows, lens }: { rows: Rec[]; lens?: string }) {
  const notApplicable = lens === "planner"
    ? rows.filter((r) => FINANCING_ROWS.includes(String(r.parameter)) && !num(r, "swing_npv_usd"))
    : [];
  // a saved swing of exactly zero reads as not tested in this run, never as a USD 0 bar, as the
  // field plan's checklist reads it
  const untested = rows.filter((r) => num(r, "swing_npv_usd") === 0 && !notApplicable.includes(r));
  const saved = rows
    .filter((r) => num(r, "swing_npv_usd") !== null && num(r, "swing_npv_usd") !== 0 && !notApplicable.includes(r))
    .sort((a, b) => num(b, "swing_npv_usd")! - num(a, "swing_npv_usd")!);
  if (!saved.length && !untested.length) return <BusinessPlaceholder id="sensitivity-record" title="Sensitivity results">The saved sensitivity results will show which assumptions move the financial result most.</BusinessPlaceholder>;
  const view = lens === "planner" ? "the planner view" : lens === "investor" ? "the investor view" : "this view";
  return <Block title="What moves the project's value">
    {saved.length > 0 && <>
      <BarChart title={`How much the project's net present value changes, in USD, on ${view}, as each assumption moves across its tested range; the largest change first`} categories={saved.map(sensitivityName)} series={[{ label: "Change across the tested range", values: saved.map((r) => num(r, "swing_npv_usd")), color: "--oi-orange" }]} unit="USD" digits={0} />
      <dl className="note" data-testid="sensitivity-ranges">
        {saved.map((r) => <div key={String(r.parameter)}><dt>{sensitivityName(r)}</dt><dd>tested {fieldWords(String(r.range ?? "")) || "over its saved range"}</dd></div>)}
      </dl>
      <p className="note">Each bar changes one assumption across its saved range. It is not a forecast that adverse changes will happen together.</p>
    </>}
    {untested.length > 0 && (
      <p className="note" data-testid="sensitivity-not-tested">
        Not tested in this run: {andList(untested.map((r) => sensitivityName(r).toLowerCase()))}. Their saved change is zero, so no bar is drawn for them.
      </p>
    )}
    {notApplicable.length > 0 && (
      <p className="note" data-testid="sensitivity-not-applicable">
        Not applicable: the planner uses the public discount rate, so {notApplicable.map((r) => deskLabel(String(r.parameter)).toLowerCase()).join(", ").replace(/, ([^,]*)$/, " and $1")} move nothing on this lens.
      </p>
    )}
  </Block>;
}

export function GapTiles({ b, local, engine, range }: { b: Rec; engine?: EngineName | null; range?: string; local: (x: number | null, unit: string, digits: number) => { value: number | null; unit: string; digits: number; usdLine: string | null } }) {
  const capital = local(num(b, "gap", "capital", "per_connection_usd"), "USD", 0);
  const running = local(num(b, "gap", "operating", "subsidy_per_connection_year_usd"), "USD/year", 0);
  const payment = local(num(b, "gap", "rbf_on_offer_usd"), "USD/conn.", 0);
  return <div className="tiles business-gap-tiles">
    <Tile label="Capital gap per connection" value={capital.value} unit={capital.unit} digits={capital.digits} tag="default" engine={engine} empty={at(b, "gap", "reachable") === false ? "not reachable" : "not available"} sub={<>An upfront amount per connection in year 5.{range && <><br /><span data-testid="verdict-range">{range}</span></>}{capital.usdLine && <><br />{capital.usdLine}</>}</>} />
    <Tile label="Operating subsidy per connection" value={running.value} unit={running.unit} digits={running.digits} tag="default" engine={engine} sub={<>A recurring annual payment.{running.usdLine && <><br />{running.usdLine}</>}</>} />
    <Tile label="Results-based financing on offer" value={payment.value} unit={payment.unit} digits={payment.digits} tag="default" sub={<>The payment per connection entered for this run.{payment.usdLine && <><br />{payment.usdLine}</>}</>} />
    <p className="note business-span"><TagChip tag="default" /> Estimates from the saved run. Where an assumption has no published reference, its source is not yet established.</p>
  </div>;
}

/** A support row's unit in the reader's words: the instruments by the names the
 * table gives them, never their keys ("the rbf", "the buy_down"). */
export function supportWords(s: string): string {
  return s
    .replace(/\bthe rbf\b/g, "the payment for each connection")
    .replace(/\bthe buy_down\b/g, "the tariff buy-down")
    .replace(/\bbuy_down\b/g, "tariff buy-down");
}
