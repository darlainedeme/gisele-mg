// Electric cooking's coincident draw against the plant, block 6's `ecooking_draw` record, a report
// beside the sizing that sizes nothing. It screens the cookers alone against the plant's nameplate,
// so what it does not assess stays on screen in every state. Absent while
// block6.ecooking_draw_check is off, the default.

import { Num } from "../components/Num";
import { Block, Callout } from "../components/ui";
import { at, str, val, type Rec } from "./common";

export function EcookingDraw({ b }: { b: unknown }) {
  const r = at(b, "ecooking_draw") as Rec | undefined;
  if (!r) return null;
  if (str(r, "status") === "not_evaluated") {
    return (
      <div className="note" data-testid="ecooking-draw-off">
        Electric cooking's coincident draw is not checked: {str(r, "reason")}.
      </div>
    );
  }
  const flag = str(r, "flag");
  return (
    <Block title="Electric cooking's coincident draw, against nameplate" how={str(r, "rule") ?? ""}>
      {flag && (
        <Callout>
          <span data-testid="ecooking-draw-flag">{flag}.</span> A report: the sizes stay on hourly means.
        </Callout>
      )}
      <div className="tw">
        <table className="t" data-testid="ecooking-draw">
          <tbody>
            <tr><th>Cooking participants</th><td className="n"><Num v={val(r, "participants")} digits={1} /></td></tr>
            <tr><th>Each cooker's input power</th><td className="n"><Num v={val(r, "device_kw")} digits={2} /></td></tr>
            <tr><th>Share drawing at once</th><td className="n"><Num v={val(r, "coincidence")} digits={2} /></td></tr>
            <tr><th>Coincident draw</th><td className="n"><Num v={val(r, "draw_kw")} digits={1} /></td></tr>
            <tr><th>Battery inverter-charger, nameplate</th><td className="n"><Num v={val(r, "inverter_kw")} digits={1} /></td></tr>
            <tr><th>Firm nameplate, with the generators</th><td className="n"><Num v={val(r, "firm_kw")} digits={1} /></td></tr>
          </tbody>
        </table>
      </div>
      <div className="note" data-testid="ecooking-draw-not-assessed">
        The cookers alone against the plant&apos;s nameplate. {cap(str(r, "not_assessed"))}.
      </div>
      <div className="note" data-testid="ecooking-draw-sizes">It sizes {str(r, "sizes")}.</div>
    </Block>
  );
}

const cap = (t: string | null | undefined) => (t ? t.charAt(0).toUpperCase() + t.slice(1) : "");
