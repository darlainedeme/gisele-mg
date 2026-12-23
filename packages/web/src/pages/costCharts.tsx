import { useState } from "react";
import { Treemap } from "../charts/kit";
import { ChartFrame, paint, short, ticks, type ChartData } from "../charts/frame";
import { fmt, sourceText } from "../components/Num";
import { readerText } from "../readerMode";
import { num, val, type Rec } from "./common";

export const COST_GROUPS: Record<string, { label: string; color: string }> = {
  generation_storage: { label: "Generation and storage", color: "--oi-orange" },
  network: { label: "Distribution network", color: "--oi-blue" },
  connections: { label: "Customer connections", color: "--oi-green" },
  site: { label: "Power house and site", color: "--oi-sky" },
  soft: { label: "Development and installation", color: "--oi-purple" },
  taxes: { label: "VAT and import duty", color: "--oi-vermillion" },
};

/** Missing and unavailable values stay missing, including on older stored runs. */
export function costNumber(o: unknown, key?: string): number | null {
  const v = key === undefined ? val(o) : val(o, key);
  if (v && v.status !== "computed") return null;
  const n = key === undefined ? num(o) : num(o, key);
  return n !== null && Number.isFinite(n) ? n : null;
}

export function capitalItems(groups: Rec) {
  return Object.entries(groups).flatMap(([key, v]) => {
    const value = costNumber(v);
    return value === null ? [] : [{ ...(COST_GROUPS[key] ?? { label: key.replace(/_/g, " "), color: "--oi-grey" }), value }];
  });
}

/** The two reported groupings, never allocated again from rounded shares. */
export function capitalBreakdown(groups: Rec, shares: Rec, spread: boolean) {
  const source = spread ? shares : groups;
  const items = capitalItems(source).map((item) => ({
    ...item,
    value: spread ? item.value * 100 : item.value,
    color: `color-mix`,
  }));
  return { items, complete: items.length > 0 && items.length === Object.keys(source).length };
}

export function CapitalBreakdown({ groups, shares }: { groups: Rec; shares: Rec }) {
  const [spread, setSpread] = useState(false);
  const { items, complete } = capitalBreakdown(groups, shares, spread);
  return <div className="cost-capital-chart">
    <label className="cost-choice">With overheads and taxes spread
      <select value={String(spread)} onChange={(e) => setSpread(e.target.value === "true")}>
        <option value="false">No</option><option value="true">Yes</option>
      </select>
    </label>
    <p className="note">This switch spreads development costs and taxes across generation, network and connections, including the power house and site in generation; it changes the grouping, not total capital.</p>
    {complete ? <Treemap title={spread ? "Capital shares with overheads and taxes spread" : "Capital by group"}
      items={items} unit={spread ? "%" : "USD"} digits={spread ? 1 : 0} total={spread ? 100 : undefined} fullLabels />
      : <p className="note">The capital breakdown is not available in this run.</p>}
    <p className="note">Development and installation covers design and engineering, project development, installation labour, transport, spare parts, permits, community engagement and contingency.</p>
  </div>;
}

const METRICS: Record<string, string> = {
  cost_per_connection: "Capital per connection",
  capex_per_kwp: "Capital per kWp of solar",
  opex_per_customer_month: "Running cost per connection per month",
};

export function benchmarkGroups(benchmarks: Rec[]) {
  const groups = new Map<string, { key: string; headline: string; title: string; unit: string; rows: Rec[] }>();
  for (const b of benchmarks) {
    const headline = String(b.headline ?? "");
    const unit = String(b.unit ?? "");
    const key = `${headline}/${unit}`;
    const group = groups.get(key) ?? { key, headline, title: METRICS[headline] ?? headline.replace(/_/g, " "), unit, rows: [] };
    group.rows.push(b);
    groups.set(key, group);
  }
  return [...groups.values()];
}

/** Compare like units with a reported value, never with the midpoint of a range. */
export function benchmarkDifference(own: unknown, reference: unknown): number | null {
  const site = costNumber(own);
  const published = costNumber(reference);
  return site === null || published === null || published <= 0 ? null : (site / published - 1) * 100;
}

function differenceText(difference: number | null): string {
  if (difference === null) return "";
  return difference === 0 ? "same as this reference" : `${fmt(Math.abs(difference), 1)}% ${difference > 0 ? "above" : "below"} this reference`;
}

/** Keep both a published range and its mean. A range without a mean gets no invented dot. */
export function benchmarkData(title: string, unit: string, own: unknown, rows: Rec[]): ChartData {
  return {
    name: title,
    header: ["Comparison", `Value (${unit})`, `Low (${unit})`, `High (${unit})`, "Source", "Note", "Site difference from reported value (%)"],
    rows: [
      ["This site", costNumber(own), null, null, readerText(sourceText(val(own)) ?? "Not yet sourced"), "This run", null],
      ...rows.map((b) => [
        readerText(String(b.name ?? "Published benchmark")),
        costNumber(b, "value"),
        costNumber(b, "low"),
        costNumber(b, "high"),
        readerText(String(b.source ?? "Not yet sourced")),
        readerText(String(b.note ?? "")),
        benchmarkDifference(own, b.value),
      ]),
    ],
  };
}

function benchmarkLabel(name: string) {
  return name.replace(/, (?:capex|opex) per (?:connection|kWp)/, "").replace("four-year rolling average", "4-year average");
}

/** Include the outermost value or range end, with a labelled tick at the axis end. */
export function benchmarkScale(data: ChartData) {
  const maximum = Math.max(0, ...data.rows.flatMap((r) => r.slice(1, 4).filter((v): v is number => typeof v === "number" && Number.isFinite(v)))) || 1;
  const initial = ticks(0, maximum);
  const step = initial[1] - initial[0] || maximum;
  const max = Number((Math.ceil(maximum / step) * step).toPrecision(12));
  return { max, marks: ticks(0, max) };
}

export function CostBenchmark({ title, unit, own, rows }: { title: string; unit: string; own: unknown; rows: Rec[] }) {
  const data = benchmarkData(title, unit, own, rows);
  const { max, marks } = benchmarkScale(data);
  const width = 400;
  const x = (v: number) => 12 + (v / max) * (width - 24);
  return <ChartFrame title={title} data={data} note={<><b>{unit}.</b> Sources and notes on hover, tap and CSV.</>}>
    {(bind) => <div className="cost-benchmark" role="group" aria-label={`${title}, ${unit}`}>
      {data.rows.map((r, i) => {
        const [name, value, low, high, source, note, difference] = r as [string, number | null, number | null, number | null, string, string, number | null];
        const range = low !== null && high !== null;
        const valueText = value === null ? (range ? "" : "Not available") : fmt(value);
        const rangeText = range ? `${fmt(low)} to ${fmt(high)}` : "";
        const shown = [valueText, rangeText].filter(Boolean).join("; range ");
        const comparison = differenceText(difference);
        const tip = `${name}: ${shown} ${unit}.${comparison ? ` This site is ${comparison}.` : ""} Source: ${source}${note ? `. ${note}` : ""}`;
        const color = paint(i === 0 ? "--oi-blue" : "--oi-orange", i);
        return <div className="cost-reference" key={`${name}${i}`} {...bind(tip)}>
          <div className="cost-reference-label">{benchmarkLabel(name)}</div>
          <div className="cost-reference-value">{shown}{difference === null ? "" : `; site ${difference === 0 ? "equal" : `${fmt(Math.abs(difference), 1)}% ${difference > 0 ? "higher" : "lower"}`}`}</div>
          <svg viewBox={`0 0 ${width} 24`} width="100%" height="24" role="img" aria-label={tip}>
            <title>{tip}</title>
            {marks.map((v) => <line key={v} className="ck-grid" x1={x(v)} x2={x(v)} y1={0} y2={24} />)}
            {range && <line data-range="" x1={x(low)} x2={x(high)} y1={12} y2={12} stroke={color} strokeWidth={5} />}
            {value !== null && <circle data-value="" cx={x(value)} cy={12} r={5} fill={color} />}
          </svg>
        </div>;
      })}
      <svg className="cost-benchmark-axis" viewBox={`0 0 ${width} 26`} width="100%" height="26" role="img" aria-label={`Scale from 0 to ${fmt(max)} ${unit}`}>
        {marks.map((v) => <text key={v} className="ck-tick" x={x(v)} y={18} textAnchor={v === 0 ? "start" : v === max ? "end" : "middle"}>{short(v)}</text>)}
      </svg>
    </div>}
  </ChartFrame>;
}
