import { CONNECTION_SHARE, EVERYONE } from "../options";
import { combine } from "../pending";
import type { Study } from "../study";
import type { AssumptionRow, RunParams } from "../types";

function numberOf(value: unknown, fallback: number): number {
  const raw = value && typeof value === "object" && "value" in value ? value.value : value;
  return typeof raw === "number" && Number.isFinite(raw) ? raw : fallback;
}

/** Both inputs join the study's existing pending edits, never starting a run here. */
export function ServeEveryone({ study, rows = [], compact = false }: { study: Study; rows?: AssumptionRow[]; compact?: boolean }) {
  const base = (study.statusAll?.run.params ?? study.status?.run.params ?? {}) as Partial<RunParams>;
  const edits = combine(base, study.pending ?? []);
  const assumptions = edits.assumptions ?? base.assumptions ?? {};
  const value = (key: string, fallback: number) => numberOf(assumptions[key], numberOf(rows.find((r) => r.key === key)?.default ?? study.blocks.block3?.parameters[key.replace("block3.", "")]?.value, fallback));
  const share = value(CONNECTION_SHARE, -1);
  const year = value(EVERYONE, 0);
  const horizon = value("block3.horizon_years", 20);

  const set = (key: string, n: number, off: number, label: string) => {
    // Replace this input's individual edits; an imported set also holds other inputs.
    const own = (study.pending ?? []).filter((c) => c.keys.length === 1 && c.keys[0] === key);
    for (const c of own) study.unstage(c.id);
    const remaining = (study.pending ?? []).filter((c) => !own.includes(c));
    const restored = { ...base, ...combine(base, remaining) };
    if (n === numberOf(restored.assumptions?.[key], off)) return;
    study.stage({
      id: `assumptions.${key}`, page: "settings", keys: [key], value: n, label,
      apply: (p) => {
        const next = { ...p.assumptions };
        if (n === off) delete next[key];
        else next[key] = n;
        return { assumptions: next };
      },
    });
  };

  return <section className={`card serve-everyone${compact ? " compact" : ""}`} aria-label="Connection assumptions" data-testid="serve-everyone">
    {!compact && <h3>Who connects</h3>}
    {compact
      ? <p className="note">Connection charges reduce uptake even when electricity is available: <a href="https://doi.org/10.1086/705417" target="_blank" rel="noreferrer">Lee, Miguel and Wolfram (2020)</a> found this in a Kenyan electrification experiment. The model uses that evidence; these choices are sizing assumptions.</p>
      : <p>Connection charges reduce uptake even when electricity is available. <a href="https://doi.org/10.1086/705417" target="_blank" rel="noreferrer">Lee, Miguel and Wolfram (2020)</a> found this in a Kenyan electrification experiment. The model uses that evidence; the choices below are your sizing assumptions.</p>}
    <div className="serve-everyone-fields">
    <label>{compact ? "Share" : "Connection share"} <select aria-label="Connection share mode" disabled={!study.runId} value={share < 0 ? "model" : "custom"}
      onChange={(e) => set(CONNECTION_SHARE, e.target.value === "model" ? -1 : 1, -1, "Connection share: " + (e.target.value === "model" ? "modelled" : "100%"))}>
      <option value="model">Modelled uptake</option>
      <option value="custom">Set a share</option>
    </select></label>
    {share >= 0 && <label> Households connected (%) <input type="number" min={0} max={100} step={1} aria-label="Households connected (%)" value={Math.round(share * 10000) / 100}
      onChange={(e) => { const n = e.target.valueAsNumber; if (Number.isFinite(n) && n >= 0 && n <= 100) set(CONNECTION_SHARE, n / 100, -1, `Connection share: ${n}%`); }} /></label>}
    <label> Serve everyone <select aria-label="Serve everyone" disabled={!study.runId} value={year > 0 ? "on" : "off"}
      onChange={(e) => set(EVERYONE, e.target.value === "on" ? 1 : 0, 0, e.target.value === "on" ? "Everyone connects from year 1" : "Everyone connects: off")}>
      <option value="off">Off: use share</option>
      <option value="on">From chosen year</option>
    </select></label>
    {year > 0 && <label> From year <select aria-label="Everyone connects from year" value={year}
      onChange={(e) => set(EVERYONE, Number(e.target.value), 0, `Everyone connects from year ${e.target.value}`)}>
      {Array.from({ length: horizon }, (_, i) => i + 1).map((y) => <option key={y} value={y}>{y}</option>)}
    </select></label>}
    </div>
    {(share >= 0 || year > 0) && <p role="note">This is a user sizing assumption, not a forecast of who can pay. {share >= 0 && <>The chosen share applies from year 1 without an adoption ramp, rounded to whole households in each draw. Surveyed and pinned connections stay connected even if they exceed the share. </>}{year > 0 && <>Every household connects from year {year}, overriding that share. It is unlikely that every household can pay from that year.</>}{share === 1 && year === 0 && <>It is unlikely that every household can pay from year 1.</>}</p>}
  </section>;
}
