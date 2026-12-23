// A wired switch's shown input (Study options): its value as its Assumptions row holds it,
// with a link to the row and, once the user has entered one, the line the switch carries.

import { pct } from "../pages/common";
import type { AssumptionRow } from "../types";

/** An input's value as its Assumptions row holds it, with a link to the row: a share as a
 * percentage, as the board writes the reliability target ("Unmet energy 5 %"). */
export function RowValue({
  label,
  row,
  onOpen,
  edited,
}: {
  label: string;
  row: AssumptionRow | undefined;
  onOpen: () => void;
  edited?: string;
}) {
  const v = row?.value;
  const shown = typeof v === "number" ? (row?.unit?.startsWith("share") ? pct(v, 1) : String(v)) : "–";
  return (
    <span className="usd rowvalue">
      {label} {shown}{" "}
      <button className="link" onClick={onOpen} title={row ? `${row.key}, on its Assumptions row` : undefined}>
        in Assumptions
      </button>
      {edited && row?.edited ? (
        <span className="note rowvalue-note" data-testid="rowvalue-edited">
          {edited}
        </span>
      ) : null}
    </span>
  );
}
