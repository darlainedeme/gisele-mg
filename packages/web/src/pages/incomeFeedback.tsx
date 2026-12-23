import type { IncomeComparison } from "../types";
import { fmtCount, fmtShare } from "../components/Num";

export function IncomeFeedbackTable({ comparison: c, bundle }: { comparison: IncomeComparison; bundle: string }) {
  return <details className="in-full" open>
    <summary>Income feedback: one additional pass (D placeholder)</summary>
    <p>First project year: baseline cash. From year 2: the owning household's monthly margin at the bundle's share.</p>
    <p>Design year {c.design_year}, {c.bundle}: residual {c.residual_share === null ? "undefined, no baseline connections" : fmtShare(c.residual_share)}.</p>
    {c.one_pass_unsettled && <p>one pass does not settle it</p>}
    <table className="t"><thead><tr>
      <th>Year</th><th>Connections, pass 1</th><th>Connections, pass 2</th><th>Change</th>
      <th>Take-up, pass 1</th><th>Take-up, pass 2</th><th>Change</th><th>Residual</th>
    </tr></thead><tbody>{c.by_year.filter(r => r.bundle === bundle).map(r => <tr key={r.year}>
      <td>{r.year}</td><td>{fmtCount(r.connections_pass1)}</td><td>{fmtCount(r.connections_pass2)}</td>
      <td>{fmtCount(r.connections_delta)}</td><td>{fmtShare(r.take_up_pass1)}</td><td>{fmtShare(r.take_up_pass2)}</td>
      <td>{fmtShare(r.take_up_delta)}</td><td>{r.residual_share === null ? "undefined" : fmtShare(r.residual_share)}</td>
    </tr>)}</tbody></table>
  </details>;
}
