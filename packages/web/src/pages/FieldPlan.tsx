import { useEffect, useMemo, useState } from "react";
import { GeoJsonLayer, PolygonLayer, ScatterplotLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { api } from "../api";
import { fmt } from "../components/Num";
import { Narrative } from "../components/Narrative";
import { Block, Callout, Headline, PageHead, ScrollBox, Tile } from "../components/ui";
import { CheckLists, FieldPending, FormDownloads, HouseholdSample, coverage, fieldNarrativeValues, fieldWords } from "./fieldPlanContent";
import { OnMap } from "../map/onMap";
import "./fieldPlan.css";
import { fieldplanAnswer } from "../answers";
import { siteLayer } from "../map/MapView";
import type { PageProps } from "../App";
import type { Values } from "../narrative";
import type { FC, FieldPlan, FieldUploadRow, FieldValidation } from "../types";
import { Legend, usePageMap } from "./maps";
import { OI, hex, type RGB } from "./legends";
import { readClosed } from "./Risks";
import { evidenceKey, rememberSummaryEvidence } from "../summaryEvidence";

export { SwingBar, fieldHref } from "./fieldPlanContent";

const POINT_COLORS: Record<string, RGB> = {
  plot: OI.ink,
  route: OI.blue,
  unreachable: OI.vermillion,
  existing_line: OI.purple,
  business: OI.orange,
  building: OI.green,
};
// a home's 100 m cell: with homes to visit, or holding a point that stands at a home
const CELL_VISIT: RGB = OI.green;
const CELL_AT_HOME: RGB = OI.blue;

type FieldPoint = FieldPlan["points"][number];

/** A cell's square as a ring, from its bounds (west, south, east, north). */
export function cellRing(b: readonly number[]): [number, number][] {
  const [w, s, e, n] = b;
  return [
    [w, s],
    [e, s],
    [e, n],
    [w, n],
    [w, s],
  ];
}

/** The plan's points split for the map: the cells of homes, drawn as their squares, and the
 * points that stay points (shops, schools, plots, route points away from homes). */
export function splitPoints(points: readonly FieldPoint[]): { cells: FieldPoint[]; points: FieldPoint[] } {
  const cells = points.filter((p) => p.kind === "cell" && Array.isArray(p.bounds) && p.bounds.length === 4);
  // Earlier runs returned sampled homes as building points. Keep those homes off this map.
  return { cells, points: points.filter((p) => p.kind !== "cell" && !(p.kind === "building" && /\bresidential\b/i.test(p.label))) };
}

/** A cell to visit in a line: its id, the homes to visit of the homes it holds, the rule. */
export function cellLine(c: FieldPoint): string {
  const n = c.homes ?? 0;
  const of = c.homes_in_cell ?? null;
  const visit = n ? `${n} ${n === 1 ? "home" : "homes"} to visit${of !== null ? ` of ${of}` : ""}` : "no home to visit";
  return `${c.id}: ${visit}${c.rule ? `. ${c.rule}` : ""}`;
}

const POINT_LABEL: Record<string, string> = {
  plot: "power-house plots",
  route: "route corners and junctions",
  unreachable: "unreachable buildings",
  existing_line: "existing lines",
  business: "businesses",
  // the sample's homes are cells: what stays a point is a building that is not a home
  building: "sampled buildings",
};

const FIELD_MAPS: Record<string, {
  points?: "all" | string[];
  cells?: "all" | "sample";
  sections?: true;
  homeCells?: true;
  visitLabel?: string;
  hint: string;
}> = {
  "what-to-check-in-order": { points: "all", cells: "all", hint: "Hover a place to see its field check." },
  "household-sample": { sections: true, cells: "sample", homeCells: true, visitLabel: "Sampled home cells", hint: "Hover a survey section or home cell to see its sample." },
  "who-to-meet": { points: ["business"], visitLabel: "Business interviews", hint: "Hover a business to see what to ask." },
  "schedule-and-budget": { points: ["route", "plot", "existing_line", "unreachable"], visitLabel: "Route and site checks", hint: "These points show where to check the route and site during the visit." },
  forms: { points: "all", cells: "all", homeCells: true, hint: "Use the points and cell identifiers with the field downloads." },
  "field-returns": { homeCells: true, hint: "Use these cell identifiers in the household return template." },
};

const SHOW_FIELD_LAYERS = { sections: true, visits: true, cells: true };
type FieldVisibility = typeof SHOW_FIELD_LAYERS;

export function fieldMapData(plan: FieldPlan | null, sections: FC | undefined, tab: string) {
  const view = FIELD_MAPS[tab];
  const { cells, points } = splitPoints(plan?.points ?? []);
  const kinds = view?.points;
  return {
    sections: view?.sections && sections?.features.length ? sections : undefined,
    cells: view?.cells === "all" ? cells : view?.cells === "sample" ? cells.filter((c) => (c.homes ?? 0) > 0) : [],
    points: kinds === "all" ? points : points.filter((point) => kinds?.includes(point.kind)),
    homeCells: view?.homeCells ? plan?.home_cells ?? [] : [],
  };
}

const WHO_KEY = "gisele.who";
const deskKey = (run: string) => `gisele.field_of.${run}`;

function store(key: string, value?: string): string | null {
  try {
    if (value !== undefined) localStorage.setItem(key, value);
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function fieldLayers(
  { sections, cells, points, homeCells }: ReturnType<typeof fieldMapData>,
  show: FieldVisibility,
  geometry: GeoJSON.Geometry | null,
) {
  return [
    ...siteLayer(geometry),
    ...(sections && show.sections ? [new GeoJsonLayer({
      id: "field-sections", data: sections, filled: true, stroked: true,
      getFillColor: [...OI.blue, 20], getLineColor: [...OI.blue, 190],
      getLineWidth: 2, lineWidthUnits: "pixels", pickable: true,
    })] : []),
    ...(show.cells && homeCells.length ? [new PolygonLayer({
      id: "field-home-cells",
      data: homeCells,
      getPolygon: (d: { bounds: number[] }) => cellRing(d.bounds),
      filled: false,
      stroked: true,
      getLineColor: [...OI.ink, 70] as [number, number, number, number],
      lineWidthUnits: "pixels",
      getLineWidth: 1,
      pickable: true,
    })] : []),
    ...(show.visits && cells.length ? [new PolygonLayer({
      id: "field-cells",
      data: cells,
      getPolygon: (d: FieldPoint) => cellRing(d.bounds as number[]),
      filled: true,
      stroked: true,
      getFillColor: (d: FieldPoint) => [...((d.homes ?? 0) > 0 ? CELL_VISIT : CELL_AT_HOME), 110] as [number, number, number, number],
      getLineColor: (d: FieldPoint) => [...((d.homes ?? 0) > 0 ? CELL_VISIT : CELL_AT_HOME), 255] as [number, number, number, number],
      lineWidthUnits: "pixels",
      getLineWidth: 2,
      pickable: true,
    })] : []),
    ...(show.visits && points.length ? [new ScatterplotLayer({
      id: "field-points",
      data: points,
      getPosition: (d: FieldPlan["points"][number]) => [d.lon, d.lat],
      getFillColor: (d: FieldPlan["points"][number]) => [...(POINT_COLORS[d.kind] ?? OI.ink), 235],
      getLineColor: [255, 253, 249, 255],
      stroked: true,
      lineWidthUnits: "pixels",
      getLineWidth: 1.5,
      radiusUnits: "pixels",
      getRadius: 6,
      pickable: true,
    })] : []),
  ];
}

export function FieldPlanPage({ study, setMap, tab }: PageProps) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  const runId = study.runId;
  const summaryKey = evidenceKey(study);
  const key = `${runId}/${study.lens}`;
  const mapKey = `${key}/${tab}`;
  const [visibility, setVisibility] = useState({ key: mapKey, show: SHOW_FIELD_LAYERS });
  const show = visibility.key === mapKey ? visibility.show : SHOW_FIELD_LAYERS;
  const sections = study.layers["block2/sections"];
  useEffect(() => setVisibility({ key: mapKey, show: SHOW_FIELD_LAYERS }), [mapKey]);
  const [loaded, setLoaded] = useState<{ key: string; plan: FieldPlan } | null>(null);
  const [failedKey, setFailedKey] = useState<string | null>(null);
  const ready = Boolean(study.blocks.block2) && study.status?.run.status !== "running";
  const plan = ready && loaded?.key === key ? loaded.plan : null;

  // The API still builds this read on demand. Visit edits wait for saved plans and the shared Run
  // action; map and sub-page changes never request a new plan.
  useEffect(() => {
    if (!runId || !ready) return;
    let live = true;
    setLoaded(null);
    setFailedKey(null);
    api
      .fieldPlan(runId, {
        days: 5,
        team: 4,
        meeting: true,
        lens: study.lens,
        // block 10's rows closed on the Risks page stay out of the plan
        closed: readClosed(runId).join(",") || undefined,
      })
      .then((p) => {
        if (!live) return;
        rememberSummaryEvidence(summaryKey, { fieldPlan: p });
        setLoaded({ key, plan: p });
      })
      .catch(() => live && setFailedKey(key));
    return () => {
      live = false;
    };
  }, [runId, ready, study.lens, key]);

  const mapData = useMemo(() => fieldMapData(plan, sections, tab), [plan, sections, tab]);
  const layers = useMemo(() => fieldLayers(mapData, show, study.site?.geometry ?? null), [mapData, study.site, show]);
  const legend = useMemo(() => {
    const items: [string, string, "box" | "dot" | "line"][] = [];
    if (show.sections && mapData.sections) items.push(["Survey sections", hex(OI.blue), "box"]);
    if (show.visits) {
      const kinds = new Set(mapData.points.map(p => p.kind));
      for (const [kind, label] of Object.entries(POINT_LABEL)) {
        if (kinds.has(kind)) items.push([label, hex(POINT_COLORS[kind]), "dot"]);
      }
      if (mapData.cells.some(c => (c.homes ?? 0) > 0)) items.push(["100 m cell with homes to visit", hex(CELL_VISIT), "box"]);
      if (mapData.cells.some(c => (c.homes ?? 0) <= 0)) items.push(["100 m cell with a point at a home", hex(CELL_AT_HOME), "box"]);
    }
    if (show.cells && mapData.homeCells.length) items.push(["every 100 m cell of homes", hex(OI.grey), "line"]);
    return items.length ? <Legend title="Field visit" items={items} /> : null;
  }, [mapData, show]);
  usePageMap(setMap, layers, legend ? FIELD_MAPS[tab]?.hint ?? null : null, legend, {
    tooltip: (info: PickingInfo) => {
      if (info.layer?.id === "field-sections") {
        const p = (info.object as GeoJSON.Feature | undefined)?.properties;
        if (typeof p?.section !== "number") return null;
        const sample = plan?.samples.find(s => s.section === p.section);
        const households = sample?.households ?? p.households;
        return `Section ${p.section + 1}${households != null ? `, ${households} households` : ""}${sample ? `, ${sample.sample} interviews (${coverage(sample.sample, sample.households)})` : ""}`;
      }
      if (info.layer?.id === "field-home-cells") {
        const c = info.object as { homes: number } | undefined;
        return c ? `${c.homes} ${c.homes === 1 ? "home" : "homes"} in this 100 m cell` : null;
      }
      const o = info.object as FieldPlan["points"][number] | undefined;
      return o ? fieldWords(`${o.label}\n${o.question}`) : null;
    },
  });

  const head = (
    <PageHead n={13} title="Field plan" question="What has to be checked on the ground, and how do the answers come back?" page="fieldplan" />
  );
  if (!runId) {
    return (
      <div>
        {head}
        <div className="waiting">Fix a site and let its run land; the plan is derived from the run.</div>
      </div>
    );
  }
  if (!ready || (!plan && failedKey !== key)) {
    return (
      <div>
        {head}
        <div className="waiting">The plan is drawn from the run's outputs once they land.</div>
      </div>
    );
  }
  if (!plan) {
    return (
      <div>
        {head}
        <Callout>The field plan could not be read.</Callout>
      </div>
    );
  }
  const p = plan;
  const days = p.parameters.days?.value;
  const team = p.parameters.team?.value;
  const fits = !p.notes.some((n) => n.includes("do not fit"));
  const controls: [keyof FieldVisibility, string][] = [];
  if (mapData.sections) controls.push(["sections", "Survey sections"]);
  if (mapData.cells.length || mapData.points.length) controls.push(["visits", FIELD_MAPS[tab]?.visitLabel ?? "Places to visit"]);
  if (mapData.homeCells.length) controls.push(["cells", "All home cells"]);

  return (
    <div data-testid="fieldplan-page" className="panelparts field-plan">
      {head}
      {!on("field-returns") && <Narrative page="fieldplan" tab={tab} values={fieldNarrativeValues(p, tab, Boolean(mapData.sections))} computing={null} />}
      {controls.length > 0 && <OnMap title="Field visit">
        <div className="field-map-controls">
          {controls.map(([layer, label]) => <label key={layer}>{label}
            <select aria-label={label} value={show[layer] ? "show" : "hide"} onChange={(e) => {
              setVisibility({ key: mapKey, show: { ...show, [layer]: e.target.value === "show" } });
            }}>
              <option value="show">Shown</option><option value="hide">Hidden</option>
            </select>
          </label>)}
        </div>
      </OnMap>}
      {on("what-to-check-in-order") && (
        <Headline
          tiles={
            <>
              <Tile
                label="checks ranked by what each moves"
                value={p.items.filter((i) => !i.prerequisite).length}
                notag
                sub={`after ${p.items.filter((i) => i.prerequisite).length} prerequisites`}
              />
              <Tile label="household interviews" value={p.sample_total} notag sub={`across ${p.samples.length} sections`} />
              <Tile
                label="field budget"
                value={`${fmt(p.budget.low_usd, 0)} to ${fmt(p.budget.high_usd, 0)}`}
                unit="USD"
                tag="default"
                sub={typeof days === "number" && typeof team === "number" ? `${days} days, a team of ${team}` : undefined}
              />
            </>
          }
        >
          {!fits && typeof days === "number" && typeof team === "number" && fieldplanAnswer(p.items.filter((i) => i.prerequisite).length, fits, days, team)}
        </Headline>
      )}
      {on("what-to-check-in-order") && <CheckLists plan={p} />}
      {on("household-sample") && <HouseholdSample plan={p} hasSections={Boolean(mapData.sections)} />}
      {on("schedule-and-budget") && (
        <ScrollBox label="Visit schedule and budget">
          <Block title="Schedule">
            <ol className="schedule">
              {p.schedule.map((d) => (
                <li key={d.day}>
                  <b>Day {d.day}</b>
                  {d.interviews > 0 && <span className="muted"> ({d.interviews} interviews)</span>}
                  <ul>
                    {d.tasks.map((t, i) => <li key={i}>{fieldWords(t)}</li>)}
                  </ul>
                </li>
              ))}
            </ol>
            {p.notes.length > 0 && <ul className="notes">
              {p.notes.map((n, i) => <li key={i}>{fieldWords(n)}</li>)}
            </ul>}
          </Block>
          <Block title="Budget">
            <p className="note">{fieldWords(p.budget.basis)}. The local rates are not yet sourced.</p>
            <table className="t">
              <tbody>
                {p.budget.lines.map((l) => (
                  <tr key={l.line}>
                    <td>{fieldWords(l.line)}</td>
                    <td className="muted">{fieldWords(l.basis)}</td>
                    <td className="n">USD {fmt(l.usd, 0)}</td>
                  </tr>
                ))}
                <tr>
                  <th scope="row">Low to high</th>
                  <td className="muted">Visit cost range</td>
                  <td className="n"><b>USD {fmt(p.budget.low_usd, 0)} to {fmt(p.budget.high_usd, 0)}</b></td>
                </tr>
              </tbody>
            </table>
            {p.budget.within_cap === false && <Callout>The high end is above the recorded budget cap.</Callout>}
            <FieldPending id="field-cost-comparisons">Visit cost comparisons with the local area, district, province and country will appear when a comparable reference set is available.</FieldPending>
            <FieldPending id="field-visit-options">Changes to the days, team, community meeting, budget cap and included checks will join the Run button when the field plan is saved with the study.</FieldPending>
          </Block>
        </ScrollBox>
      )}
      {on("who-to-meet") && <>
        <p className="note">Start with the required meetings in What to check, then visit the businesses whose activity needs confirming. Use the Key informants or Business survey form to record answers.</p>
        <ScrollBox label="People to meet and decisions">
          <BusinessesToInterview list={(((study.blocks.block4 as Record<string, unknown> | undefined)?.interview_list ?? []) as Record<string, unknown>[])} />
          <Block title="Key informants">
            {p.informants.length ? <ul className="field-people">{p.informants.map(k => <li key={k.who}>
              <h3>{fieldWords(k.who)}</h3><p>{k.questions.map(fieldWords).join(" ")}</p>
              <p className="muted">Informs: {fieldWords(k.sets)}. Return: {fieldWords(k.returns_to)}.</p>
            </li>)}</ul> : <p>No key informants were returned for this study.</p>}
          </Block>
          <Block title="Decisions the field has to make">
            {p.decisions.length ? <ul className="field-people">{p.decisions.map(d => <li key={d.question}>
              <h3>{fieldWords(d.question)}</h3><p>Discuss with {fieldWords(d.asked_at)}. Informs: {fieldWords(d.sets)}.</p>
            </li>)}</ul> : <p>No field decisions were returned for this study.</p>}
          </Block>
        </ScrollBox>
      </>}
      {on("forms") && <FormDownloads plan={p} runId={runId} lens={study.lens}><HomeCells plan={p} /></FormDownloads>}
      {on("field-returns") && (
      <Returns key={runId} runId={runId} deskRun={study.status?.run.params?.field_of ?? null} plan={p} lens={study.lens} />
      )}
    </div>
  );
}

type ComparisonRows = Awaited<ReturnType<typeof api.fieldCompare>>["rows"];

export function fieldReturnNarrativeValues(uploads: FieldUploadRow[] | null, comparison: ComparisonRows | null, lens: string): Values {
  const latest = (uploads ?? []).reduce((last, upload) => {
    const date = Date.parse(upload.created);
    return Number.isFinite(date) ? Math.max(last, date) : last;
  }, -Infinity);
  const example = comparison?.find((row) => row.lens === lens && row.figure && Number.isFinite(row.desk) && Number.isFinite(row.field) && Number.isFinite(row.difference));
  const measure = example?.unit ? ` ${fieldWords(example.unit)}` : "";
  return {
    accepted_return_count: uploads ? fmt(uploads.length, 0) : null,
    returns_as_of: Number.isFinite(latest) ? new Intl.DateTimeFormat("en-GB", { dateStyle: "long" }).format(latest) : null,
    field_change_summary: example && example.desk !== null && example.field !== null
      ? `the desk figure for ${fieldWords(example.figure)} was ${fmt(example.desk, 2)}${measure} and the field figure is ${fmt(example.field, 2)}${measure}`
      : "desk-to-field comparisons will appear once the study applies field evidence",
  };
}

function Returns({
  runId,
  deskRun,
  plan,
  lens,
}: {
  runId: string;
  // the desk run this field re-run came from, kept with it on the server; a field re-run made before that is found in the browser that pressed re-run
  deskRun: string | null;
  plan: FieldPlan;
  lens: string;
}) {
  const [kind, setKind] = useState(plan.schemas[0]?.kind ?? "household_survey");
  const [who, setWho] = useState(() => store(WHO_KEY) ?? "");
  const [result, setResult] = useState<FieldValidation | null>(null);
  const [uploads, setUploads] = useState<FieldUploadRow[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [comparison, setComparison] = useState<{ desk: string; rows: ComparisonRows } | null>(null);
  const desk = deskRun ?? store(deskKey(runId));
  const compare = comparison?.desk === desk ? comparison.rows : null;

  useEffect(() => {
    let live = true;
    api
      .fieldUploads(runId)
      .then((r) => live && setUploads((previous) => {
        const ids = new Set(r.uploads.map((upload) => upload.id));
        return [...r.uploads, ...(previous ?? []).filter((upload) => !ids.has(upload.id))];
      }))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [runId]);

  useEffect(() => {
    if (!desk) return;
    let live = true;
    api
      .fieldCompare(desk, runId)
      .then((r) => live && setComparison({ desk, rows: r.rows }))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [desk, runId]);

  const schema = plan.schemas.find((s) => s.kind === kind);

  async function onFile(file: File) {
    setBusy(true);
    setMsg(null);
    try {
      if (who) store(WHO_KEY, who);
      const text = await file.text();
      const r = await api.fieldUpload(runId, { kind, text, filename: file.name, who: who || undefined });
      setResult(r.validation);
      const upload = r.upload;
      if (upload) setUploads((u) => (u ?? []).some((item) => item.id === upload.id) ? u : [...(u ?? []), upload]);
    } catch {
      setMsg("The file could not be uploaded. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const values = fieldReturnNarrativeValues(uploads, compare, lens);
  return <>
    <Narrative page="fieldplan" tab="field-returns" values={values} computing={null} />
    <Block title="Field returns">
      {values.accepted_return_count != null && <p className="note">Accepted files: {values.accepted_return_count}{values.returns_as_of ? `. Latest received ${values.returns_as_of}` : ""}.</p>}
      <FieldPending id="field-returns-run">Applying validated field files through the Run button is planned. You can check and store files here.</FieldPending>
      <FieldPending id="field-return-history">A correction history will appear when the study can retain rejected file summaries. For now, use the row numbers shown immediately after validation.</FieldPending>
      <FieldPending id="field-return-map">Accepted household returns will appear by survey cell when counts by cell are available.</FieldPending>
      <div className="row">
        <label>
          File{" "}
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            {plan.schemas.map((s) => (
              <option key={s.kind} value={s.kind}>
                {fieldWords(s.title)}
              </option>
            ))}
          </select>
        </label>
        <label>
          Your label <input value={who} placeholder="How should we label your uploads?" onChange={(e) => setWho(e.target.value)} />
        </label>
        <input
          type="file"
          accept=".csv,text/csv"
          disabled={busy}
          aria-label="return file"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) void onFile(f);
            e.target.value = "";
          }}
        />
      </div>
      {kind === "household_survey" && (
        <p className="muted" data-testid="return-cell-id">
          Each row names its home&apos;s 100 m cell by the cell&apos;s label on the field map, never its building: a home never
          leaves the tool as a point.
        </p>
      )}
      {schema && (
        <p className="muted">
          {fieldWords(schema.slot)}. Columns, as the file&apos;s first row spells them (* for one every row needs):{" "}
          {/* the file's own headers, which an upload must match: kept as written */}
          <span data-reader-keep>{schema.columns.map((c) => (c.required ? `${c.name}*` : c.name)).join(", ")}</span>.
          {schema.applies ? "" : ` ${fieldWords(schema.note)}.`}
        </p>
      )}
      <p className="muted">Uploads are visible to anyone with this link, labelled with your label.</p>
      {result && (
        <div className={result.ok ? "ok" : "warn"}>
          {result.ok
            ? `Checked: ${result.rows} rows, kept.`
            : `Not kept: ${result.problems.length} problems, the first: ${result.problems
                .slice(0, 5)
                .map((x) => `row ${x.row ?? "-"} ${x.column ?? ""} ${fieldWords(x.message)}`)
                .join("; ")}`}
        </div>
      )}
      {uploads?.length ? (
        <>
          <table className="t">
            <thead>
              <tr>
                <th>File</th>
                <th>Kind</th>
                <th>Rows</th>
                <th>By</th>
              </tr>
            </thead>
            <tbody>
              {uploads.map((u) => (
                <tr key={u.id}>
                  <td>{u.filename}</td>
                  <td>{u.kind.replaceAll("_", " ")}</td>
                  <td className="n">{u.rows ?? ""}</td>
                  <td>{u.who ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>

        </>
      ) : null}
      {msg && <p>{msg}</p>}
      {compare && compare.length > 0 && (
        <>
          <h4>Desk against field</h4>
          <table className="t">
            <thead>
              <tr>
                <th>Lens</th>
                <th>Figure</th>
                <th>Unit</th>
                <th>Desk</th>
                <th>Field</th>
                <th>Difference</th>
              </tr>
            </thead>
            <tbody>
              {compare.map((r, i) => (
                <tr key={i}>
                  <td>{r.lens}</td>
                  <td>{r.figure}</td>
                  <td>{r.unit ?? ""}</td>
                  <td className="n">{r.desk === null ? "" : fmt(r.desk, 2)}</td>
                  <td className="n">{r.field === null ? "" : fmt(r.field, 2)}</td>
                  <td className="n">{r.difference === null ? "" : fmt(r.difference, 2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Block>
  </>;
}

/** The homes to visit, by 100 m cell: the files give a home's cell, never its point, with the rule
 * for choosing the homes on the ground. */
export function HomeCells({ plan }: { plan: FieldPlan }) {
  const { cells } = splitPoints(plan.points);
  const visit = cells.filter((c) => (c.homes ?? 0) > 0);
  if (!cells.length) return null;
  const sample = plan.home_sample ?? visit.reduce((n, c) => n + (c.homes ?? 0), 0);
  return (
    <div data-testid="home-cells">
      <p className="note">
        Homes to visit: {fmt(sample, 0)} in {fmt(visit.length, 0)} {visit.length === 1 ? "cell" : "cells"} of 100 m. A home never
        leaves the tool as a point: the files and the map give its cell, and the team chooses the homes in it by the rule.
        {cells.length > visit.length &&
          ` ${fmt(cells.length - visit.length, 0)} more ${cells.length - visit.length === 1 ? "cell holds" : "cells hold"} a point that stands at a home.`}
      </p>
      <ul className="note">
        {visit.map((c) => (
          <li key={c.id}>{cellLine(c)}</li>
        ))}
      </ul>
    </div>
  );
}

/** Who to interview among the businesses (the productive use step's list): each business's type
 * and why the field team should see it, as a list, not a fold. */
export function BusinessesToInterview({ list }: { list: Record<string, unknown>[] }) {
  if (!list.length) return <Block title="Businesses to interview"><p>No businesses needing a classification check were returned for this study. The Business survey can still record businesses found during the visit.</p></Block>;
  return (
    <Block title="Businesses to interview">
      <p className="note">
        The businesses the field team should visit first: {list.length} whose type the tool guessed from the map, so a visit confirms
        what they do and how much power they would use.
      </p>
      <ul data-testid="businesses-to-interview">
        {list.map((x, i) => (
          <li key={String(x.id ?? i)}>
            <b>{fieldWords(String(x.type ?? "a business"))}</b>: {fieldWords(interviewReason(String(x.reason ?? "")))}
          </li>
        ))}
      </ul>
    </Block>
  );
}

const PLACES: Record<string, string> = {
  "roadside-medium-large": "a medium or large building by the road",
  "roadside-strip": "a building in a strip along the road",
};

/** Why a business is on the list, in plain words: where the building stands, and that its type
 * was guessed from the country's mix of businesses. */
export function interviewReason(reason: string): string {
  const m = reason.match(/^twin rule \w+:([a-z-]+): type drawn from the sector shares$/);
  if (!m) return reason;
  const where = PLACES[m[1]] ?? `a building the map marks as ${m[1].replace(/-/g, " ")}`;
  return `${where}; its type was guessed from the country's mix of businesses.`;
}
