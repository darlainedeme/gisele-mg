// The hydro screening reading: on Site and resource's Water tab, block 5's reading with the Study options switch "Hydro
// reading" (block5.hydro_option) on. Overture's mapped streams within 5 km and the largest fall along each on GLO-30, a
// screening flag: a mapped head on a surface model, never a surveyed one, no flow and no kW. The reaches with their
// discharge, the confirm button and the sizing come with RiverATLAS.

import { TagChip } from "../components/Num";
import { Block, Callout, ScrollBox } from "../components/ui";
import { at, type Rec } from "./common";
import { riverWords } from "./hydroReaches";

/** The reading's outcome; a reading stored before it had one (the first head, never merged) reads from its flag. */
export function hydroStatus(r: Rec): string {
  if (typeof r.status === "string") return r.status;
  return (r.flag as Rec | undefined)?.value === true ? "flagged" : "below_threshold";
}

/** Block 5's hydro reading, or null when the switch was off (or the run is older). */
export function hydroOf(b5: unknown): Rec | null {
  const h = at(b5, "hydro");
  return h && typeof h === "object" ? (h as Rec) : null;
}

const cap = (s: string): string => s.charAt(0).toUpperCase() + s.slice(1);

const n = (v: unknown, digits = 0): string =>
  typeof v === "number" ? v.toLocaleString("en-GB", { maximumFractionDigits: digits, minimumFractionDigits: digits }) : "–";

function StreamRow({ s }: { s: Rec }) {
  return (
    <tr data-stream={String(s.name ?? "")}>
      <td>
        {s.name ? <b>{String(s.name)}</b> : <i>unnamed</i>}, a {String(s.stream_class)}
      </td>
      <td className="n">{n(s.distance_m)} m</td>
      <td className="n">{n(s.length_m)} m</td>
      <td className="n">
        {typeof s.fall_m === "number" ? `${n(s.fall_m, 1)} m over ${n(s.over_m)} m` : "not read"}
        {s.passes === true && <TagChip tag="proxy" />}
      </td>
    </tr>
  );
}

export function HydroReading({ b5 }: { b5: unknown }) {
  const r = hydroOf(b5);
  if (!r) {
    return (
      <Callout kind="info">
        Hydro isn't read on this run. "Hydro reading" in Study options reads the mapped streams near the site and how far they fall.
      </Callout>
    );
  }
  const streams = ((r.streams as Rec[] | undefined) ?? []).filter((s) => s && typeof s === "object");
  const flag = (r.flag ?? {}) as Rec;
  const near = (r.near_threshold ?? {}) as Rec;
  const flow = (r.flow ?? {}) as Rec;
  const status = hydroStatus(r);
  const skipped = [
    typeof r.intermittent === "number" && r.intermittent > 0 ? `${r.intermittent} marked intermittent` : null,
    typeof r.polygons === "number" && r.polygons > 0 ? `${r.polygons} river drawn as an area (a low-head case)` : null,
  ].filter(Boolean);
  return (
    <Block
      title="Micro-hydro: mapped streams and their fall"
      how={
        <>
          {String(r.source ?? "")}. {String(r.note ?? "")}. Every setting is a placeholder until it is validated.
        </>
      }
    >
      {/* the table and its notes in one box that scrolls, the part's last; the reading's flag opens
         the box, so the part keeps to one screen under the longer sentence of the second pass */}
      <ScrollBox label="The streams near the site">
        {status === "not_evaluated" ? (
          <div className="note" data-testid="hydro-flag" data-status={status}>
            <b>Not evaluated</b>: {riverWords(String(r.reason ?? "an input is missing"))}. It is neither a stream to look at nor a sign
            that there is none, and the next run reads it again.
          </div>
        ) : (
          <div className="note" data-testid="hydro-flag" data-status={status}>
            {status === "flagged" ? "A stream to look at: " : "No stream to look at: "}
            {riverWords(String(flag.note ?? ""))}.
          </div>
        )}
        {near.value === true && (
          <div className="note" data-testid="hydro-near">
            {cap(riverWords(String(near.note ?? "near the threshold, survey needed")))}. <TagChip tag="default" />
          </div>
        )}
        {streams.length > 0 && (
          <div className="tw">
            <table className="t" data-testid="hydro-streams">
              <thead>
                <tr>
                  <th>Stream</th>
                  <th className="n">From the outline</th>
                  <th className="n">Within {n(r.radius_km)} km</th>
                  <th className="n">Largest fall</th>
                </tr>
              </thead>
              <tbody>
                {streams.map((s, i) => (
                  <StreamRow key={`${String(s.name ?? "")}-${i}`} s={s} />
                ))}
              </tbody>
            </table>
          </div>
        )}
        {skipped.length > 0 && <div className="note">Not read: {skipped.join("; ")}.</div>}
        <div className="note" data-testid="hydro-flow">
          No flow and no power: {riverWords(String(flow.note ?? ""))}. A mapped head is not a surveyed one, and nothing is sized on it.
        </div>
      </ScrollBox>
    </Block>
  );
}
