// The board's switch: a toggle or a choice, with its status dot, in one of three states or live
// elsewhere. Wired: live, its dot green. Locked on: checked and disabled, with "always runs, not
// yet switchable". Live elsewhere: off and disabled, the tab it is live on beside it and what is
// live there on hover. Not built: off and disabled, its dot dashed, its milestone beside it and in
// full on hover. A view row is a live toggle marked "view": it changes what the pages show and
// starts no run. The Study options page draws every switch with it, and a page draws its own
// switches in place with it. A wired choice marked `dropdown` draws its choices in a dropdown.

import { LOCKED_NOTE, choiceLabel, type Choice, type OptValue, type Switch } from "../options";
import type { Tag } from "../types";
import { TagChip } from "./Num";
import { useWorkingNotes } from "../workingNotes";
import { readerText } from "../readerMode";

/** The milestone's head, beside the switch; the whole on hover. */
function short(milestone: string): string {
  return milestone.split(" · ")[0];
}

// a code's own name in a source's full note: a reader's hover leaves the note out
const INTERNAL = /\b(?:blocks? \d|[a-z]+(?:_[a-z]+){2,})\b/i;

/** A switch's full source note for a reader: in reader words, and none at all where a code would
 * still be left. */
export function readerHover(full: string | undefined): string | undefined {
  if (!full) return undefined;
  const words = readerText(full);
  return INTERNAL.test(words) ? undefined : words;
}

export function Opt({
  sw,
  value,
  staged = false,
  disabled = false,
  onChange,
  extra,
  tag,
  choiceLabels,
  booleanLabels,
}: {
  sw: Switch;
  value?: OptValue; // a wired switch's value on screen (staged or the run's)
  staged?: boolean; // changed here, not yet re-run
  disabled?: boolean; // no run to change
  onChange?: (v: OptValue) => void;
  extra?: React.ReactNode; // beside the toggle (the cap's amount)
  tag?: Tag; // the tag of the switch's rule, where it names its source
  choiceLabels?: { value: string; label: string }[]; // the register's names for its choices (choicesFrom)
  booleanLabels?: { on: string; off: string };
}) {
  const notes = useWorkingNotes();
  const planned = sw.state === "planned";
  const locked = sw.state === "locked";
  const elsewhere = sw.state === "elsewhere";
  const view = sw.state === "view";
  const title = planned
    ? `Planned · ${sw.milestone} · not built yet`
    : locked
      ? `${sw.label}: ${LOCKED_NOTE}`
      : elsewhere
        ? sw.note
        : view
          ? `${sw.label}: changes what the pages and the report show, starts no run`
          : undefined;
  const choices: Choice[] | undefined = sw.state === "wired" || sw.state === "planned" ? sw.choices : undefined;
  const off = planned || locked || elsewhere || disabled || !onChange;
  // the state as `is-<state>`: a bare "planned" is the dashed planned box's own class
  const cls = `opt is-${sw.state}${staged ? " staged" : ""}${choices ? " sel" : ""}`;
  const dot = <i className={`d${planned ? " p" : ""}`} aria-hidden="true" />;
  const label = (
    <span className="lbl">
      {sw.label}
      {sw.sub && <small> {sw.sub}</small>}
      {sw.state === "wired" && sw.source && (
        // the internal keys and the full note only with working notes on (no internal names
        // anywhere a reader looks)
        <small className="src" title={notes ? sw.source.full : readerHover(sw.source.full)} data-testid={`source-${sw.id}`}>
          {" "}
          <TagChip tag={tag ?? "default"} /> {notes ? sw.source.text : (sw.source.reader ?? sw.source.text)}
        </small>
      )}
    </span>
  );
  const tail = planned ? (
    <em className="ms">{short(sw.milestone)}</em>
  ) : locked ? (
    <em className="ms locked">{LOCKED_NOTE}</em>
  ) : elsewhere ? (
    <em className="ms elsewhere">{sw.where}</em>
  ) : view ? (
    <em className="ms view">view</em>
  ) : null;
  if (choices && sw.state === "wired" && sw.dropdown) {
    // many or long choices in a dropdown (electric cooking's cases); a choice not built yet is
    // listed, disabled, with why
    const chosen = typeof value === "string" ? value.split("@")[0] : "";
    return (
      <label className={cls} title={title} data-switch={sw.id} data-state={sw.state}>
        {label}
        <span className="tail">
          <select value={chosen} disabled={off} aria-label={sw.label} onChange={(e) => onChange?.(e.target.value)}>
            {choices.map((c) => (
              <option key={c.id} value={c.id} disabled={Boolean(c.milestone)}>
                {sw.id === "connection-share" && c.id === "custom" && typeof value === "string" && value.startsWith("custom@")
                  ? `${value.split("@")[1]}% (change it in Assumptions)`
                  : c.milestone ? `${choiceLabel(c, choiceLabels)} (${c.milestone})` : choiceLabel(c, choiceLabels)}
              </option>
            ))}
          </select>
          {extra}
          {dot}
        </span>
      </label>
    );
  }
  if (choices) {
    // a choice's value may carry a detail after "@" (who connects: "everyone@3"), set beside it
    const chosen = typeof value === "string" ? value.split("@")[0] : value;
    return (
      <div className={cls} title={title} data-switch={sw.id} data-state={sw.state}>
        {label}
        {/* the choices, the milestone and the dot wrap as one, never the dot alone */}
        <span className="tail">
          <span className="seg" role="group" aria-label={sw.label}>
            {choices.map((c) => (
              <button
                key={c.id}
                className={!planned && chosen === c.id ? "on" : ""}
                disabled={off || Boolean(c.milestone)}
                title={c.milestone ? `Planned · ${c.milestone} · not built yet` : undefined}
                aria-pressed={!planned && chosen === c.id}
                onClick={() => chosen !== c.id && onChange?.(c.id)}
              >
                {c.label}
              </button>
            ))}
          </span>
          {extra}
          {tail}
          {dot}
        </span>
      </div>
    );
  }
  const on = locked || (!planned && !elsewhere && value === true);
  return (
    <label className={cls} title={title} data-switch={sw.id} data-state={sw.state}>
      {label}
      <select
        className="boolean-choice"
        aria-label={sw.label}
        value={on ? "on" : "off"}
        disabled={off}
        onChange={(e) => onChange?.(e.target.value === "on")}
      >
        <option value="on">{booleanLabels?.on ?? "On"}</option>
        <option value="off">{booleanLabels?.off ?? "Off"}</option>
      </select>
      {extra}
      {tail}
      {dot}
    </label>
  );
}
