// "Everyone connects from year N". The notice Demand, Supply and the report show while it is on:
// the system is sized for the whole community, and who would choose to connect at the offer, still
// computed, is printed beside it, never enforced.

import { Num } from "../components/Num";
import { Callout } from "../components/ui";
import type { BundleResult, EveryoneConnects } from "../types";

/** The bundle's "Everyone connects" record, or null while it is off (or on an older run). */
export function everyoneOf(r: BundleResult | null | undefined): EveryoneConnects | null {
  const e = r?.everyone_connects;
  return e && typeof e.from_year === "number" && e.from_year >= 1 ? e : null;
}

export function EveryoneNotice({ r }: { r: BundleResult | null | undefined }) {
  const e = everyoneOf(r);
  const c = r?.connection_override;
  if (!e && !c) return null;
  return (
    <Callout kind="info">
      {c && <span data-testid="connection-override-notice"><b>{c.notice}</b> The chosen share is <Num v={c.share} />{e ? ` until year ${e.from_year}, when every household connects.` : <>. Left to choose at this offer, <Num v={c.would_connect_share} /> would connect.</>} </span>}
      {e &&
      <span data-testid="everyone-notice">
        <b>{e.notice}</b> Left to choose at this offer, <Num v={e.would_connect} digits={0} bare /> households would connect (
        <Num v={e.would_connect_share} />
        ); the system is sized for every household from year {e.from_year}.
      </span>}
    </Callout>
  );
}
