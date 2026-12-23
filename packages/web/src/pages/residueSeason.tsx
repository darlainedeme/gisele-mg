// The seasonal residue limit, with the Study options switch "Seasonal residue limit"
// (block5.residue_seasonal, off) and the biomass reading on. On Site and resource, the residues as
// cohorts: each crop's residue released at its GGCMI maturity day and usable for six calendar
// months. On Supply, what the gasifier genset burnt of each cohort, what expired and its burn by
// month, from block 6's chronological replay. After the hold: a site with no dated cohort reads not
// evaluated with its reason, a replay that fails its check reads failed, never computed, and every
// result block 6 solves on representative days carries a label, since those days hold its cohorts'
// annual total.

import { fmt } from "../components/Num";
import type { Rec } from "./common";
import { cropWords } from "./biomassReading";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const mwh = (v: unknown): string => (typeof v === "number" ? `${fmt(v / 1000, 1)} MWh` : "–");
const rows = (v: unknown): Rec[] => ((v as Rec[] | undefined) ?? []).filter((x) => x && typeof x === "object");
const leftOut = (v: unknown): string => {
  const left = rows(v);
  return left.length > 0 ? `Not evaluated: ${left.map((m) => `${String(m.crop)} ${fmt(Number(m.residue_t), 1)} t (${cropWords(String(m.reason))})`).join("; ")}. ` : "";
};
const and = (xs: string[]): string => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);

/** A table's line saying its rows were solved on representative days with the gasifier on its
 * cohorts' annual total (block 6's `fuel_case`), or nothing without the seasonal limit. */
export function FuelCaseNote({ rows: list, what }: { rows: Rec[]; what: string }) {
  const label = list.map((r) => r?.fuel_case).find((v) => typeof v === "string");
  if (typeof label !== "string") return null;
  return (
    <div className="note" data-testid="fuel-case">
      {what} are {label}.
    </div>
  );
}

/** Site and resource: the residue cohorts block 5 read, or nothing with the switch off. */
export function ResidueCohorts({ season }: { season: unknown }) {
  if (!season || typeof season !== "object") return null;
  const s = season as Rec;
  const cohorts = rows(s.cohorts);
  if (s.status === "not_evaluated") {
    return (
      <div className="note" data-testid="residue-season-note">
        The seasonal residue limit is not evaluated here: {cropWords(String(s.reason ?? "no residue cohort has a checked crop calendar date"))}. No residue is in the
        gasifier's seasonal fuel. {leftOut(s.not_evaluated)}
        {Array.isArray(s.transfers) && `The calendar's transfers: ${cropWords((s.transfers as string[]).join("; "))}.`}
      </div>
    );
  }
  return (
    <>
      <div className="tw">
        <table className="t" data-testid="residue-cohorts">
          <thead>
            <tr>
              <th>Residue cohort</th>
              <th className="n">Released</th>
              <th className="n">Usable until</th>
              <th className="n">Dry residue</th>
              <th className="n">Electricity</th>
            </tr>
          </thead>
          <tbody>
            {cohorts.map((c, i) => (
              <tr key={`${String(c.crop)}-${i}`}>
                <td>
                  {String(c.crop)}, maturity day {String(c.maturity_day)}
                  {c.clipped === true && " (clipped to the month's end)"}
                </td>
                <td className="n">{String(c.released)}</td>
                <td className="n">before {String(c.expires)}</td>
                <td className="n">{typeof c.residue_t === "number" ? `${fmt(c.residue_t, 1)} t` : "–"}</td>
                <td className="n">{mwh(c.kwh)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="note" data-testid="residue-season-note">
        The seasonal residue limit: {cropWords(String(s.note ?? ""))}. {mwh(s.kwh_year)} a year in {cohorts.length} cohort
        {cohorts.length === 1 ? "" : "s"}, from {cropWords(String(s.calendar ?? ""))}.{" "}
        {leftOut(s.not_evaluated)}
        {Array.isArray(s.transfers) && `The calendar's transfers: ${cropWords((s.transfers as string[]).join("; "))}.`}
      </div>
    </>
  );
}

/** Supply: the gasifier's cohorts as the full year burnt them, or nothing without the limit. */
export function SeasonSizing({ season }: { season: unknown }) {
  if (!season || typeof season !== "object") return null;
  const s = season as Rec;
  const cohorts = rows(s.cohorts);
  if (s.status === "failed") {
    return (
      <div className="note" data-testid="season-sizing">
        The seasonal residue limit is not shown as computed: its chronological replay failed its check ({String(s.reason ?? "no reason given")}).
      </div>
    );
  }
  if (s.status !== "computed") {
    return (
      <div className="note" data-testid="season-sizing">
        The seasonal residue limit is {String(s.note ?? "not evaluated")}
        {typeof s.reason === "string" && s.reason ? ` (${s.reason})` : ""}. {leftOut(s.not_evaluated)}
      </div>
    );
  }
  const months = (s.burnt_by_month_kwh as number[] | undefined) ?? [];
  const replay = (s.replay ?? {}) as Rec;
  const days = (s.representative_days ?? {}) as Rec;
  const solved = Array.isArray(days.results) ? (days.results as string[]) : [];
  return (
    <>
      <div className="tw">
        <table className="t" data-testid="season-sizing">
          <thead>
            <tr>
              <th>Residue cohort</th>
              <th className="n">Usable</th>
              <th className="n">Its fuel</th>
              <th className="n">Burnt</th>
              <th className="n">Expired</th>
            </tr>
          </thead>
          <tbody>
            {cohorts.map((c, i) => (
              <tr key={`${String(c.crop)}-${i}`}>
                <td>{String(c.crop)}</td>
                <td className="n">
                  {String(c.released)} to before {String(c.expires)}
                </td>
                <td className="n">{mwh(c.kwh)}</td>
                <td className="n">{mwh(c.burnt_kwh)}</td>
                <td className="n">{mwh(c.expired_kwh)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="note" data-testid="season-months">
        The gasifier by month: {months.map((v, m) => `${MONTHS[m]} ${fmt(v / 1000, 1)}`).join(", ")} MWh.{" "}
        {String(replay.note ?? "")}. {String(s.loss ?? "")}; {String(s.dung ?? "")}. {leftOut(s.not_evaluated)}
      </div>
      {solved.length > 0 && typeof days.note === "string" && (
        <div className="note" data-testid="season-representative">
          {and(solved).replace(/^./, (c) => c.toUpperCase())} {solved.length === 1 ? "is" : "are"} {days.note}.
        </div>
      )}
    </>
  );
}
