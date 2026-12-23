// The headline per connection is the grant per connection, block 9's capital gap in present value
// with the operating subsidy's where the running costs are not covered, on both lenses. The tariff
// gap per connection is shown beside it, labelled as the present value of the tariff shortfall on
// billed sales, never called a grant, a subsidy or a funding need. Every page reads the two figures
// through this one helper, the twin of `gisele.api.affordability.per_connection`: a point stored
// before the grant headline (affordability/23) carries the shortfall alone, so a page shows it
// under its label, no grant figure, and the line that a new run gives the grant.

export const GRANT_LABEL = "Grant per connection";
export const SHORTFALL_LABEL = "the present value of the tariff shortfall on billed sales";
export const SHORTFALL_LABEL_CAP = "The present value of the tariff shortfall on billed sales";
// the twin of `gisele.api.affordability.BEFORE_GRANT`
export const BEFORE_GRANT =
  "This study was computed before the grant headline, so it shows only the present value of the tariff shortfall on billed sales. A new run gives the grant per connection.";
// the same in one line where the figure beside it already carries the shortfall's label (the
// Business verdict, which must fit one screen)
export const BEFORE_GRANT_SHORT = "Computed before the grant headline; a new run gives the grant per connection.";

export interface PerConnection {
  grant: number | null; // the headline; null where not reachable or not computed
  shortfall: number | null; // the present value of the tariff shortfall on billed sales
  beforeGrant: boolean; // a point stored before the grant headline: the shortfall alone
}

function n(v: unknown): number | null {
  // a bare number, or a stored value's `{value}` as the pages' `num` reads it
  if (v && typeof v === "object" && "value" in v) v = (v as { value: unknown }).value;
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** The figures per connection at a stored point (an affordability point, a curve row, the
 * least-subsidy record or its `unbounded`). */
export function perConnection(point: unknown): PerConnection {
  const p = point && typeof point === "object" ? (point as Record<string, unknown>) : null;
  return {
    grant: n(p?.grant_per_connection_usd),
    shortfall: n(p?.subsidy_pv_per_connection_usd),
    beforeGrant: !!p && Object.keys(p).length > 0 && !("grant_per_connection_usd" in p),
  };
}

/** The figure that heads a point: the grant, or before the grant the shortfall. */
export function headlineFigure(pc: PerConnection): number | null {
  return pc.beforeGrant ? pc.shortfall : pc.grant;
}

/** The label of the figure that heads a point, capitalised for a tile. */
export function headlineLabel(pc: PerConnection): string {
  return pc.beforeGrant ? `${SHORTFALL_LABEL_CAP}, per connection` : GRANT_LABEL;
}

/** Whether a batch row's lens was computed before the grant headline: its `before_grant` flag,
 * or a row from a table built before the grant column (portfolio table 6 and earlier). */
export function rowBeforeGrant(row: Record<string, unknown>, lens: string): boolean {
  return row[`before_grant@${lens}`] === true || !(`grant_at_affordable_usd@${lens}` in row);
}

/** The figure a batch row is ranked, cleared, charted and summed on under a lens, the twin
 * of `gisele.api.portfolio.row_figure`: the grant at the site's affordable tariff, or on a
 * run computed before the grant its shortfall, which `rowBeforeGrant` labels. */
export function rowFigure(row: Record<string, unknown>, lens: string): number | null {
  return rowBeforeGrant(row, lens) ? n(row[`subsidy_at_affordable_usd@${lens}`]) : n(row[`grant_at_affordable_usd@${lens}`]);
}

/** Whether any finished row of a batch was computed before the grant headline on a lens. */
export function anyBeforeGrant(rows: Record<string, unknown>[], lens: string): boolean {
  return rows.some((r) => r.status === "done" && rowBeforeGrant(r, lens));
}
