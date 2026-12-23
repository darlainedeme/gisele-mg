// The frozen Risks sub-pages, with the evidence visible and hazard controls on the map.
// Threshold changes join the top bar's next run; field-plan choices stay in this browser.

import { OnMap } from "../map/onMap";
import { GridEvidence } from "../gridDistances";
import { DisplacementEvidence } from "../components/AroundTheSite";
import { useSiteContext } from "../siteContext";
import { useEffect, useMemo, useState } from "react";
import { evidenceKey, rememberSummaryEvidence } from "../summaryEvidence";
import { GeoJsonLayer, ScatterplotLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { api } from "../api";
import { fmt, TagChip } from "../components/Num";
import { Narrative } from "../components/Narrative";
import { Block, Callout, Headline, PageHead, ScrollBox, Tile } from "../components/ui";
import { PlannedHere } from "../components/Planned";
import { createPortal } from "react-dom";
import { Drawer } from "../components/Drawer";
import { drawerRoot } from "../components/WhatsNext";
import { COUNTRY } from "../countries";
import { backgroundFor, type CountryBackground } from "../content/countryBackground";
import { weakestTag } from "../answers";
import { readerTracked, tracked } from "../readerMode";
import { lookup } from "../lexicon";
import { heldValue, type PendingChange } from "../pending";
import { SCREENING_NOTE, evidenceWords, parameterBasis, rowBasis } from "./riskBasis";
import { siteLayer } from "../map/MapView";
import type { PageProps } from "../App";
import type { Values } from "../narrative";
import type { FC, RiskLevel, RiskRegister, RiskRow, Tag } from "../types";
import { Legend, usePageMap } from "./maps";
import { OI, hex, type RGB } from "./legends";
import "./Risks.css";

export const LEVEL_COLOR: Record<RiskLevel, RGB> = {
  high: OI.vermillion,
  field: OI.purple,
  review: OI.blue,
  medium: OI.orange,
  low: OI.green,
  not_assessed: OI.grey,
  none: OI.grey,
};
const LEVEL_LABEL: Record<RiskLevel, string> = {
  high: "high",
  field: "field",
  review: "review",
  medium: "medium",
  low: "low",
  not_assessed: "not assessed",
  none: "none",
};
const FRAMEWORKS: ["ifc" | "wb" | "afdb" | "national", string][] = [
  ["ifc", "International Finance Corporation"],
  ["wb", "World Bank"],
  ["afdb", "African Development Bank"],
  ["national", "National assessment"],
];

export const closedKey = (runId: string) => `gisele.risk_closed.${runId}`;
const mitKey = (runId: string) => `gisele.risk_mitigations.${runId}`;

export function readClosed(runId: string | null): string[] {
  if (!runId) return [];
  try {
    return JSON.parse(localStorage.getItem(closedKey(runId)) ?? "[]") as string[];
  } catch {
    return [];
  }
}

function writeClosed(runId: string, ids: string[]): void {
  try {
    localStorage.setItem(closedKey(runId), JSON.stringify(ids));
  } catch {
    // private windows: the choice holds for the page only
  }
}

/** A level as a coloured chip. */
export function LevelChip({ level }: { level: RiskLevel }) {
  return (
    // the level's colour as a tint and a border, the word in ink, so it reads at 4.5:1 in light and
    // dark; the map's legend keeps the full colour
    <span
      className="chip level"
      style={{
        background: `rgba(${LEVEL_COLOR[level].join(",")}, 0.2)`,
        border: `1px solid ${hex(LEVEL_COLOR[level])}`,
        color: "var(--ink)",
      }}
    >
      {LEVEL_LABEL[level]}
    </span>
  );
}

export function counts(rows: RiskRow[]): Record<RiskLevel, number> {
  const out: Record<RiskLevel, number> = { high: 0, field: 0, review: 0, medium: 0, low: 0, not_assessed: 0, none: 0 };
  for (const r of rows) out[r.level] += 1;
  return out;
}

/** Apply the shared reader vocabulary at source, including text from older runs. */
export function riskWords(text: string): string {
  // The same land-cover labels as the context output, for older textual risk evidence.
  const covers: Record<string, string> = { 10: "tree cover", 20: "shrubland", 30: "grassland", 40: "cropland", 50: "built-up land", 60: "bare or sparse vegetation", 70: "snow and ice", 80: "permanent water", 90: "herbaceous wetland", 95: "mangroves", 100: "moss and lichen" };
  const sources: Record<string, string> = { WorldCover: "esa-worldcover", "Overture places": "overture-places", UCDP: "ucdp-ged", IBTrACS: "ibtracs-si", WDPA: "WDPA", ACLED: "ACLED" };
  const words = text.replace(/\bblock(\d+)\b/g, "block $1")
    .replace(/WorldCover class (\d+)/g, (_, code: string) => covers[code] ? `${covers[code]} on the global land-cover map` : "an unlabelled global land-cover category")
    .replace(/\b(WorldCover|Overture places|UCDP|IBTrACS|WDPA|ACLED)\b/g, (name) => lookup(sources[name])?.reader ?? name)
    .replace(/\b(?:OpenStreetMap|OSM)\b/g, "crowdsourced maps")
    .replace(/\bgrid-lines\b/g, lookup("grid-lines")?.reader ?? "Mapped, predicted and reported grid lines")
    .replace(/\bJRC\b/g, "European Commission")
    .replace(/\bKBAs\b/g, "Key Biodiversity Areas")
    .replace(/\bSTORM\b/g, "Modelled cyclone winds")
    .replace(/\bSPEI\b/g, "The drought index")
    .replace(/\bGSHAP\b/g, "The global seismic hazard map");
  const labelled = words.replace(/\b[a-z][a-z0-9]*(?:[_.][a-z0-9]+)+\b/g, (name) => lookup(name)?.reader ?? name);
  return readerTracked(tracked(labelled), true).text;
}

export function riskSource(source: string): string {
  const [name, edition] = source.split("@");
  const label = lookup(name)?.reader ?? riskWords(name);
  return `${label}${edition ? ` (${edition})` : ""}`;
}

export const thresholdId = (name: string) => `risks.threshold.${name}`;

/** The API already reads these run assumptions. Editing never calls the risk endpoint. */
export function thresholdChange(name: string, value: number): PendingChange {
  const key = `block10.${name}`;
  return {
    id: thresholdId(name), page: "risks", keys: [key], value,
    label: `Risk threshold: ${name.replaceAll("_", " ")}`,
    apply: (p) => ({ assumptions: { ...(p.assumptions ?? {}), [key]: value } }),
  };
}

const HAZARDS = [
  { key: "flood", label: "100-year flood extent", color: OI.blue, field: "flood", row: "flood" },
  { key: "protected", label: "Mapped protected areas", color: OI.green, field: "protected", row: "protected_area" },
  { key: "tree", label: "Tree cover along the network", color: OI.sand, field: "tree_points", row: "tree_cover" },
  { key: "heritage", label: "Heritage and places of worship", color: OI.purple, field: "heritage", row: "heritage" },
] as const;
type HazardKey = typeof HAZARDS[number]["key"];
type HazardVisibility = Partial<Record<HazardKey, boolean>>;
type FrameworkKey = keyof RiskRegister["screen"]["frameworks"];
const NETWORK_PARTS = ["backbone", "drops", "mv_line"];
const RISK_LEAD_ORDER: RiskLevel[] = ["high", "field", "review", "medium"];
const riskList = new Intl.ListFormat("en", { style: "long", type: "conjunction" });
const frameworkLabel = (fw: FrameworkKey) => FRAMEWORKS.find(([key]) => key === fw)?.[1];
const treeCoverNote = "Tree cover comes from a global map and can miss or overstate trees. Check on site. The Earth observation module will refine it.";
const screeningNote = `${SCREENING_NOTE} Hover over a reading or threshold for its details.`;

/** The register's first action, named by the lender standard it answers, in the reader's words. */
export function firstMitigation(reg: RiskRegister): string | null {
  const ps = Object.keys(reg.screen.mitigations)[0];
  if (!ps) return null;
  const title = reg.screen.standards.find((s) => s.ps === ps)?.title ?? riskWords(ps);
  return `the action on ${title.charAt(0).toLowerCase()}${title.slice(1)}`;
}

export function riskNarrativeValues(reg: RiskRegister, tab: string, fw: FrameworkKey): Values {
  if (tab === "the-register") {
    const c = counts(reg.rows);
    const level = RISK_LEAD_ORDER.find((item) => c[item] > 0);
    const leading = reg.rows.filter((item) => item.level === level).slice(0, 3);
    return {
      high_risk_items: `${fmt(c.high, 0)} high-priority ${c.high === 1 ? "item" : "items"}`,
      unresolved_risk_items: `${fmt(c.not_assessed, 0)} ${c.not_assessed === 1 ? "item" : "items"}`,
      leading_risks: leading.length ? riskList.format(leading.map((item) => riskWords(item.item))) : null,
    };
  }
  if (tab === "environmental-and-social") {
    const { category, reasons } = reg.screen.frameworks[fw];
    const { standards } = reg.screen;
    const standard = standards[0]?.title;
    const reason = reasons[0] ? riskWords(reasons[0]).replace(/[.!?]+$/, "") : null;
    const findings = `${fmt(standards.length, 0)} lender ${standards.length === 1 ? "standard" : "standards"} flagged for review`;
    return {
      screening_result: category ? `category ${category} under the ${frameworkLabel(fw)} framework` : null,
      environmental_social_findings: `${findings}${standard ? `, including ${riskWords(standard).toLowerCase()}` : ""}${reason ? ` (${reason})` : ""}`,
    };
  }
  if (tab === "hazards-on-the-map") {
    return { hazard_layer_names: "the 100-year flood extent, protected areas, network points in tree cover, and heritage sites and places of worship" };
  }
  if (tab === "mitigations") {
    const usd = reg.block8_lines.reduce((total, line) => total + line.usd, 0);
    return {
      mitigation_count: fmt(Object.keys(reg.screen.mitigations).length, 0),
      // the first action the register lists, by the standard it answers
      priority_mitigation: firstMitigation(reg),
      mitigation_cost_treatment: reg.block8_lines.length
        ? `the study excludes their proposed allowances of USD ${fmt(usd, 0)}`
        : "the plan proposes no cost allowance",
    };
  }
  return {};
}

/** The mitigations map follows links from mapped risks to the safeguards in the response. */
export function hazardsForTab(tab: string, reg: RiskRegister | null) {
  if (!reg) return [];
  if (tab !== "mitigations") return HAZARDS;
  return HAZARDS.filter((hazard) => reg.rows.find((row) => row.id === hazard.row)?.standards
    .some((standard) => Object.hasOwn(reg.screen.mitigations, standard)));
}

/** Existing network geometry is context only. Tree points are samples, not a canopy map. */
export function hazardLayers(reg: RiskRegister | null, network: Record<string, FC>, show: HazardVisibility) {
  const L = reg?.layers;
  return [
    ...NETWORK_PARTS.flatMap((name) => network[`block7/${name}`] ? [new GeoJsonLayer({
      id: `risk-network-${name}`, data: network[`block7/${name}`], filled: false,
      getLineColor: [...OI.grey, 90] as [number, number, number, number],
      getLineWidth: 1.2, lineWidthUnits: "pixels", pickable: false,
    })] : []),
    ...(L && show.flood ? [new GeoJsonLayer({
      id: "risk-flood", data: L.flood, filled: true, stroked: false,
      getFillColor: [...OI.blue, 90] as [number, number, number, number], pickable: true,
    })] : []),
    ...(L && show.protected ? [new GeoJsonLayer({
      id: "risk-protected", data: L.protected, filled: true, stroked: true,
      getFillColor: [...OI.green, 50] as [number, number, number, number],
      getLineColor: [...OI.green, 220] as [number, number, number, number],
      getLineWidth: 2, lineWidthUnits: "pixels", pickable: true,
    })] : []),
    ...(L && show.tree ? [new GeoJsonLayer({
      id: "risk-tree", data: L.tree_points, pointType: "circle", getPointRadius: 3,
      pointRadiusUnits: "pixels", getFillColor: [...OI.sand, 235] as [number, number, number, number],
      pickable: true,
    })] : []),
    ...(L && show.heritage ? [new ScatterplotLayer({
      id: "risk-heritage", data: L.heritage.features,
      getPosition: (f: GeoJSON.Feature) => (f.geometry as GeoJSON.Point).coordinates as [number, number],
      getFillColor: [...OI.purple, 235], radiusUnits: "pixels", getRadius: 6, pickable: true,
    })] : []),
  ];
}

export function RiskEvidence({ row: r, params = {} }: { row: RiskRow; params?: RiskRegister["parameters"] }) {
  const source = r.sources.map(riskSource).join(", ");
  const provenance = source ? `Data: ${source}.` : r.level === "field" ? "Confirm on site." : "Source not yet available.";
  const basis = rowBasis(r, params);
  const threshold = r.threshold ? ` Threshold: ${riskWords(r.threshold)}.` : "";
  const details = `${provenance}${threshold}${basis ? ` ${basis.basis}` : ""}`;
  return <>
    <p className="risk-reading" title={details}>{riskWords(evidenceWords(r))} <TagChip tag={r.value_tag as Tag | null} hover={details} /></p>
    {basis && <p className="note risk-basis" data-testid={`risk-basis-${r.id}`}>{basis.basis}</p>}
    <p><b>Field check:</b> {riskWords(basis?.check ?? r.field_check)}</p>
    {r.affects.length > 0 && <p className="note">Affects {r.affects.map(riskWords).join("; ")}</p>}
  </>;
}

/** The link to the country background behind one register row, where the site's country has one
 * written for it; it opens in the side drawer, never as a fold. */
export function BackgroundLink({ row, country, open }: { row: RiskRow; country: string | null; open: (b: CountryBackground) => void }) {
  const b = backgroundFor(country, row.id);
  if (!b) return null;
  return <p className="risk-background">
    <button className="risk-bg-link" onClick={() => open(b)} aria-label={`Country background for ${riskWords(row.item)}`} data-testid={`risk-background-${row.id}`}>Country background</button>
  </p>;
}

/** One country background as the drawer shows it: the country named, the text and its sources. */
export function BackgroundText({ background: b, country }: { background: CountryBackground; country: string | null }) {
  const name = (country && COUNTRY[country]) || "The country";
  return <div className="country-background" data-testid="country-background">
    <p className="note">{name} as a whole, not this site. Each fact is checked against the public source listed below.</p>
    <p>{b.text}</p>
    <h3>Sources</h3>
    <ul>{b.sources.map((s) => <li key={s}>{s}</li>)}</ul>
  </div>;
}

/** The drawer that holds one country background. It is drawn at the app's root, as What's next
 * and Also planned here are, so it covers the top bar rather than sitting under it in the panel. */
export function BackgroundDrawer({ background, country, onClose }: { background: CountryBackground; country: string | null; onClose: () => void }) {
  return createPortal(<Drawer title={`Country background: ${background.title}`} onClose={onClose}>
    <BackgroundText background={background} country={country} />
  </Drawer>, drawerRoot());
}

export function riskThresholdDetails(name: string, parameter: RiskRegister["parameters"][string]): string {
  const source = parameter.sources?.map(riskSource).join(", ");
  const note = riskWords(parameter.note ?? "")
    .replace(/^placeholder:\s*/i, "")
    .trim();
  const provenance = source ? `Source: ${source}.` : parameterBasis(name);
  return note ? `${provenance} ${note.charAt(0).toUpperCase()}${note.slice(1)}` : provenance;
}

export function EnvironmentalScreen({ reg, fw, setFw }: {
  reg: RiskRegister;
  fw: FrameworkKey;
  setFw: (fw: FrameworkKey) => void;
}) {
  const f = reg.screen.frameworks[fw];
  return <>
    <div className="seg risk-frameworks" role="group" aria-label="Assessment framework">
      {FRAMEWORKS.map(([key, label]) => <button key={key} type="button" className={fw === key ? "on" : ""} aria-pressed={fw === key} onClick={() => setFw(key)}>{label}</button>)}
    </div>
    <ScrollBox label="Environmental and social evidence">
      <div className="risk-content">
        <Callout><b>Indicative, not an approval.</b> {riskWords(reg.screen.disclaimer)}</Callout>
        <div className="screen-card" data-testid="screen-card">
          <div className="big">{f.category}</div>
          <p>{riskWords(f.framework)}. Categories: {f.scale.join(", ")}. The screen does not assign {f.top_category || "the highest category"}, and cannot rule it out.</p>
          <ul>{f.reasons.map((reason) => <li key={reason}>{riskWords(reason)}</li>)}</ul>
          <p className="note">Criteria: {f.documents.map(riskWords).join("; ")}.</p>
        </div>
        <h2>Standards to check</h2>
        <ul className="risk-list">
          {reg.screen.standards.map((s) => <li key={s.ps}>
            <h3>{s.title}</h3>
            <p>{riskWords(s.why)}</p>
            <p className="note"><abbr title="International Finance Corporation performance standard">{s.ps}</abbr> · World Bank <abbr title="Environmental and social standard">{s.wb}</abbr> · African Development Bank <abbr title="Operational safeguard">{s.afdb}</abbr></p>
          </li>)}
        </ul>
      </div>
    </ScrollBox>
  </>;
}

export function RisksPage({ study, setMap, tab }: PageProps) {
  const on = (t: string) => tab === t;
  const runId = study.runId;
  const summaryKey = evidenceKey(study);
  const around = useSiteContext(runId);
  const [loaded, setLoaded] = useState<{ key: string; reg: RiskRegister } | null>(null);
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const [closed, setClosed] = useState<string[]>(() => readClosed(runId));
  const [fw, setFw] = useState<FrameworkKey>("ifc");
  const [hazardChoices, setHazardChoices] = useState<Record<string, HazardVisibility>>({});
  const [mit, setMit] = useState<Record<string, string>>({});
  const [background, setBackground] = useState<CountryBackground | null>(null);
  const country = study.site?.site.country.value ?? null;
  const ready = Boolean(study.blocks.block2) && study.status?.run.status !== "running";
  const key = `${runId}/${study.lens}`;
  const mapKey = `${key}/${tab}`;
  // Never show another run's evidence or map while its replacement is loading.
  const reg = ready && loaded?.key === key ? loaded.reg : null;

  useEffect(() => setClosed(readClosed(runId)), [runId]);
  useEffect(() => setBackground(null), [runId, tab]);
  useEffect(() => {
    if (!runId || !ready) return;
    let live = true;
    setFailedKey(null);
    // The current API can assemble this on a cache miss.
    api.risks(runId, study.lens, {}, []).then((r) => {
      if (!live) return;
      rememberSummaryEvidence(summaryKey, { risks: r });
      setLoaded({ key, reg: r });
      let saved: Record<string, string> = {};
      try {
        const parsed: unknown = JSON.parse(localStorage.getItem(mitKey(runId)) ?? "{}");
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          saved = Object.fromEntries(Object.entries(parsed).filter(([, value]) => typeof value === "string"));
        }
      } catch { /* a private window keeps edits for this visit */ }
      setMit(saved);
    }).catch(() => live && setFailedKey(key));
    return () => { live = false; };
  }, [runId, ready, study.lens, key]);

  const hazards = useMemo(() => hazardsForTab(tab, reg), [tab, reg]);
  const shownHazards = useMemo(() => hazards.filter(({ key }) => hazardChoices[mapKey]?.[key] !== false), [hazards, hazardChoices, mapKey]);
  const layers = useMemo(() => [
    ...siteLayer(study.site?.geometry ?? null),
    ...hazardLayers(reg, study.layers, Object.fromEntries(shownHazards.map(({ key }) => [key, true]))),
  ], [reg, study.layers, shownHazards, study.site]);
  const legend = useMemo(() => {
    const items: [string, string, "dot" | "box" | "line"][] = shownHazards.map((h) => [h.label, hex(h.color), h.key === "tree" || h.key === "heritage" ? "dot" : "box"]);
    if (NETWORK_PARTS.some((name) => study.layers[`block7/${name}`]?.features.length)) {
      items.push(["Designed network (faint)", hex(OI.grey), "line"]);
    }
    return items.length ? <Legend title={tab === "mitigations" ? "Mitigations map" : "Hazards and network"} items={items} /> : null;
  }, [shownHazards, study.layers, tab]);
  const hint = reg && hazards.length ? "Open Layers and legend on the map to choose hazards." : null;
  usePageMap(setMap, layers, hint, legend, {
    tooltip: (info: PickingInfo) => {
      if (info.layer?.id === "risk-tree") return "Network sample in global tree cover; check on site.";
      const p = (info.object as GeoJSON.Feature | undefined)?.properties;
      if (!p) return null;
      if (p.depth_m !== undefined) return `100-year flood depth ${String(p.depth_m)} m`;
      return riskWords([p.name, p.class, p.kind].filter(Boolean).map(String).join(", ")) || null;
    },
  });

  const head = <PageHead n={12} title="Risks" question="What could stop or damage the project that the numbers do not show?" page="risks" />;
  if (!runId) return <div>{head}<div className="waiting">Choose a study to read its risk register and safeguards.</div></div>;
  if (ready && failedKey === key && !reg) return <div>{head}<Callout>Risk evidence could not be read. No risk level is inferred from missing data.</Callout></div>;
  if (!reg) return <div>{head}<div className="waiting">Reading this study's risk register and hazard layers…</div></div>;

  const c = counts(reg.rows);
  const countTag = weakestTag(reg.rows.map((r) => r.value_tag as Tag | null));
  const toggle = (id: string, send: boolean) => {
    const next = send ? closed.filter((x) => x !== id) : [...new Set([...closed, id])];
    setClosed(next);
    writeClosed(runId, next);
  };
  const setThreshold = (name: string, raw: string) => {
    const value = Number(raw);
    if (raw.trim() === "" || !Number.isFinite(value) || value === reg.parameters[name].value) {
      study.unstage(thresholdId(name));
    } else study.stage(thresholdChange(name, value));
  };

  return <div data-testid="risks-page" className="panelparts risks-content">
    {head}
    <Narrative page="risks" tab={tab} values={riskNarrativeValues(reg, tab, fw)} computing={null} />
    {hazards.length > 0 && <OnMap title="Hazards">
      <div className="risk-map-controls">
        {hazards.map((h) => <label key={h.key}>{h.label}
          <select aria-label={h.label} value={hazardChoices[mapKey]?.[h.key] === false ? "hide" : "show"} onChange={(e) => {
            const visible = e.target.value === "show";
            setHazardChoices((choices) => ({ ...choices, [mapKey]: { ...choices[mapKey], [h.key]: visible } }));
          }}>
            <option value="show">Shown</option><option value="hide">Hidden</option>
          </select>
        </label>)}
      </div>
      {hazards.some((item) => item.key === "tree") && <p className="note">{treeCoverNote}</p>}
    </OnMap>}
    {on("the-register") && (
      <Headline tiles={<>
        <Tile label="High risks" value={c.high} tag={countTag} />
        <Tile label="Need a site visit" value={c.field} tag={countTag} />
        <Tile label="Not assessed" value={c.not_assessed} tag={countTag} />
      </>} />
    )}
    <PlannedHere page="risks" tab={tab} />
    {on("the-register") && <>
      <p className="note">{screeningNote}</p>
      <Block title="The register">
        <ScrollBox label="The register">
          <table className="t register risk-register">
            <thead><tr><th>Risk and level</th><th>Evidence and next check</th></tr></thead>
            <tbody>{reg.rows.map((r) => <tr key={r.id}>
              <th scope="row"><b>{riskWords(r.item)}</b><LevelChip level={r.level} />
                {r.standards.length > 0 && <p className="note" title="Lender performance standards">{r.standards.join(", ")}</p>}
                <label className="risk-field-choice">Field plan
                  <select aria-label={`Field plan: ${riskWords(r.item)}`} value={r.level === "field" || (!closed.includes(r.id) && r.send_to_field) ? "send" : "closed"} disabled={r.level === "field" || !r.send_to_field} onChange={(e) => toggle(r.id, e.target.value === "send")}>
                    <option value="send">Check in the field</option><option value="closed">{r.send_to_field ? "Already checked" : "Not requested"}</option>
                  </select>
                </label>
                {r.level === "field" && <p className="note">Always needs a site visit.</p>}
              </th>
              <td><RiskEvidence row={r} params={reg.parameters} />
                {r.id === "grid_arrival" && <GridEvidence sheet={study.blocks.block1} />}
                {r.id === "security" && <DisplacementEvidence ctx={around.ctx} />}
                <BackgroundLink row={r} country={country} open={setBackground} />
              </td>
            </tr>)}</tbody>
          </table>
        </ScrollBox>
      </Block>
    </>}
    {on("environmental-and-social") && <EnvironmentalScreen reg={reg} fw={fw} setFw={setFw} />}
    {on("hazards-on-the-map") && <>
      <ScrollBox label="Hazard evidence">
        <div className="risk-content">
          <ul className="risk-list">{HAZARDS.map((h) => {
            const row = reg.rows.find((r) => r.id === h.row);
            const n = reg.layers[h.field].features.length;
            return <li key={h.key}><h2>{h.label}</h2>
              <p>{n ? `${n} ${h.key === "tree" ? "network samples" : "mapped features"} returned.` : "No map features returned for this study."} {row && <LevelChip level={row.level} />}</p>
              {row && <RiskEvidence row={row} params={reg.parameters} />}
            </li>;
          })}</ul>
          <p className="note">{treeCoverNote}</p>
        </div>
      </ScrollBox>
    </>}
    {on("mitigations") && <>
      <p className="note">The register suggests {Object.keys(reg.screen.mitigations).length} actions. It keeps its original risk ratings and the report keeps the original action text.</p>
      <ScrollBox label="Mitigations and thresholds">
        <div className="risk-content">
          <ul className="risk-list">{Object.entries(reg.screen.mitigations).map(([ps, text]) => <li key={ps}>
            <label className="mitigation"><b>{reg.screen.standards.find((s) => s.ps === ps)?.title ?? riskWords(ps)}</b>
              <span className="note" title="Lender performance standard">{ps}</span>
              <textarea aria-label={`Mitigation: ${reg.screen.standards.find((s) => s.ps === ps)?.title ?? ps}`} value={mit[ps] ?? riskWords(text)} rows={3} onChange={(e) => {
                const next = { ...mit, [ps]: e.target.value };
                setMit(next);
                try { localStorage.setItem(mitKey(runId), JSON.stringify(next)); } catch { /* retained for this visit */ }
              }} />
            </label>
          </li>)}</ul>
          <h2>Proposed costs</h2>
          <p className="note">These allowances are not applied to the study's costs or business model.</p>
          {reg.block8_lines.length ? <table className="t risk-costs"><thead><tr><th>Item</th><th>Quantity</th><th>Proposed cost</th></tr></thead><tbody>{reg.block8_lines.map((l) => <tr key={l.line}>
            <td>{riskWords(l.item)}</td><td>{fmt(l.quantity, 1)} {riskWords(l.unit)}</td><td>USD {fmt(l.usd, 0)} <TagChip tag={l.tag as Tag} source="Not yet sourced: proposed allowance" /></td>
          </tr>)}</tbody></table> : <p>No cost allowances proposed by this register.</p>}
          {reg.notes.map((n) => <p className="note" key={n}>{riskWords(n)}</p>)}
          <h2>Thresholds used in this study</h2>
          <p className="note">{screeningNote} Changes are held for the next run.</p>
          <ul className="risk-list">{Object.entries(reg.parameters).map(([name, p]) => {
            const held = heldValue(study.pending, thresholdId(name));
            const details = riskThresholdDetails(name, p);
            return <li key={name}>
              <label className="risk-threshold"><span>{name.replaceAll("_", " ")}</span>
                <input type="number" step="any" aria-label={`Threshold: ${name.replaceAll("_", " ")}`} title={details} key={`${runId}/${name}/${String(held)}`} defaultValue={String(held ?? p.value)} onBlur={(e) => setThreshold(name, e.target.value)} />
                <span>{p.unit} <TagChip tag={held === undefined ? p.tag : "user"} hover={details} /></span>
              </label>
              {held !== undefined && <p className="note">Change held for the next run.</p>}
            </li>;
          })}</ul>
        </div>
      </ScrollBox>
    </>}
    {background && <BackgroundDrawer background={background} country={country} onClose={() => setBackground(null)} />}
  </div>;
}
