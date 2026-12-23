// The portfolio SPV on the Portfolio page: one loan for the batch's sites that ran with
// block9.finance_structure = portfolio, sized on their cash pooled within each joint path, beside
// the sum of each site sized alone on the same terms. The table's `spv` key is block 9's `spv.pool`
// record as the API built it; this reads it and computes nothing.
//
// The cash screen counts the complete paths with a year short of the service; it is never a legal
// default.

import { TagChip, fmt } from "./Num";
import { Block, Tile } from "./ui";

type Rec = Record<string, unknown>;

const num = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);

export const SPV_HOW =
  "The batch's sites that ran with block9.finance_structure = portfolio, as one borrower. Their cash flows available for debt service are summed within each joint path (draw i at every site, one study seed), the SPV's shared overhead comes off once, and the loan is sized as single-site project finance sizes one: the P90 cash flow over the minimum cover each year of the tenor, interest paid in cash, capped at the sites' debt-share caps together. Each site alone, on its own paths and the same terms, is summed beside it. Run a batch this way with the assumption block9.finance_structure = portfolio.";

export function SpvPanel({ spv }: { spv: Rec }) {
  if (spv.status !== "computed") {
    return (
      <Block title="Portfolio SPV" how={SPV_HOW}>
        <div className="note" data-testid="spv-not-assessed">
          Not assessed: {String(spv.reason ?? "")}.
        </div>
      </Block>
    );
  }
  const pooled = (spv.pooled ?? {}) as Rec;
  const single = (spv.single_sites ?? {}) as Rec;
  const terms = (spv.terms ?? {}) as Rec;
  const bySite = (single.by_site ?? []) as Rec[];
  const draws = Number(spv.draws ?? 0);
  const diff = num(spv.difference_usd);
  const placeholders = (spv.placeholders ?? []) as string[];
  const rate = num(terms.debt_rate_nominal);
  return (
    <Block title="Portfolio SPV" how={SPV_HOW}>
      <div className="tiles">
        <Tile
          label="Debt, the sites pooled"
          value={num(pooled.debt_usd)}
          unit="USD"
          digits={0}
          tag="default"
          sub={
            <>
              {String(spv.sites ?? "")} sites, one loan
              {pooled.capped ? <span data-testid="spv-capped">, capped at the debt share</span> : null}
            </>
          }
        />
        <Tile label="Debt, each site alone, summed" value={num(single.debt_usd)} unit="USD" digits={0} tag="default" sub="the same terms, each on its own paths" />
        <Tile
          label="Pooled minus summed"
          value={diff}
          unit="USD"
          digits={0}
          tag="default"
          sub={<span data-testid="spv-order">either can be larger: the P90 of a sum is not the sum of the P90s</span>}
        />
        <Tile
          label="Paths short of the service"
          value={num(pooled.short_paths)}
          unit={`of ${draws}`}
          digits={0}
          tag="default"
          sub={`each site alone: ${String(single.short_paths ?? "")} of ${draws}. A cash screen at a cover of 1.0, never a default`}
        />
        <Tile label="Reserve funded at close" value={num(pooled.dsra_usd)} unit="USD" digits={0} tag="default" sub={`${String(terms.dsra_months ?? "")} months of the first year's service`} />
      </div>
      <div className="note" data-testid="spv-terms">
        One loan over {String(terms.tenor_years ?? "")} years at {rate === null ? "" : `${fmt(rate * 100, 2)}%`} nominal, sized to a debt cover of {String(terms.dscr_target ?? "")}{" "}
        on the P90 of {draws} joint paths. The P90 cover's lowest year is {num(pooled.dscr_p90_min) === null ? "not applicable" : fmt(num(pooled.dscr_p90_min) as number, 2)}.
      </div>
      <div className="note" data-testid="spv-paths">{String(spv.paths ?? "")}.</div>
      <table className="t" data-testid="spv-sites">
        <thead>
          <tr>
            <th>Site</th>
            <th className="n">Debt alone, USD</th>
            <th>Capped</th>
          </tr>
        </thead>
        <tbody>
          {bySite.map((s) => (
            <tr key={String(s.site)}>
              <td>{String(s.site)}</td>
              <td className="n">{num(s.debt_usd) === null ? "" : fmt(num(s.debt_usd) as number)}</td>
              <td>{s.capped ? "yes" : "no"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="note" data-testid="spv-placeholders">
        Placeholders <TagChip tag="default" />
        <ul>
          {placeholders.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      </div>
    </Block>
  );
}
