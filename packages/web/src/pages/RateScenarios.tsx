import { useState } from "react";
import { TagChip, fmt } from "../components/Num";
import type { Tag } from "../types";
import { at, type Rec } from "./common";

// a case is known by its id (block9_rates/2): two cases may share a rate. Runs
// stored before it have no id, and their rates were all different
const key = (row?: Rec) => String(row?.id ?? row?.rate_real);
const groupOf = (row?: Rec) => (typeof row?.group === "string" ? row.group : null);
const SCENARIOS = "Discount-rate scenarios";

export interface RateView {
  group: string | null;
  name: string;
  unpublished: boolean;
  rows: Rec[];
}

/** The table's views, one per group of cases in the order they come, each with its rows and its
 * name: a group's cases are named by what follows the group's name in their label ("Mozambique"),
 * and an unpublished group carries a dagger. Five rows fit beside the verdict, ten do not
 * (block9_rates/2). */
export function rateViews(rows: Rec[]): RateView[] {
  const groups = [...new Set(rows.map(groupOf))];
  return groups.map((group) => {
    const members = rows.filter((row) => groupOf(row) === group);
    const unpublished = members.some((row) => row.unpublished === true);
    return {
      group,
      name: group === null ? SCENARIOS : `${group}${unpublished ? " †" : ""}`,
      unpublished,
      rows: members.map((row) => {
        const label = String(row.label);
        const short = group !== null && label.startsWith(`${group}, `) ? label.slice(group.length + 2) : label;
        return { ...row, label: short, full_label: label };
      }),
    };
  });
}

/** The note under an unpublished group: a study's model output with its version, read from
 * the rows (block9_rates/5). A run stored before it has no version, and its note reads as it did
 * then. */
export function unpublishedNote(rows: Rec[]): string {
  const version = rows.map((row) => row.version).find((v) => typeof v === "string");
  return typeof version === "string"
    ? `† An unpublished study's model output, ${version}.`
    : "† Unpublished draft, the author's estimate.";
}

export function RateScenarios({ results }: { results: { lens: string; result?: Rec }[] }) {
  const computed = results.filter((x) => x.result?.status === "computed");
  const views = rateViews((computed[0]?.result?.rows ?? []) as Rec[]);
  const [picked, setPicked] = useState(0);
  if (!views.length) return null;
  const view = views[Math.min(picked, views.length - 1)];
  return (
    <div className="rate-scenarios" data-testid="rate-scenarios">
      <table className="t">
        <caption title="Each lens keeps its headline's affordable tariff, demand and plant design. Rates are real per year; subsidy is per year-5 connection.">
          {views.length > 1 ? (
            <select aria-label="Cases" data-testid="rate-view" value={String(picked)} onChange={(e) => setPicked(Number(e.target.value))}>
              {views.map((v, i) => <option key={v.name} value={String(i)}>{v.name}</option>)}
            </select>
          ) : SCENARIOS}
          <div className="note">Fixed affordable design; USD per connection, at 2025 prices.</div>
        </caption>
        <thead><tr>
          <th>Case</th><th className="n">Real rate</th>
          {computed.map(({ lens }) => <th className="n" key={lens}>{lens === "planner" ? "Planner" : "Investor"}</th>)}
        </tr></thead>
        <tbody>{view.rows.map((row) => (
          <tr key={key(row)} data-case={key(row)}>
            <td title={`${String(row.full_label)}. ${String(row.source)}`}>{String(row.label)} <TagChip tag={row.tag as Tag} /></td>
            <td className="n">{fmt(Number(row.rate_real) * 100, 2)}%</td>
            {computed.map(({ lens, result }) => {
              const r = (result?.rows as Rec[]).find((x) => key(x) === key(row));
              const subsidy = at(r, "subsidy", "pv_per_connection_usd");
              const solve = (r?.cost_reflective ?? {}) as Rec;
              return <td className="n" key={lens}>
                {typeof subsidy === "number" ? fmt(subsidy, 2) : "unavailable"}
                {solve.status === "not_converged" && <span className="note"> not converged, residual {fmt(Number(solve.residual_usd_kwh), 6)} USD/kWh</span>}
              </td>;
            })}
          </tr>
        ))}</tbody>
      </table>
      {view.unpublished && (
        <div className="note" data-testid="rate-unpublished">{unpublishedNote(view.rows)}</div>
      )}
    </div>
  );
}
