// The batch on the Portfolio page: a batch's sites in one table, the map coloured by how each run
// ended, and the gap per connection against the clearing threshold and the two reference lines. It
// reads the table the API builds from the batch's runs and recomputes nothing but the threshold's
// column.
//
// A site clears only against a threshold. The threshold is an editable assumption, the country's
// RBF per connection by default; Mozambique has none on record, so the column says "no threshold on
// record" and never marks a site as clearing. The threshold and Nigeria's DARES lines (USD 350 and
// 600, tagged R) are subsidies per connection, so the chart, the reference column and the clearing
// column read the same quantity; the capital gap per connection is its own column.
//
// Every site on one basis. The figures are at each site's own affordable tariff, the verdict's kind
// beside them, the tariff where price and uptake also meet in its own column and marked on the
// chart, the cost-reflective tariff kept, and a flag where solar home systems cost less per
// household (a lower service level, a flag only).

import { useEffect, useMemo, useState } from "react";
import { ScatterplotLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { api } from "../api";
import { COUNTRY } from "../countries";
import {
  NO_THRESHOLD,
  BEFORE_MARK,
  BEFORE_NOTE,
  SUBSIDY_LABEL,
  SHS_NOTE,
  SHS_ELIGIBILITY_NOTE,
  ENGINE_NOTE,
  engineText,
  clearsLabel,
  fixedPointTariff,
  minutes,
  num,
  outcomeText,
  parseThreshold,
  referenceBand,
  shsFlag,
  shsNote,
  statusText,
  text,
  winnerText,
  type Lens,
} from "../batch";
import { TagChip, fmt, fmtCount, fmtGrouped } from "../components/Num";
import { useNarrativeExtra } from "../narrativeExtra";
import { Block, Headline, ScrollBox, Tile } from "../components/ui";
import { portfolioAnswer } from "../answers";
import type { PageProps } from "../App";
import type { BatchRow, BatchSummary, BatchTable } from "../types";
import { Legend, usePageMap } from "./maps";
import { SubsidyChart } from "../components/SubsidyChart";
import { SHORTFALL_LABEL, anyBeforeGrant, rowBeforeGrant, rowFigure } from "../grant";
import { PortfolioZip } from "../components/PortfolioZip";
import { SpvPanel } from "../components/PortfolioSpv";
import { RwiLicence } from "../components/RwiLicence";

/** The batches and the one on screen, shared by Sites on one basis and Programme, so a batch picked
 * on one tab is the batch of the other. */
export interface BatchState {
  batches: BatchSummary[] | null;
  id: string;
  setId: (id: string) => void;
  table: BatchTable | null;
  error: string | null;
}

export function useBatch(): BatchState {
  const [batches, setBatches] = useState<BatchSummary[] | null>(null);
  const [id, setId] = useState("");
  const [table, setTable] = useState<BatchTable | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    api
      .batches()
      .then(({ batches }) => {
        if (!live) return;
        setBatches(batches);
        setId((x) => x || batches[0]?.batch_id || "");
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    if (!id) return;
    let live = true;
    setTable(null);
    setError(null);
    api
      .batch(id)
      .then((t) => live && setTable(t))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [id]);
  return { batches, id, setId, table, error };
}

// the five countries' names live in ../countries, which pages read without this page's API
export { COUNTRY };

/** A batch's country as the picker names it: its name, the code where it has none, or "several
 * countries" where its sites differ. */
export function batchCountry(x: Pick<BatchSummary, "iso3">): string | null {
  if (x.iso3 === undefined) return null;
  return x.iso3 === null ? "several countries" : (COUNTRY[x.iso3] ?? x.iso3);
}

/** The batch on screen, as a choice of every batch, each with its country. */
export function BatchPicker({ b }: { b: BatchState }) {
  return (
    <label className="row" style={{ gap: 8 }}>
      <span>Batch</span>
      <select value={b.id} onChange={(e) => b.setId(e.target.value)} aria-label="batch">
        {(b.batches ?? []).map((x) => (
          <option key={x.batch_id} value={x.batch_id}>
            {x.batch_id}
            {batchCountry(x) ? ` · ${batchCountry(x)}` : ""} · {x.runs} runs, {x.done} done, {x.failed} failed
          </option>
        ))}
      </select>
    </label>
  );
}

/** No batch yet: the tool that plans and runs one isn't in this repository. */
export function NoBatch({ b }: { b: BatchState }) {
  if (b.batches === null && !b.error) return <p className="note">Reading the batches…</p>;
  if (b.batches !== null && b.batches.length === 0) {
    return (
      <Block title="Batches">
        <p className="note">No batch has run yet. The launcher on this page comes later.</p>
      </Block>
    );
  }
  return null;
}

export function BatchSection({ setMap, b }: { setMap: PageProps["setMap"]; b: BatchState }) {
  const { batches, table, error } = b;
  const [lens, setLens] = useState<Lens>("planner");
  const [field, setField] = useState("");

  const userThreshold = parseThreshold(field);
  const threshold = userThreshold ?? table?.threshold.value ?? null;
  const refs = useMemo(() => (table?.references ?? []).map((r) => r.value), [table]);
  const rows = table?.rows ?? [];

  const layers = useMemo(() => {
    const pts = rows.filter((r) => num(r, "lon") !== null && num(r, "lat") !== null);
    if (!pts.length) return [];
    return [
      new ScatterplotLayer<BatchRow>({
        id: "batch-sites",
        data: pts,
        getPosition: (r) => [num(r, "lon") as number, num(r, "lat") as number],
        getFillColor: (r) => (r.status === "done" ? [0, 114, 178, 220] : r.status === "failed" ? [213, 94, 0, 220] : [150, 140, 130, 200]),
        getRadius: 7,
        radiusUnits: "pixels",
        stroked: true,
        getLineColor: [255, 255, 255, 230],
        lineWidthMinPixels: 1,
        pickable: true,
      }),
    ];
  }, [rows]);
  const legend = useMemo(
    () =>
      rows.length ? (
        <Legend
          title="Batch sites"
          items={[
            ["run done", "rgb(0,114,178)", "dot"],
            ["failed", "rgb(213,94,0)", "dot"],
            ["not finished", "rgb(150,140,130)", "dot"],
          ]}
        />
      ) : undefined,
    [rows.length],
  );
  usePageMap(setMap, layers, null, legend, {
    tooltip: (info: PickingInfo) => {
      const r = info.object as BatchRow | undefined;
      if (!r || info.layer?.id !== "batch-sites") return null;
      const sub = rowFigure(r, lens);
      const word = rowBeforeGrant(r, lens) ? SHORTFALL_LABEL : "grant";
      return [`${r.name ?? `site ${r.n}`} (${text(r, "province") ?? "no province"})`, statusText(r), sub === null ? "" : `${word} at the affordable tariff USD ${fmt(sub)} per connection, present value (${lens})`]
        .filter(Boolean)
        .join("\n");
    },
  });

  const subs = rows
    .filter((r) => r.status === "done")
    .map((r) => rowFigure(r, lens))
    .filter((v): v is number => v !== null);
  // the finding sentence's figures, from what the tab already reads
  useNarrativeExtra(
    "portfolio/sites-on-one-basis",
    table && subs.length
      ? { n_sites: fmtGrouped(subs.length), batch_name: table.batch_id, min_usd: fmtGrouped(Math.min(...subs)), max_usd: fmtGrouped(Math.max(...subs)) }
      : null,
  );
  if ((batches === null && !error) || (batches !== null && batches.length === 0)) return <NoBatch b={b} />;
  const s = table?.summary ?? null;
  return (
    <>
    {table && (
      <Headline
        tiles={
          <>
            <Tile
              label="sites done"
              value={s ? `${String(s.done ?? "–")} of ${String(s.sites ?? rows.length)}` : null}
              notag
              sub={s?.median_wall_s !== null && s?.median_wall_s !== undefined ? `${minutes(Number(s.median_wall_s))} min a site at the median` : undefined}
            />
            <Tile
              label="USD per connection at each site's affordable tariff, present value"
              value={subs.length ? `${fmt(Math.min(...subs))} to ${fmt(Math.max(...subs))}` : null}
              tag="default"
            />
            <Tile label="Nigeria's DARES grants per connection, for reading only" value={refs.length ? refs.map((v) => fmt(v)).join(" and ") : null} unit="USD" tag="reference" />
          </>
        }
      >
        {portfolioAnswer(lens)}
      </Headline>
    )}
    {/* the index's credit once on the page */}
    {table && <RwiLicence where />}
    <Block
      title="Batch: every site of a run in one table"
      how={`Every site on one basis: ${SUBSIDY_LABEL.toLowerCase()}, the same quantity as the reference lines, Nigeria's DARES grants, drawn for reading only. A site clears when it is at or below the threshold. The verdict column says what the site's own pages conclude, on the engine the Sizing column names: block 6's quick sizing unless the batch shortlists the site for MicroGridsPy. Where price and uptake also meet at a higher tariff, that tariff has its own column and a ◆ on the chart.${
        table && threshold === null ? ` ${table.threshold.basis}. With ${NO_THRESHOLD}, no site is marked as clearing.` : ""
      }`}
    >
      <div className="row" style={{ gap: 16, flexWrap: "wrap" }}>
        <BatchPicker b={b} />
        <span className="seg">
          {(["planner", "investor"] as Lens[]).map((l) => (
            <button key={l} className={lens === l ? "on" : ""} aria-pressed={lens === l} onClick={() => setLens(l)}>
              {l === "planner" ? "Planner" : "Investor"}
            </button>
          ))}
        </span>
        {table && (
          <a className="btn" href={api.batchCsvUrl(table.batch_id, userThreshold)} download>
            CSV
          </a>
        )}
        {table && (
          <PortfolioZip
            batchId={table.batch_id}
            lens={lens}
            threshold={userThreshold}
            ranked={rows.filter((r) => r.status === "done" && rowFigure(r, lens) !== null).length}
          />
        )}
      </div>
      {error && <div className="error">{error}</div>}
      {!table && !error && <p className="note">Reading the batch's runs…</p>}
      {table && (
        <>
          <div className="row" style={{ gap: 10, flexWrap: "wrap" }} data-testid="batch-threshold">
            <span>
              Clearing threshold <TagChip tag={userThreshold !== null ? "user" : table.threshold.tag} />{" "}
              {userThreshold !== null ? `USD ${fmt(userThreshold)} per connection` : table.threshold.label}
            </span>
            <label className="row" style={{ gap: 6 }}>
              <span className="note">your threshold, USD per connection</span>
              <input value={field} onChange={(e) => setField(e.target.value)} inputMode="decimal" style={{ width: 90 }} aria-label="clearing threshold" placeholder="none" />
            </label>
          </div>
          <SubsidyChart rows={rows} refs={refs} threshold={threshold} lens={lens} />
          {/* rows computed before the grant headline are read on their shortfall */}
          {anyBeforeGrant(rows, lens) && (
            <p className="note" data-testid="before-grant">
              {BEFORE_NOTE}
            </p>
          )}
          <ScrollBox label="Every site of the batch">
            <table className="t" data-testid="batch-table">
              <thead>
                <tr>
                  <th>#</th>
                  <th>Settlement</th>
                  <th>Province</th>
                  <th className="n">Buildings</th>
                  <th className="n">km to transmission lines (DRE Atlas)</th>
                  <th>Run</th>
                  <th className="n">Minutes</th>
                  <th>Verdict</th>
                  <th title={ENGINE_NOTE}>Sizing</th>
                  <th className="n">Affordable tariff, USD/kWh</th>
                  <th className="n" title={SUBSIDY_LABEL}>
                    Grant per connection at it, USD (present value)
                  </th>
                  <th>
                    Against <TagChip tag="reference" />
                  </th>
                  <th>Clears</th>
                  <th className="n">Cost-covering tariff, USD/kWh</th>
                  <th className="n">Cost-reflective tariff, USD/kWh</th>
                  <th className="n">Connections at the affordable tariff</th>
                  <th className="n">Capital gap per connection, USD</th>
                  <th className="n">Cost per connection, USD</th>
                  <th title={rows.some((r) => r[`shs_eligibility@${lens}`] !== undefined) ? SHS_ELIGIBILITY_NOTE : SHS_NOTE}>Solar home systems</th>
                  <th>Cheaper of grid and mini-grid</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const gap = num(r, `capital_gap_at_affordable_usd@${lens}`);
                  const tariff = num(r, `affordable_tariff_usd_kwh@${lens}`);
                  const sub = rowFigure(r, lens);
                  const before = rowBeforeGrant(r, lens);
                  const cpc = num(r, `cost_per_connection_at_affordable_usd@${lens}`);
                  const meets = fixedPointTariff(r, lens);
                  const cr = num(r, `cost_reflective_usd_kwh@${lens}`);
                  const conns = num(r, `connections_at_affordable@${lens}`);
                  // the table scrolls in its own box: a short label keeps to one line, a status to
                  // two, and the protected-area note to two at its width
                  return (
                    <tr key={r.n} className={r.status === "failed" ? "sub" : undefined}>
                      <td>{r.n}</td>
                      <td>
                        <span className="nw">{r.name ?? "unnamed"}</span>
                        <div className="note">{text(r, "dre_id") ?? (r.deliberate_failure ? "deliberate failure" : "")}</div>
                        {protectedText(r) && (
                          <div className="note warn" data-testid="inside-protected" style={{ minWidth: "38ch" }}>
                            {protectedText(r)}
                          </div>
                        )}
                      </td>
                      <td className="nw">{text(r, "province") ?? ""}</td>
                      <td className="n">{num(r, "atlas_buildings") === null ? "" : fmt(num(r, "atlas_buildings") as number)}</td>
                      <td className="n">{num(r, "atlas_grid_km") === null ? "not assessed" : fmt(num(r, "atlas_grid_km") as number, 1)}</td>
                      <td>
                        <span className="two" style={{ minWidth: "24ch" }}>
                          {statusText(r)}
                        </span>
                      </td>
                      <td className="n">{minutes(num(r, "wall_s"))}</td>
                      <td className="nw">{outcomeText(r, lens)}</td>
                      <td className="nw">{engineText(r, lens)}</td>
                      <td className="n">{tariff === null ? "" : fmt(tariff, 3)}</td>
                      <td className="n">{sub === null ? "" : `${fmt(sub)}${before ? BEFORE_MARK : ""}`}</td>
                      <td className="nw">{referenceBand(sub, refs)}</td>
                      <td className="nw">{clearsLabel(r, lens, threshold)}</td>
                      <td className="n">{meets === null ? "" : `◆ ${fmt(meets, 3)}`}</td>
                      <td className="n">{cr === null ? "" : fmt(cr, 3)}</td>
                      <td className="n">{conns === null ? "" : fmtCount(conns)}</td>
                      <td className="n">{gap === null ? "" : fmt(gap)}</td>
                      <td className="n">{cpc === null ? "" : fmt(cpc)}</td>
                      <td className="nw" title={shsFlag(r, lens) ? shsNote(r, lens) : undefined}>
                        {shsFlag(r, lens)}
                      </td>
                      <td className="nw">{winnerText(r, lens)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </ScrollBox>
        </>
      )}
    </Block>
    {table?.spv && <SpvPanel spv={table.spv} />}
    </>
  );
}

// the site inside a protected area: its name, and how much of the site, so a batch's readers see
// which sites a land check rules the plot out of
export function protectedText(r: Record<string, unknown>): string | null {
  const names = typeof r.inside_protected_area === "string" ? r.inside_protected_area : "";
  if (!names) return null;
  const share = typeof r.protected_share === "number" ? r.protected_share : null;
  const part = share === null ? "" : share >= 0.995 ? ", the whole site" : `, ${Math.round(share * 100)}% of the site`;
  return `inside a protected area: ${names}${part}`;
}
