// Find sites, Portfolio's tab in the slot the boards drew as Explorer: a user who doesn't know
// where to study picks a region, then a preset or the filters, and reads candidate settlements on
// the map and in a ranked table, each row saying why it passed with its values. Screening only:
// every figure is the country's settlement table, built once; nothing runs until "Run a study here"
// opens Site on the settlement and the user starts the study there. Wealth is a column, never a
// weight.

import { useEffect, useMemo, useRef, useState } from "react";
import { ScatterplotLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { api } from "../api";
import { TagChip } from "../components/Num";
import { Block, ScrollBox } from "../components/ui";
import { RwiLicence } from "../components/RwiLicence";
import type { PageProps } from "../App";
import type { Tag } from "../types";
import { usePageMap } from "./maps";
import {
  candidatesView,
  COMMUNITY_NOTE,
  copySettings,
  defaultSettings,
  EDGE_OUTLINES,
  floodCredit,
  handOff,
  isCommunity,
  km,
  parsedValue,
  passLine,
  PRODUCTIVE_LABEL,
  PRODUCTIVE_PARTS,
  removedLines,
  share,
  scoreText,
  shownValue,
  sourceWords,
  studyPicks,
  unitLabel,
  whole,
  type FindAnswer,
  type FindConfig,
  type FindRow,
  type ParamInfo,
  type Province,
  type ScreenInfo,
  type Settings,
  type Unit,
} from "../findSites";

type SortKey = "rank" | "num_buildings" | "mv_km" | "hv_km" | "wealth_pct";

const NOT_BUILT =
  "The settlement table for this country isn't built yet. Find sites reads one table per country, built once; until it is, there is nothing to screen.";

function tagOf(p: ParamInfo | null): Tag | null {
  if (!p) return null;
  return (p.tag === "D" ? "default" : p.tag) as Tag;
}

function sortValue(r: FindRow, k: SortKey): number {
  const v = k === "rank" ? r.rank : k === "wealth_pct" ? r.wealth_pct : r.values[k];
  return v === null || v === undefined ? Number.POSITIVE_INFINITY : v;
}

export function FindSitesSection({ study, go, setMap }: Pick<PageProps, "study" | "go" | "setMap">) {
  const [cfg, setCfg] = useState<FindConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [iso3, setIso3] = useState("MOZ");
  // what a row is: the country's default unit (communities at 500 m where built) until changed
  const [unit, setUnit] = useState<Unit | null>(null);
  const [provinces, setProvinces] = useState<Province[]>([]);
  const [admin1, setAdmin1] = useState<string | null>(null);
  const [admin2, setAdmin2] = useState<string | null>(null);
  const [preset, setPreset] = useState<string | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [answer, setAnswer] = useState<FindAnswer | null>(null);
  const [busy, setBusy] = useState(false);
  const [sort, setSort] = useState<{ key: SortKey; up: boolean }>({ key: "rank", up: true });
  const [opening, setOpening] = useState<string | null>(null);
  const asked = useRef(0);

  useEffect(() => {
    let live = true;
    api
      .findSitesConfig()
      .then((c) => {
        if (!live) return;
        setCfg(c);
        setSettings(defaultSettings(c));
        if (c.countries.length && !c.countries.some((k) => k.iso3 === "MOZ")) setIso3(c.countries[0].iso3);
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, []);

  const built = cfg?.countries.find((c) => c.iso3 === iso3) ?? null;

  useEffect(() => {
    if (!built) return;
    const units = built.units ?? [];
    setUnit((u) => (u && units.some((x) => x.key === u) ? u : (units[0]?.key ?? "outlines")));
  }, [built]);

  useEffect(() => {
    if (!built || !unit) return;
    let live = true;
    api
      .findSitesRegions(iso3, unit)
      .then((r) => live && setProvinces(r.provinces))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [iso3, built, unit]);

  // the screened rows, asked again a moment after the last change
  useEffect(() => {
    if (!built || !settings || !unit) return;
    const n = ++asked.current;
    const t = window.setTimeout(() => {
      setBusy(true);
      setError(null);
      api
        .findSites({ iso3, unit, admin1, admin2, preset, settings, limit: 200 })
        .then((a) => {
          if (n !== asked.current) return;
          setAnswer(a);
        })
        .catch((e: Error) => n === asked.current && setError(e.message))
        .finally(() => n === asked.current && setBusy(false));
    }, 300);
    return () => window.clearTimeout(t);
  }, [iso3, unit, admin1, admin2, preset, settings, built]);

  const rows = useMemo(() => {
    const out = [...(answer?.rows ?? [])];
    out.sort((a, b) => (sortValue(a, sort.key) - sortValue(b, sort.key)) * (sort.up ? 1 : -1) || a.rank - b.rank);
    return out;
  }, [answer, sort]);

  const layers = useMemo(() => {
    const pts = (answer?.rows ?? []).filter((r) => r.lon !== null && r.lat !== null);
    if (!pts.length) return [];
    return [
      new ScatterplotLayer<FindRow>({
        id: "find-sites",
        data: pts,
        getPosition: (r) => [r.lon as number, r.lat as number],
        getFillColor: (r) => (r.rank <= 10 ? [0, 114, 178, 230] : [86, 180, 233, 190]),
        getRadius: (r) => (r.rank <= 10 ? 8 : 5),
        radiusUnits: "pixels",
        stroked: true,
        getLineColor: [255, 255, 255, 230],
        lineWidthMinPixels: 1,
        pickable: true,
      }),
    ];
  }, [answer]);
  // the map goes to the candidates, and back to them after an open study's site has drawn
  // the map to itself
  const siteKey = study.site?.site.site_id ?? "";
  const fly = useMemo(() => candidatesView(answer, siteKey), [answer, siteKey]);
  const merged = isCommunity(answer?.unit ?? unit);
  const things = merged ? "communities" : "settlements";
  const legend = useMemo(
    () => (
      <div className="legend" data-testid="find-sites-legend">
        <span>Candidate {things}, the first ten darker</span>
      </div>
    ),
    [things],
  );
  usePageMap(setMap, layers, answer && !answer.rows.length ? `No ${merged ? "community" : "settlement"} passes these filters here.` : null, legend, {
    flyTo: fly,
    tooltip: (info: PickingInfo) => {
      const r = info.object as FindRow | undefined;
      if (!r || info.layer?.id !== "find-sites") return null;
      const parts = r.members > 1 ? `, ${r.members} outlines` : "";
      return [`${r.rank}. ${r.name ?? r.dre_id} (${r.admin2 ?? "no district"}${parts})`, scoreText(r.score), ...r.reasons.slice(0, 3)].join("\n");
    },
  });

  if (error && !cfg) return <div className="error">{error}</div>;
  if (!cfg || !settings) return <p className="note">Reading the filters…</p>;

  const pickPreset = (key: string | null) => {
    setPreset(key);
    const p = cfg.presets.find((x) => x.key === key);
    setSettings(copySettings(p ? p.settings : defaultSettings(cfg)));
  };
  const setScreen = (key: string, patch: Partial<Settings["screens"][string]>) =>
    setSettings((s) => (s ? { ...s, screens: { ...s.screens, [key]: { ...s.screens[key], ...patch } } } : s));
  const setWeight = (key: string, w: number) => setSettings((s) => (s ? { ...s, weights: { ...s.weights, [key]: w } } : s));

  const download = () => {
    api
      .findSitesCsv({ iso3, unit, admin1, admin2, preset, settings })
      .then(({ blob, name }) => {
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = name ?? "find-sites.csv";
        a.click();
        URL.revokeObjectURL(url);
      })
      .catch((e: Error) => setError(e.message));
  };

  const runHere = (r: FindRow) => {
    if (r.lon === null || r.lat === null) return;
    setOpening(r.dre_id);
    const { members, note } = studyPicks(r);
    api
      .findSitesEstimate(iso3, r.dre_id, unit)
      .catch(() => null)
      .then((estimate) => {
        handOff({ dreId: r.dre_id, name: r.name, lon: r.lon as number, lat: r.lat as number, estimate, members, note });
        study.reset();
        go("site");
      })
      .finally(() => setOpening(null));
  };

  const head = (label: string, key: SortKey) => (
    <th aria-sort={sort.key === key ? (sort.up ? "ascending" : "descending") : "none"}>
      <button className="link" onClick={() => setSort((s) => ({ key, up: s.key === key ? !s.up : true }))}>
        {label}
      </button>
    </th>
  );
  const province = provinces.find((p) => p.name === admin1) ?? null;
  const preset_ = cfg.presets.find((p) => p.key === preset) ?? null;

  return (
    <div data-testid="find-sites">
      <p className="note">
        Screening only: every figure below comes from layers prepared once per country, and no study runs until you open
        one with “Run a study here” and start it on Site.
      </p>
      <Block title="Where">
        <div className="row" style={{ gap: 12, flexWrap: "wrap" }}>
          <label className="row" style={{ gap: 6 }}>
            <span>Country</span>
            <select value={iso3} onChange={(e) => { setIso3(e.target.value); setAdmin1(null); setAdmin2(null); }} aria-label="country">
              {(cfg.countries.length ? cfg.countries.map((c) => c.iso3) : ["MOZ"]).map((c) => (
                <option key={c} value={c}>
                  {c === "MOZ" ? "Mozambique" : c}
                </option>
              ))}
            </select>
          </label>
          <label className="row" style={{ gap: 6 }}>
            <span>Province</span>
            <select value={admin1 ?? ""} onChange={(e) => { setAdmin1(e.target.value || null); setAdmin2(null); }} aria-label="province" disabled={!built}>
              <option value="">all provinces</option>
              {provinces.map((p) => (
                <option key={p.name} value={p.name}>
                  {p.name} ({p.count.toLocaleString("en-GB")})
                </option>
              ))}
            </select>
          </label>
          <label className="row" style={{ gap: 6 }}>
            <span>District</span>
            <select value={admin2 ?? ""} onChange={(e) => setAdmin2(e.target.value || null)} aria-label="district" disabled={!province}>
              <option value="">all districts</option>
              {(province?.districts ?? []).map((d) => (
                <option key={d.name} value={d.name}>
                  {d.name} ({d.count.toLocaleString("en-GB")})
                </option>
              ))}
            </select>
          </label>
        </div>
        {built && (built.units ?? []).length > 1 && (
          <>
            <div className="row" style={{ gap: 8, marginTop: 8, flexWrap: "wrap" }}>
              <span>Villages drawn in parts</span>
              <div className="seg wraps" role="group" aria-label="merge outlines">
                {built.units.map((u) => (
                  <button key={u.key} className={unit === u.key ? "on" : ""} aria-pressed={unit === u.key} onClick={() => setUnit(u.key)}>
                    {unitLabel(u)}
                  </button>
                ))}
              </div>
            </div>
            <p className="note" data-testid="find-sites-unit">
              {COMMUNITY_NOTE}
            </p>
          </>
        )}
        {!built && <p className="note" data-testid="find-sites-not-built">{NOT_BUILT}</p>}
      </Block>

      <Block title="Start from a preset">
        {/* five buttons: they wrap at a phone's width rather than clip the last, at 390 px */}
        <div className="seg wraps" role="group" aria-label="presets">
          {cfg.presets.map((p) => (
            <button key={p.key} className={preset === p.key ? "on" : ""} aria-pressed={preset === p.key} onClick={() => pickPreset(p.key)} title={p.summary}>
              {p.label}
            </button>
          ))}
          <button className={preset === null ? "on" : ""} aria-pressed={preset === null} onClick={() => pickPreset(null)}>
            Defaults
          </button>
        </div>
        <p className="note">{preset_ ? preset_.summary : "Each preset only sets the filters below; change any of them."}</p>
        <p className="note" data-testid="wealth-tension">
          {cfg.wealth.tension} Wealth is shown as a column, its percentile within the region: it doesn't rank or filter the
          list.
        </p>
        <RwiLicence />
        {floodCredit(built?.sources) && (
          <p className="note" data-testid="find-sites-flood-credit">
            {floodCredit(built?.sources)}
          </p>
        )}
      </Block>

      <Block title="Filters">
        <table className="kv" data-testid="find-sites-filters">
          <tbody>
            {cfg.screens.map((s: ScreenInfo) => {
              const st = settings.screens[s.key];
              return (
                <tr key={s.key}>
                  <td>
                    {/* the box and its words on one line, a long label wrapping beside the box, so
                        every filter reads the same way */}
                    <label className="row filter-label" style={{ gap: 6 }}>
                      <input type="checkbox" checked={st.on} onChange={(e) => setScreen(s.key, { on: e.target.checked })} aria-label={s.label} />
                      <span>{s.label}</span>
                    </label>
                  </td>
                  <td>
                    {s.kind === "unserved" ? (
                      <span className="note">
                        dark at night in the latest year, most buildings unlit in 2020, and under{" "}
                        {share(cfg.unserved_parts[2]?.value as number)} of buildings served by a mapped line
                      </span>
                    ) : (
                      <span className="row" style={{ gap: 4 }}>
                        <span>{s.kind === "max" ? "at most" : "at least"}</span>
                        <input
                          type="number"
                          style={{ width: 80 }}
                          value={shownValue(s, st.value)}
                          onChange={(e) => setScreen(s.key, { value: parsedValue(s, e.target.value) })}
                          aria-label={`${s.label}, threshold`}
                          disabled={!st.on}
                        />
                        {s.kind === "range" && (
                          <>
                            <span>to</span>
                            <input
                              type="number"
                              style={{ width: 80 }}
                              value={shownValue(s, st.value2)}
                              placeholder="no limit"
                              onChange={(e) => setScreen(s.key, { value2: parsedValue(s, e.target.value) })}
                              aria-label={`${s.label}, upper threshold`}
                              disabled={!st.on}
                            />
                          </>
                        )}
                        <span>{s.unit ?? "%"}</span>
                      </span>
                    )}
                  </td>
                  <td>
                    <TagChip tag={tagOf(s.param)} source={s.param?.sources.join("; ") || null} hover={s.param?.basis ?? null} />
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
        <p className="note" data-testid="find-sites-edge-outlines">
          {EDGE_OUTLINES}
        </p>
        <h4>Ranking</h4>
        <p className="note">The order is a weighted mean of each settlement's percentiles within the region. A weight of 0 leaves a part out.</p>
        <div className="row" style={{ gap: 12, flexWrap: "wrap" }}>
          {cfg.terms.map((t) => (
            <label key={t.key} className="row" style={{ gap: 4 }}>
              <span>{t.key === "productive" ? PRODUCTIVE_LABEL : t.label}</span>
              <input
                type="number"
                min={0}
                max={5}
                step={1}
                style={{ width: 56 }}
                value={settings.weights[t.key] ?? 0}
                onChange={(e) => setWeight(t.key, Math.max(0, Number(e.target.value) || 0))}
                aria-label={`${t.key === "productive" ? PRODUCTIVE_LABEL : t.label}, weight`}
              />
            </label>
          ))}
        </div>
        <p className="note" data-testid="find-sites-productive-parts">
          {PRODUCTIVE_PARTS}
        </p>
      </Block>

      {error && <div className="error">{error}</div>}
      {busy && <p className="note">Screening…</p>}
      {answer && (
        <Block title="Candidates">
          <p data-testid="find-sites-pass">
            <b>{passLine(answer)}</b>
          </p>
          {removedLines(answer, cfg.screens).length > 0 && <p className="note">{removedLines(answer, cfg.screens).join("; ")}.</p>}
          {/* the wealth sentences are said once, under the presets */}
          {answer.notes.filter((n) => n !== cfg.wealth.tension && n !== cfg.wealth.note).map((n) => (
            <p key={n} className="note">
              {n}
            </p>
          ))}
          <div className="row" style={{ gap: 8 }}>
            <button onClick={download} disabled={!answer.passed}>
              Download CSV
            </button>
            {answer.passed > answer.rows.length && (
              <span className="note">The table shows the first {answer.rows.length}; the CSV holds all {answer.passed.toLocaleString("en-GB")}.</span>
            )}
          </div>
          {estimateNote}
          <ScrollBox label="Candidate settlements">
            <table className="data" data-testid="find-sites-table">
              <thead>
                <tr>
                  {head("Rank", "rank")}
                  <th>{isCommunity(answer.unit) ? "Community" : "Settlement"}</th>
                  <th>District</th>
                  {head("Buildings", "num_buildings")}
                  {head("Medium-voltage line", "mv_km")}
                  {head("High-voltage line", "hv_km")}
                  <th>Substation</th>
                  <th>Lit in 2020</th>
                  {head("Wealth percentile, within the region", "wealth_pct")}
                  <th>Why it passed</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.dre_id}>
                    <td>{r.rank}</td>
                    <td title={r.members > 1 ? r.member_names.filter(Boolean).join(", ") : undefined}>
                      {r.name ?? "unnamed"}
                      {r.members > 1 && <span className="note"> · {r.members} outlines</span>}
                    </td>
                    <td>{r.admin2 ?? "n/a"}</td>
                    <td>{whole(r.values.num_buildings)}</td>
                    <td title={sourceWords(r.sources.mv_source)}>
                      {km(r.values.mv_km)}, <span className="note">{sourceWords(r.sources.mv_source)}</span>
                    </td>
                    <td title={sourceWords(r.sources.hv_source)}>{km(r.values.hv_km)}</td>
                    <td>{km(r.values.substation_km)}</td>
                    <td>{share(r.values.lit_share)}</td>
                    <td>{r.wealth_pct === null ? "n/a" : Math.round(r.wealth_pct)}</td>
                    <td>
                      <details>
                        <summary>{r.reasons.length} reasons</summary>
                        <ul>
                          {r.reasons.map((x) => (
                            <li key={x}>{x}</li>
                          ))}
                        </ul>
                      </details>
                    </td>
                    <td>
                      <button className="primary" onClick={() => runHere(r)} disabled={opening !== null || r.lon === null}>
                        {opening === r.dre_id ? "Opening…" : "Run a study here"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ScrollBox>
        </Block>
      )}
    </div>
  );
}

const estimateNote = (
  <p className="note">
    “Run a study here” opens Site on the settlement, with its outline proposed, or on a community with all its outlines picked as one study, and an estimate of the study's time and compute cost. Nothing starts until you start it there.
  </p>
);

