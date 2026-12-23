// MicroGridsPy's status chip and the banner of the preview-first design: where its sizing of the
// verdict's point is, with the time, and both values with what changed when it moves a headline by
// more than 3% or turns the loop's outcome.

import { useEffect, useState, type ReactNode } from "react";
import { fmt } from "./Num";
import { chipText, type Figure, type Sizing } from "../sizing";

export function SizingChip({ s }: { s: Sizing }): ReactNode {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (s.state !== "running") return;
    setNow(Date.now());
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [s.state]);
  if (s.state === "absent") return null;
  const cls = s.state === "done" || s.state === "engine" ? "done" : s.state;
  return (
    <span className={`chipstep sizing ${cls} ${s.state}`} role="status" data-testid="mgpy-chip" data-state={s.state} title={s.note}>
      <span className="dot" />
      {chipText(s, now)}
    </span>
  );
}

function value(f: Figure, which: "preview" | "mgpy"): string {
  const x = which === "preview" ? f.preview : f.mgpy;
  return x === null ? "–" : `${fmt(x, f.digits)} ${f.unit}`;
}

/** Both values and what changed: the figures beyond 3% and a turned outcome. */
export function SizingBanner({ s, onRerun }: { s: Sizing; onRerun?: () => void }): ReactNode {
  if (s.state !== "done" || !s.banner) return null;
  const moved = s.figures.filter((f) => f.overBanner);
  const flips = s.outcome?.flips === true;
  return (
    <div className="callout banner" data-testid="mgpy-banner" data-flips={flips ? "yes" : "no"}>
      <div>
        <b>MicroGridsPy's sizing {flips ? "turns the verdict" : "moves the verdict's figures"}.</b> Its numbers replace the preview's
        {s.tariff !== null ? ` at USD ${fmt(s.tariff, 3)}/kWh` : ""}; the preview's are kept here beside them.
      </div>
      <div className="tw">
        <table className="t">
          <thead>
            <tr>
              <th>What changed</th>
              <th className="n">Preview</th>
              <th className="n">MicroGridsPy</th>
              <th className="n">Change</th>
            </tr>
          </thead>
          <tbody>
            {flips && s.outcome && (
              <tr>
                <td>The loop's outcome</td>
                <td className="n">{s.outcome.preview}</td>
                <td className="n">{s.outcome.mgpy}</td>
                <td className="n">turns</td>
              </tr>
            )}
            {moved.map((f) => (
              <tr key={f.key}>
                <td>{f.quantity}</td>
                <td className="n">{value(f, "preview")}</td>
                <td className="n">{value(f, "mgpy")}</td>
                <td className="n">{f.change === null ? "–" : `${f.change > 0 ? "+" : ""}${fmt(f.change * 100, 1)}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {flips && s.outcome && <div>{s.outcome.statement}</div>}
      {flips && onRerun && (
        <div>
          <button className="primary" onClick={onRerun} data-testid="rerun-mgpy">
            Add the loop on the detailed sizing to the run
          </button>{" "}
          <span className="note">The next run sizes every pass of the loop with MicroGridsPy, minutes rather than seconds. It is counted on the Run button at the top.</span>
        </div>
      )}
      {flips && !onRerun && s.rerunNote && (
        <div className="note" data-testid="rerun-withheld">
          {s.rerunNote}
        </div>
      )}
    </div>
  );
}

