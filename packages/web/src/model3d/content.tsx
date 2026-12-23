import type { Model3D, ModelLabel } from "./scene";
import type { verdictPanel } from "../pages/BusinessGrid";
import { fmt } from "../components/Num";
import { ChartFrame } from "../charts/frame";
import { lookup } from "../lexicon";

// a slice's name in reader words: the lexicon's, else its key with spaces (reader mode)
const sliceName = (name: string) => lookup(name)?.reader ?? name.replaceAll("_", " ");
import { SHORTFALL_LABEL_CAP } from "../grant";
export const ICONS = ["mill", "workshop", "shop", "cold_room", "pump", "school", "health", "admin", "water_point", "generic"];
export function orderedLabels(rows: ModelLabel[]): ModelLabel[] {
  return [...rows].sort((a,b) => a.kind.localeCompare(b.kind) || a.name.localeCompare(b.name) || a.id.localeCompare(b.id)).map((r,i) => ({...r, number:i+1, icon:ICONS.includes(r.icon) ? r.icon : "generic"}));
}
export function VerdictPanel({ panel }: { panel: ReturnType<typeof verdictPanel> }) {
  return <div className="model-verdict" data-testid="model-verdict"><b>At the affordable tariff</b>
    <div>USD {panel.tariff === null ? "not stored" : fmt(panel.tariff, 2)}/kWh</div>
    <div>
      {/* the grant per connection; a study computed before it, its tariff shortfall */}
      {panel.beforeGrant ? `${SHORTFALL_LABEL_CAP}, per connection` : "Grant per connection"}: {panel.subsidy === null ? "not stored" : `USD ${fmt(panel.subsidy, 0)}`}
    </div>
    <div>{panel.sentence}</div></div>;
}
const COLOURS = ["#0072b2", "#cc79a7", "#e69f00", "#009e73", "#56b4e9", "#d55e00", "#7b736a"];
export function EnergyDonut({ donut }: { donut: Model3D["donut"] }) {
  if (!donut?.available) return <div className="model-donut">Energy: {donut?.note ?? "not stored"}</div>;
  const total = donut.load_kwh ?? 0;
  let offset = 0;
  const slices = (donut.slices ?? []).map((slice) => {
    const share = total > 0 ? slice.kwh / total * 100 : 0;
    const start = offset;
    offset += share;
    return { ...slice, share, start };
  });
  const title = `Design year ${donut.year} energy`;
  return <div className="model-donut" data-testid="model-donut">
    <ChartFrame compact title={title} data={{
      name: title, header: ["Category", "Energy (kWh)", "Share (%)"], rows: slices.map((s) => [sliceName(s.name), s.kwh, s.share]),
    }}>
      {(bind) => <svg viewBox="0 0 100 100" role="img" aria-label={`${title}, ${fmt(total)} kWh`}>
        {slices.map((s, i) => {
          const tip = `${sliceName(s.name)}: ${fmt(s.kwh)} kWh, ${fmt(s.share, 2)}%`;
          return <circle key={s.name} cx="50" cy="50" r="35" fill="none" stroke={COLOURS[i % COLOURS.length]} strokeWidth="13" pathLength="100" strokeDasharray={`${s.share} ${100 - s.share}`} strokeDashoffset={-s.start} transform="rotate(-90 50 50)" {...bind(tip)}><title>{tip}</title></circle>;
        })}
        <text x="50" y="48" textAnchor="middle" fontSize="10">{fmt(total, 0)}</text>
        <text x="50" y="60" textAnchor="middle" fontSize="9">kWh/year</text>
      </svg>}
    </ChartFrame>
    <b>Design year {donut.year}</b><details><summary>Energy categories</summary>{donut.slices?.map((s,i) => <div key={s.name} style={{borderLeft:`4px solid ${COLOURS[i%COLOURS.length]}`, paddingLeft:4}} title={`${s.source} (${s.tag})`}>{s.name}: {fmt(s.kwh)} kWh</div>)}</details></div>;
}
