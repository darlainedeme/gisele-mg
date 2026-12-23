import { fmt, TagChip } from "../components/Num";
import { BusinessBlock as Block, BusinessEvidence as More } from "./businessSections";
import type { Rec } from "./common";

/** Only a selected instrument adds content; old and default runs render identically. */
export function GrantLedgers({ scenario }: { scenario?: Rec | null }) {
  if (!scenario) return null;
  const receipts = (scenario.grant_receipt_by_year ?? []) as number[];
  const loan = (scenario.loan_book ?? {}) as Record<string, number[]>;
  return (
    <Block title="Dated grant and loan ledgers" how={String(scenario.source ?? "")}>
      <p className="note" data-testid="instrument-status">
        {String(scenario.scenario)}: {String(scenario.message)} <TagChip tag="user" />
      </p>
      {scenario.status === "computed" && (
        <>
          <p data-testid="grant-receipts">
            Grant receipts, USD at 2025 prices: {receipts.map((amount, year) => amount ? `year ${year}: ${fmt(amount, 2)}` : null).filter(Boolean).join("; ") || "none"}.
          </p>
          <More title="Loan by year" count="beside baseline debt, USD at 2025 prices">
            <InstrumentLoanTable loan={loan} />
          </More>
        </>
      )}
    </Block>
  );
}

export function InstrumentLoanTable({ loan }: { loan: Record<string, number[]> }) {
  return (
            <div className="tw"><table className="t" data-testid="instrument-loan-book">
              <thead><tr><th>Year</th><th>Draw</th><th>Interest</th><th>Principal</th><th>Balance</th><th>Guarantee fee</th></tr></thead>
              <tbody>{(loan.draw ?? []).map((_, year) => (
                <tr key={year}><td>{year}</td>{["draw", "interest", "principal", "balance", "fee"].map((key) => <td className="n" key={key}>{fmt(loan[key][year], 2)}</td>)}</tr>
              ))}</tbody>
            </table></div>
  );
}
