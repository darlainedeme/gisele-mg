// The tool's own smoke, probe and test runs (a site's kind) stay off the lists of studies and runs
// until this switch, off by default, shows them: on Home's two lists and Portfolio's Compare two
// runs.

/** The switch that adds the internal runs to a list, off by default. */
export function InternalSwitch({ on, set }: { on: boolean; set: (v: boolean) => void }) {
  return (
    <label className="chip" title="the tool's own smoke, probe and test runs, off this list unless this is on" data-testid="internal-switch">
      <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} /> show internal runs
    </label>
  );
}

/** An internal run's kind, said on its card when the switch shows it. */
export function KindTag({ kind }: { kind?: string }) {
  return kind && kind !== "study" ? (
    <>
      {" "}
      <span className="stale" data-testid="card-kind">
        {kind}
      </span>
    </>
  ) : null;
}
