// Context, Served today: one sentence on how a building is judged served, and a value no dataset
// gives yet read plainly, as on Country and region. The block's rows and the share lit come from
// block 1, unchanged.

import { TagChip, fmtValue } from "../components/Num";
import type { Value } from "../types";

export const NOT_AVAILABLE = "Not yet available";

/** What a missing value means to a reader, from the server's note: never the milestone, the mirror
 * or a registration, which are internal. */
export function plainMissing(note: string | null | undefined): string {
  const n = note ?? "";
  if (/no country data source|for this country|country's/i.test(n)) return "No dataset gives this value for this country yet.";
  if (/mirror|registration|not (yet )?(read|loaded|downloaded)/i.test(n)) return "The tool has no copy of this dataset yet.";
  if (/user upload/i.test(n)) return "This dataset can only come from a file you add.";
  if (/unverified|not checked/i.test(n)) return "No checked source gives this value yet.";
  return "Not worked out for this site yet.";
}

/** A value no dataset gives yet: the words in the body's type and the empty tag ring, with what it
 * means on the line under them, so a phone reads it without a hover. */
export function MissingValue({ note }: { note: string | null | undefined }) {
  return (
    <span className="txt missing" data-testid="missing-value">
      {NOT_AVAILABLE} <TagChip tag={null} />
      <small className="missing-why" data-testid="missing-why">
        {plainMissing(note)}
      </small>
    </span>
  );
}

/** Whether a row holds no value: not computed yet, or unavailable for this site. */
export const isMissing = (v: Value<unknown>): boolean => v.status !== "computed" || v.value == null;

/** The one sentence on how a building is judged served today, with the run's own reach and
 * threshold and their tags ("explain in one sentence how a building is judged as served"). */
export function ServedLead({ drop }: { drop: Value<unknown> | null | undefined }) {
  const reach = drop && drop.status === "computed" && typeof drop.value === "number" ? drop : null;
  return (
    <p className="served-lead" data-testid="served-lead">
      A building counts as served today where it is lit at night and a power line or mini-grid lies within{" "}
      {reach ? (
        <>
          <span className="num">{fmtValue(reach.value, reach.unit)}</span> <TagChip tag={reach.tag} />
        </>
      ) : (
        "reach"
      )}{" "}
      of it. It is a warning to verify on the ground, not a count of customers, and a dark building is never called unserved for
      being dark.
    </p>
  );
}
