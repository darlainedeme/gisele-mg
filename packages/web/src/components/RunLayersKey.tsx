// The run's layers in the map key: each layer the sub-page offers as a toggle, and for each one
// shown, what its colours mean (a ramp's span and unit, or the classes present) and where it comes
// from. It sits inside the folded map key.

import { fmt } from "./Num";
import { resourceWords, type OfferedLayer, type RunLayerLegend } from "../runLayers";

function Ramp({ legend }: { legend: RunLegendProps["legend"] }) {
  const stops = legend.stops ?? [];
  if (stops.length < 2) return null;
  const gradient = `linear-gradient(to right, ${stops.map((s) => s.colour).join(", ")})`;
  const unit = legend.unit ? ` ${legend.unit}` : "";
  return (
    <div className="run-ramp">
      <div className="bar" style={{ background: gradient }} />
      <div className="ends">
        <span>{fmt(stops[0].value)}{unit}</span>
        <span>{fmt(stops[stops.length - 1].value)}{unit}</span>
      </div>
      {legend.span && <div className="note">{legend.span}</div>}
    </div>
  );
}

interface RunLegendProps {
  legend: RunLayerLegend;
}

function Legend({ legend }: RunLegendProps) {
  if (legend.type === "classes")
    return (
      <div className="run-classes">
        {(legend.classes ?? []).map((c) => (
          <div className="item" key={c.value}>
            <i className="swatch" style={{ background: c.colour }} />
            {c.label}
          </div>
        ))}
      </div>
    );
  return <Ramp legend={legend} />;
}

/** A band the title doesn't already name, where it reads as a year or an epoch ("2020",
 * "1990-2000"); a band that is a dataset's code ("dem", "rwi") is never shown to a reader. */
export function bandWords(layer: { title: string; band?: string }): string {
  const band = String(layer.band ?? "");
  return /^\d{4}/.test(band) && !layer.title.includes(band) ? `, ${band}` : "";
}

export function RunLayersKey({
  offered,
  shown,
  toggle,
}: {
  offered: OfferedLayer[];
  shown: (id: string) => boolean;
  toggle: (id: string, on: boolean) => void;
}) {
  if (!offered.length) return null;
  return (
    <div className="run-layers" data-testid="run-layers">
      <b>The run's layers</b>
      {offered.map(({ layer }) => {
        const on = shown(layer.id);
        return (
          <div key={layer.id} className="run-layer" data-layer={layer.id}>
            <label className="chip">
              <input type="checkbox" checked={on} onChange={(e) => toggle(layer.id, e.target.checked)} />
              {layer.title}
              {bandWords(layer)}
            </label>
            {on && layer.legend && <Legend legend={layer.legend} />}
            {on && layer.legend?.note && <div className="note">{layer.legend.note}</div>}
            {on && resourceWords(layer) && <div className="note" data-testid="resource-words">{resourceWords(layer)}</div>}
            {on && (layer.source?.attribution || layer.source?.licence) && (
              <div className="note">
                Source: {[layer.source?.attribution, layer.source?.licence].filter(Boolean).join(", ")}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
