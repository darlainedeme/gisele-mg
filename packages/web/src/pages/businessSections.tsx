import type { ReactNode } from "react";
import type { Study } from "../study";
import { ScrollBox } from "../components/ui";
import { readerText } from "../readerMode";
import { at, type Rec } from "./common";

/** Result sections have no method popovers; the methods are in Assumptions. */
export function BusinessBlock({ title, children }: { title: string; how?: ReactNode; children: ReactNode }) {
  return <section className="block"><h2>{title}</h2>{children}</section>;
}

export function BusinessEvidence({ title, count, children }: { title: ReactNode; count?: ReactNode; children: ReactNode }) {
  return <section className="block"><h2>{title}</h2>{count && <p className="note">{count}</p>}{children}</section>;
}

const METHODS = [
  ["The two offers", "The cost-covering calculation varies the price and the demand until they meet. The fixed offer keeps the entered price and reports the gap at it. A least-subsidy tariff does not mean costs are covered. The affordable price follows the household-consumption rule saved with the run."],
  ["The tariff-gap index", "The index multiplies the shortfall per unit of electricity by the billed electricity whose tariff changes, discounts it over the study period, and divides by connections in year 5. Public loads billed at a fixed price stay outside that changing tariff. This index is distinct from an upfront capital grant."],
  ["Cash and payments", "Year 0 is construction. Project cash is receipts less running costs and replacements, in real USD, before borrowing. The cumulative chart sums that saved account. Owners' cash is after borrowing and tax. The payment-flow totals are undiscounted and overlap; they must not be added together."],
  ["Closing the gap", "The operating account measures the recurring support needed. The capital account measures the upfront grant needed after that operating support. A grant is not reachable where even funding all construction costs leaves the account below zero. Packages are evaluated at the affordable tariff and ranked by the present value of public cost. Their remaining gap is not yet saved."],
  ["Financing instruments", "Each instrument changes either a cash flow or one component of the financing rate, never both. The saved sequence shows the capital gap before and after each step. Its effects are placeholder assumptions, not yet sourced. The selected dated grant and loan accounts are kept separately."],
  ["Currency", "Receipts are in local currency and costs are partly imported. The exchange-rate path uses the inflation difference. The indexed and fixed-price cases show the two tariff treatments. Low and high currency cases are documented stress choices, not sourced probability bounds."],
  ["Operating arrangements", "Public ownership, community ownership, a local private operator and a portfolio operator each use their saved staffing, metering, collection, financing, grant and tax assumptions. Their cost-covering tariff, capital gap and annual operating support are compared on that basis."],
  ["Debt repayment", "For project finance, the loan is sized against the lower estimate of cash available for debt service and the required cover, subject to the debt-share cap. The lower estimate is the 10th percentile of the saved simulations: 90% have at least this much cash. Borrowing and its reserve affect the owners' account; the capital gap remains the project account before borrowing."],
  ["Alternatives and sensitivity", "Grid extension uses the saved route and connection point. The break-even distance is where it costs the same as the mini-grid; a distance inside its band is too close to call. Home-system prices are proxies unless eligibility is established. Sensitivity bars vary one input across its saved range and compare present value, without assuming all adverse changes happen together."],
] as const;

export function BusinessMethods({ study }: { study: Study }) {
  const b = study.blocks.block9 as Rec | undefined;
  const aff = study.blocks.affordability as Rec | undefined;
  const notes = [
    at(b, "gap", "capital_rule"), at(b, "gap", "operating_rule"), at(b, "tariffs", "affordable", "rule"),
    at(b, "cost_of_capital", "note"), at(b, "currency", "inflation_note"),
    at(b, "toggles", "finance_structure", "rule"), at(b, "toggles", "finance_structure", "interest"),
    at(b, "toggles", "instrument_scenario", "source"), at(aff, "rule"),
    ...((at(b, "subsidies", "not_priced") ?? []) as unknown[]),
  ].filter((v): v is string => typeof v === "string" && v.length > 0).map(readerText).filter(Boolean);
  return <ScrollBox label="Business model methods and sources">
    <h2>Business model methods and sources</h2>
    {METHODS.map(([title, text]) => <section className="block" key={title}><h3>{title}</h3><p>{text}</p></section>)}
    {notes.length > 0 && <section className="block"><h3>Basis recorded with this run</h3><ul>{notes.map((note, i) => <li key={i}>{note}</li>)}</ul></section>}
    <p className="note">The Assumptions list gives each editable value, unit and source. A value without a published reference is marked not yet sourced.</p>
  </ScrollBox>;
}
