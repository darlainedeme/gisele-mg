// The Site page's card for a site fixed with no run yet: what the first run can be set to before it
// starts, and the button that starts it. The card keeps no state of its own: a switch on is a
// change held in the study, as the top bar's Run button counts it.

import { FIRST_SWITCHES, canRunHere, firstChange, firstId } from "../firstRun";
import { heldValue } from "../pending";
import type { Study } from "../study";
import type { Config } from "../types";
import { useWorkingNotes } from "../workingNotes";

export function FirstRunCard({ study, config }: { study: Study; config: Config }) {
  const ok = canRunHere(study.site?.site.country.value, config.countries_with_data);
  // a row's key is a working note: the keys show
  // together or not at all
  const notes = useWorkingNotes();
  return (
    <div className="callout info firstrun" data-testid="first-run">
      <p>
        <b>The site is fixed. Nothing has run yet.</b> The study starts when you press Run the study, here or in the top bar.
      </p>
      {ok ? (
        <>
          <p className="note">
            Set these before the first run if you want them. Every other input starts on its default, and Assumptions opens
            once the run has started.
          </p>
          {FIRST_SWITCHES.map((s) => {
            const id = firstId(s);
            const on = heldValue(study.pending, id) !== undefined;
            return (
              <label className="firstrun-switch" key={s.key}>
                <input
                  type="checkbox"
                  checked={on}
                  data-testid={`first-switch-${s.key}`}
                  onChange={(e) => (e.target.checked ? study.stage(firstChange(s)) : study.unstage(id))}
                />
                <span>
                  <b>{s.label}.</b> <span className="note">{s.note}</span>
                  {/* the row's own key, as the Assumptions list names it: kept as written */}
                  {notes && (
                    <div className="note firstrun-key" data-reader-keep>
                      Assumptions row {s.key}, set to {s.shown}
                    </div>
                  )}
                </span>
              </label>
            );
          })}
          <div className="row">
            <button className="primary" data-testid="first-run-start" disabled={Boolean(study.busy)} onClick={() => void study.startFirst()}>
              Run the study
            </button>
          </div>
        </>
      ) : (
        <p className="error" role="alert" data-testid="first-run-no-data">
          No data for this country yet: a run cannot start here.
        </p>
      )}
    </div>
  );
}
