// What each wired switch of Study options re-runs: the keys it sets and every step a change
// re-runs, read from the run graph by the server's rule (options.ts). The keys sit under the
// switch's name, so no column of their own squeezes them a few letters a line.

import { inWords, pagesOf, rerunsOf, wired } from "../options";
import type { GraphExport } from "../types";
import { useWorkingNotes } from "../workingNotes";

/** Every wired switch, the keys it sets and what a change re-runs, from the run graph. */
export function RerunTable({ g, incomeGraph }: { g: GraphExport | null; incomeGraph?: GraphExport | null }) {
  // with working notes on, the keys are the raw names, which may break anywhere; in
  // reader words they break only where a word can't fit
  const notes = useWorkingNotes();
  if (!g) return <p className="note">Loading the run's graph…</p>;
  return (
    <table className="t rerun" data-testid="rerun-table">
      <thead>
        <tr>
          <th>
            <span className="nw">Switch,</span>
            <br />
            <span className="nw">and what it sets</span>
          </th>
          <th>Re-runs</th>
          <th>Pages</th>
        </tr>
      </thead>
      <tbody>
        {wired().map((s) => {
          // the income feedback's steps exist only in its own graph, fetched when this tab
          // opens: until it lands the row says so rather than "0 steps"
          const active = s.id === "income-feedback" ? incomeGraph : g;
          if (!active) {
            return (
              <tr key={s.id} data-switch={s.id}>
                <td>
                  {s.label}
                  <div className="note sets">
                    <code className={notes ? "raw" : undefined}>{s.keys.join(", ")}</code>
                  </div>
                </td>
                <td colSpan={2} className="note">
                  Loading the graph with this switch on…
                </td>
              </tr>
            );
          }
          if (s.id === "pv-siting") {
            // No step reads the switch; on, a job of its own runs after the run, and the run
            // continues on its 1st plot from block 5 on
            return (
              <tr key={s.id} data-switch={s.id}>
                <td>
                  {s.label}
                  <div className="note sets">
                    <code className={notes ? "raw" : undefined}>{s.keys.join(", ")}</code>
                  </div>
                </td>
                <td>no step: a job after the run, then the run again from the power house on</td>
                <td>PV layout, then site and resource, supply, network, costs and business model</td>
              </tr>
            );
          }
          const title = new Map(active.nodes.map((n) => [n.id, n.title]));
          const steps = rerunsOf(active, s.keys);
          return (
            <tr key={s.id} data-switch={s.id}>
              <td>
                {s.label}
                <div className="note sets">
                  <code className={notes ? "raw" : undefined}>{s.keys.join(", ")}</code>
                </div>
              </td>
              <td>
                {steps.length} steps: {steps.map((x) => title.get(x) ?? x).join(", ")}
              </td>
              <td>{inWords(pagesOf(active, steps))}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
