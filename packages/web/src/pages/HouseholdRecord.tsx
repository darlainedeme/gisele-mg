import { useEffect, useState } from "react";
import { useWorkingNotes } from "../workingNotes";
import { api } from "../api";
import { fmt, TagChip } from "../components/Num";
import { Block, ScrollBox } from "../components/ui";

export interface HouseholdRow {
  id: string;
  type: string;
  connection_year: number | null;
  connected: number;
  demand_kwh_month: number;
  bill_usd_month: number;
}

export interface HouseholdPage {
  status: "stored" | "unavailable";
  basis: string;
  rows?: HouseholdRow[];
  total?: number;
  draw?: number;
  median_draw?: number;
  draws?: number;
  year?: number;
  years?: number;
  totals?: { households: number; connected: number; demand_kwh_month: number; bill_usd_month: number };
  // the order the rows are in, which the API names: a connection-year sort with no years
  // drawn answers in id order
  sort?: keyof HouseholdRow;
  descending?: boolean;
}

const COLUMNS: [keyof HouseholdRow, string][] = [
  ["id", "Household"], ["type", "Type"], ["connection_year", "Connection year"],
  ["connected", "Connected share"], ["demand_kwh_month", "kWh/month"], ["bill_usd_month", "USD/month"],
];
const PAGE_SIZE = 50;

/** A column with no values gives no order: the model draws no connection years, so their
 * header is a label, not a sort control that would only pretend. */
export function sortable(key: keyof HouseholdRow, rows: HouseholdRow[]): boolean {
  return key !== "connection_year" || rows.some((row) => row.connection_year !== null);
}

/** The table of one page. While the next page loads it keeps the rows it has, marked
 * busy, so the block keeps its height instead of blanking on every page or sort. */
export function HouseholdTable({ data, loading, sort, descending, onSort, first = 0 }: {
  data: HouseholdPage;
  loading: boolean;
  sort: keyof HouseholdRow;
  descending: boolean;
  onSort: (key: keyof HouseholdRow) => void;
  // the place of the page's first row in the whole list, from 0
  first?: number;
}) {
  const rows = data.rows ?? [];
  // a household's id is for working notes; a reader sees Household 1, 2 and so on, in the order
  // shown
  const workingNotes = useWorkingNotes();
  const label = (row: HouseholdRow, i: number) => (workingNotes ? row.id : `Household ${first + i + 1}`);
  return (
    <table className="t" data-testid="household-record" aria-busy={loading}>
      <thead><tr>{COLUMNS.map(([key, label]) => sortable(key, rows) ? (
        <th key={key} aria-sort={sort === key ? (descending ? "descending" : "ascending") : "none"}>
          <button onClick={() => onSort(key)}>{label}</button>
        </th>
      ) : <th key={key}>{label}</th>)}</tr></thead>
      <tbody>{rows.map((row, i) => <tr key={row.id}>
        <td>{label(row, i)}</td><td>{row.type}</td><td>{row.connection_year ?? "Not individually drawn"}</td>
        <td className="n">{fmt(row.connected, 2)}</td><td className="n">{fmt(row.demand_kwh_month, 4)}</td><td className="n">{fmt(row.bill_usd_month, 4)}</td>
      </tr>)}</tbody>
      <tfoot><tr><th colSpan={3}>All households ({data.totals?.households ?? 0}), year {data.year ?? 1}</th>
        <td className="n">{fmt(data.totals?.connected ?? 0, 2)}</td>
        <td className="n">{fmt(data.totals?.demand_kwh_month ?? 0, 4)}</td>
        <td className="n">{fmt(data.totals?.bill_usd_month ?? 0, 4)}</td>
      </tr></tfoot>
    </table>
  );
}

export function HouseholdRecord({ runId, bundle }: { runId: string | null; bundle: string }) {
  const [data, setData] = useState<HouseholdPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [year, setYear] = useState(1);
  const [draw, setDraw] = useState<number | null>(null);
  const [sort, setSort] = useState<keyof HouseholdRow>("id");
  const [descending, setDescending] = useState(false);
  const [retry, setRetry] = useState(0);
  // where the rows on show start: they stay while the next page loads, so a reader's
  // "Household 1" stays on its row until the new rows arrive
  const [shown, setShown] = useState(0);
  useEffect(() => {
    let live = true;
    // the rows on show stay until the next page answers (marked busy), so a page or sort
    // click does not blank the table
    setLoading(true);
    setError(null);
    if (runId) void api.households(runId, bundle, { offset, year, draw, sort, descending }).then(
      (answer) => { if (live) { setData(answer); setShown(offset); setLoading(false); } },
      (reason: unknown) => { if (live) { setError(String(reason)); setLoading(false); } },
    );
    return () => { live = false; };
  }, [runId, bundle, offset, year, draw, sort, descending, retry]);
  if (error) return <div role="alert">Household record could not be read: {error} <button onClick={() => setRetry((n) => n + 1)}>Retry</button></div>;
  if (!data) return <div className="waiting">Reading the stored household record.</div>;
  if (data.status === "unavailable") return <Block title="Household record"><p>{data.basis}</p></Block>;
  const total = data.total ?? 0;
  return (
    <Block title="Household record" how={data.basis}>
      <div className="note"><TagChip tag="default" /> Synthetic model draws at the offer. Amounts include the year’s adoption share and growth.</div>
      <div className="row">
        <label>Year <select aria-label="Household year" value={year} onChange={(e) => { setYear(Number(e.target.value)); setOffset(0); }}>
          {Array.from({ length: data.years ?? 0 }, (_, i) => <option key={i} value={i + 1}>{i + 1}</option>)}
        </select></label>
        <label>Draw <select aria-label="Household draw" value={draw ?? "median"} onChange={(e) => { setDraw(e.target.value === "median" ? null : Number(e.target.value)); setOffset(0); }}>
          <option value="median">Residential-energy P50 ({(data.median_draw ?? 0) + 1})</option>
          {Array.from({ length: data.draws ?? 0 }, (_, i) => <option key={i} value={i}>{i + 1}</option>)}
        </select></label>
        <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE_SIZE))}>Previous</button>
        <span>{total ? offset + 1 : 0} to {Math.min(offset + PAGE_SIZE, total)} of {total}</span>
        <button disabled={offset + PAGE_SIZE >= total} onClick={() => setOffset(offset + PAGE_SIZE)}>Next</button>
      </div>
      <ScrollBox label="Synthetic household record">
        <HouseholdTable data={data} loading={loading} sort={sort} descending={descending} first={shown}
          onSort={(key) => { setSort(key); setDescending(sort === key ? !descending : false); setOffset(0); }} />
        {total === 0 && <p>No synthetic households in this draw.</p>}
      </ScrollBox>
    </Block>
  );
}
