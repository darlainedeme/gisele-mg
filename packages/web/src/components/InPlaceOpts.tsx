// A page's own Study options, in place (every switch lives on the Study options page
// and also appears on the page it acts on). The same switches as the options page, drawn with the
// same `Opt`, and the same step: a change is held, the line says what it would re-run, and the top
// bar's "Run with changes" starts the run (no switch starts a run on click).
//
// `compact` is for a tab that must still fit one screen with the card on it: the switches' own
// line alone, until a change is held and the line of what it re-runs shows under it. The link to
// every option is then left to the navigation's Study options.

import { SWITCHES, offWith, type WiredSwitch } from "../options";
import type { Study } from "../study";
import { CapAmount, FromYear, HeldBar, sourceTag, useHeld } from "./Held";
import { Opt } from "./Opt";

export function InPlaceOpts({
  study,
  ids,
  onAll,
  booleanLabels,
  compact = false,
}: {
  study: Study;
  ids: string[];
  onAll?: () => void;
  booleanLabels?: Record<string, { on: string; off: string }>;
  compact?: boolean;
}) {
  const held = useHeld(study);
  const switches = ids
    .map((id) => SWITCHES.find((s) => s.id === id))
    .filter((s): s is WiredSwitch => s?.state === "wired");
  const idle = Boolean(held.runId) && !held.count;
  return (
    <div className={`inplace${compact ? " compact" : ""}`} data-testid="inplace-options">
      <div className="inplace-row">
        {switches.map((s) => (
          <Opt
            key={s.id}
            sw={s}
            value={held.valueOf(s)}
            staged={held.isHeld(s)}
            disabled={!held.runId || offWith(s, held.valueOf)}
            onChange={(v) => held.set(s, v)}
            tag={sourceTag(held, s)}
            choiceLabels={s.choicesFrom ? held.row(s.choicesFrom)?.choices : undefined}
            booleanLabels={booleanLabels?.[s.id]}
            extra={
              s.id === "cap" ? <CapAmount held={held} /> : s.id === "everyone" ? <FromYear held={held} sw={s} /> : undefined
            }
          />
        ))}
      </div>
      {!(compact && idle) && (
        <HeldBar
          held={held}
          study={study}
          idle={
            onAll && (
              <button className="link" onClick={onAll}>
                All of this study’s options
              </button>
            )
          }
        />
      )}
    </div>
  );
}
