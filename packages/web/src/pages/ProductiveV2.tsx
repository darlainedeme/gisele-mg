// Productive use v2, the preview: behind the switch on the productive page, default off.
// #/productive/1 what is there, /2 what the place could support (scored candidates and the
// archetype it reads as), /3 a business case per activity. Every figure is a potential, and the
// PRODUSE sentence stands on each sub-page. With the switch off nothing here is computed: page 5 is
// block 4's alone and /3 shows the cases the run stored.

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ProductivePopulation } from "./ProductivePopulation";
import { nationalRank, tieNote, SITE_EVIDENCE_PINS, type National } from "../productiveV2Format";
import { GeoJsonLayer } from "@deck.gl/layers";
import type { Layer } from "@deck.gl/core";
import { api } from "../api";
import { pollProductive, type PollClock } from "../productivePoll";
import { BarsH } from "../components/charts";
import { TagChip, fmt } from "../components/Num";
import { Block, Callout, Headline, More, PageHead, Parts, ScrollBox, Story, Tile } from "../components/ui";
import { PlannedHere } from "../components/Planned";
import { productiveAnswer, weakestTag } from "../answers";
import { siteLayer } from "../map/MapView";
import type { PageProps } from "../App";
import type { Band, FC, Tag, Value } from "../types";
import { blockState, type Study } from "../study";
import { BlockWait, usd, type Rec } from "./common";
import { MapspamLicence } from "../components/MapspamLicence";
import { readsMapspam } from "../content/licences";
import { V2_KEY, v2SwitchOn } from "../productiveV2Switch";
import { tourIsReadOnly } from "../tour/state";
import { OI, hex, type RGB } from "./legends";
import { Legend, points, usePageMap, type RGBA } from "./maps";

const EVENT = "gisele-productive-v2";

/** The switch "Productive use v2 (preview)", default off, kept per viewer. */
export function useV2Switch(): [boolean, (on: boolean) => void] {
  const read = v2SwitchOn;
  const [on, setOn] = useState<boolean>(read);
  useEffect(() => {
    const f = () => setOn(read());
    window.addEventListener(EVENT, f);
    return () => window.removeEventListener(EVENT, f);
  }, []);
  const set = (v: boolean) => {
    try {
      window.localStorage.setItem(V2_KEY, v ? "on" : "off");
    } catch {
      // private window: the switch still works for this page's life
    }
    setOn(v);
    window.dispatchEvent(new Event(EVENT));
  };
  return [on, set];
}

/** The switch; `onSet` runs after a change (Found here keeps its tab with it). */
export function V2Switch({ onSet }: { onSet?: () => void } = {}) {
  const [on, set] = useV2Switch();
  return (
    <label className="row" title="the evidence-based productive use engine, a preview: it changes no number of the run">
      <input
        type="checkbox"
        checked={on}
        onChange={(e) => {
          set(e.target.checked);
          onSet?.();
        }}
      />{" "}
      Productive use v2 (preview)
    </label>
  );
}

// block 4's statuses of an activity found on the ground or given by the user
// (gisele.api.productive_wiring.FOUND), as Found here names them
export const FOUND: Record<string, string> = {
  existing: "found on the map, typed from its tags",
  existing_untyped: "found on the map, its type drawn from the sector shares",
  surveyed: "from the field survey",
  pinned: "pinned",
  anchor: "an anchor load",
};

/** Block 4's found activities on the map: its loads layer without the expected users. */
function foundLayer(all: FC | undefined): FC | undefined {
  if (!all?.features) return undefined;
  return { ...all, features: all.features.filter((f) => String(f.properties?.status) in FOUND) };
}

/** Found here while the preview's switch is off: what block 4 found on the ground or was given,
 * read from the run as stored, so the tab, Productive use's default then, never opens on a lone
 * switch. */
export function FoundHere({ study, keepTab }: { study: Study; keepTab: () => void }) {
  const b = study.blocks.block4 as Rec | undefined;
  if (!b) return <BlockWait study={study} block="block4" what="Productive use" />;
  const found = ((b.loads as Rec[] | undefined) ?? []).filter((u) => String(u.status) in FOUND);
  const n = found.length;
  const years = (b.by_year as Rec[] | undefined) ?? [];
  const users = (years[Math.min(4, years.length - 1)]?.users as Band | undefined) ?? null;
  const peak = b.peak_kw as Value<number> | undefined;
  return (
    <>
      <Headline
        tiles={
          <>
            <Tile
              label="businesses found on the ground"
              value={n}
              tag={weakestTag(found.map((u) => u.tag as Tag | null)) ?? "proxy"}
            />
            <Tile
              label="productive users by year 5, found and expected"
              value={users?.p50 ?? null}
              tag="default"
              digits={1}
              sub={users ? `P10 to P90 ${fmt(users.p10, 1)} to ${fmt(users.p90, 1)}` : undefined}
            />
            <Tile label="productive peak, year 5" v={peak ?? null} digits={1} />
          </>
        }
      >
        {productiveAnswer(n, users?.p50 ?? null)}
      </Headline>
      {/* the switch above the table, so the table's box ends the tab (Narrow is 420 px) */}
      <div className="note">
        <V2Switch onSet={keepTab} /> The preview adds what the place could support and a business case per activity. Turning
        it on changes no number of the run.
      </div>
      {n > 0 && (
        <ScrollBox label="Businesses found here">
          <table className="t" data-testid="found-here">
            <thead>
              <tr>
                <th>Activity</th>
                <th>How it was found</th>
                <th className="n">Rated kW</th>
                <th className="n">kWh a day, year 1</th>
                <th>Tag</th>
              </tr>
            </thead>
            <tbody>
              {found.map((u) => (
                <tr key={String(u.id)}>
                  <td>{String(u.type_name ?? u.type_id)}</td>
                  <td className="note">{FOUND[String(u.status)]}</td>
                  <td className="n">{fmt(Number(u.rated_kw), 2)}</td>
                  <td className="n">{fmt(Number(u.daily_kwh_year1), 2)}</td>
                  <td>
                    <TagChip tag={u.tag as Tag} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollBox>
      )}
    </>
  );
}

export function V2Tabs({ on, go }: { on: 0 | 1 | 2 | 3; go: PageProps["go"] }) {
  const tabs: [0 | 1 | 2 | 3, string, PageProps["go"] extends (p: infer P) => void ? P : never][] = [
    [0, "Block 4", "productive"],
    [1, "1. What is there", "productive1"],
    [2, "2. What it could support", "productive2"],
    [3, "3. Business cases", "productive3"],
  ];
  return (
    <div className="seg subtabs" role="tablist" aria-label="Productive use v2">
      {tabs.map(([n, label, page]) => (
        <button key={n} className={on === n ? "on" : ""} role="tab" aria-selected={on === n} onClick={() => go(page)}>
          {label}
        </button>
      ))}
    </div>
  );
}

export function Produse({ v2 }: { v2: Rec | null }) {
  return (
    <Callout kind="info">
      Every figure here is a <b>potential</b>, never a forecast. {String(v2?.produse ?? "")}{" "}
      <span className="note">{String(v2?.produse_counterweight ?? "")}</span>
    </Callout>
  );
}

// the preview's own pins, per run, kept with the switch
const PINS: Record<string, Rec[]> = {};
const RESULTS: Record<string, Rec> = {};

// nothing is asked of the API while the switch is off (it computes the preview on each
// call); interface v3 opens the productive page on a tab of the preview, so the guard is
// what keeps a visit with the switch off from computing it
function useV2(study: PageProps["study"], pins: Rec[], on: boolean, saved: boolean): { v2: Rec | null; error: string | null; busy: boolean; retry: () => void } {
  const runId = study.runId;
  const ready = blockState(study, "block4") === "ready" && blockState(study, "block2") === "ready";
  const key = `${runId}|${saved}|${JSON.stringify(pins)}`;
  const [v2, setV2] = useState<Rec | null>(RESULTS[key] ?? null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setV2(RESULTS[key] ?? null);
    setError(null);
    setBusy(false);
    if (!on || !runId || !ready) return;
    if (RESULTS[key]) {
      setV2(RESULTS[key]);
      return;
    }
    return watchPreview(runId, pins, saved, key, (s) => {
      setV2(s.v2);
      setError(s.error);
      setBusy(s.busy);
    });
  }, [on, runId, ready, key, pins, attempt, saved]);
  return { v2, error, busy, retry: () => setAttempt((n) => n + 1) };
}

export interface PreviewState {
  v2: Rec | null;
  error: string | null;
  busy: boolean;
}

/** Asks for the run's productive-use results until they are ready, the saved ones for a run with
 * productive users from population, else the preview; after a minute without them it stops with a
 * message the page shows beside Try again. Returns the stop function. */
export function watchPreview(
  runId: string,
  pins: Rec[],
  saved: boolean,
  key: string,
  set: (s: PreviewState) => void,
  clock?: PollClock,
): () => void {
  set({ v2: null, error: null, busy: true });
  return pollProductive(
    () => (saved && pins.length === 0 ? api.productiveStored(runId) : api.productiveV2(runId, { pins, overrides: {} })),
    (r) => {
      const shown = r.status === "unavailable" ? { unavailable: true, message: r.message } : (r.v2 as Rec | undefined) ?? r;
      if (r.status !== "unavailable") RESULTS[key] = shown;
      set({ v2: shown, error: null, busy: false });
    },
    (message) => set({ v2: null, error: message, busy: false }),
    clock,
  );
}

/** The saved placements on the map, each with its activity's name, its score, the years it is
 * active as a business and the years it is a household entrepreneur's home with a shop (shop-like
 * places only), and no ids. */
export function placementRows(population: Rec, cands: Rec[]): { lon: number; lat: number; props: Rec }[] {
  const names = Object.fromEntries(cands.map((c) => [String(c.activity_id), String(c.name)]));
  return ((population.placements ?? []) as Rec[])
    .filter((p) => p.kept)
    .map((p) => {
      const years = (p.years as number[] | undefined) ?? [];
      const homes = (p.entrepreneur_years as number[] | undefined) ?? [];
      return {
        lon: Number(p.lon),
        lat: Number(p.lat),
        props: {
          activity: names[String(p.activity_id)] ?? String(p.activity_id).replace(/_/g, " "),
          score: p.score,
          ...(years.length || !homes.length ? { active_years: years.join(", ") } : {}),
          ...(homes.length ? { home_with_a_shop_in_years: homes.join(", ") } : {}),
        },
      };
    });
}

const GROUP_COLOR: Record<string, RGB> = {
  village: OI.orange,
  surplus: OI.blue,
  local: OI.green,
  hospitality: OI.purple,
};

function pointsOf(id: string, rows: { lon: number; lat: number; props: Rec }[], color: (p: Rec) => RGB, radius = 7): Layer[] {
  if (!rows.length) return [];
  const data: GeoJSON.FeatureCollection = {
    type: "FeatureCollection",
    features: rows.map((r) => ({ type: "Feature", geometry: { type: "Point", coordinates: [r.lon, r.lat] }, properties: r.props })),
  };
  return [
    new GeoJsonLayer({
      id,
      data,
      pointType: "circle",
      filled: true,
      stroked: true,
      getPointRadius: radius,
      pointRadiusUnits: "pixels",
      getFillColor: (f: GeoJSON.Feature) => [...color(f.properties as Rec), 235] as RGBA,
      getLineColor: [255, 253, 249, 255],
      getLineWidth: 1.5,
      lineWidthUnits: "pixels",
      pickable: true,
    }),
  ];
}

const n = (x: unknown): number | null => (typeof x === "number" && Number.isFinite(x) ? x : null);
const months = (x: unknown) => (n(x) === null ? "never" : `${fmt(n(x) as number, 1)} months`);

/** A case's simple payback, or why it has none: a stored case missing its revenue or its capital is
 * not computable and says what it misses, never "never". */
export function paybackWords(c: Rec): string {
  // finance on: the case is the pre-finance use, so its payback is withheld
  if (((c.finance ?? {}) as Rec).status === "pre-finance case") return "withheld: the case is its pre-finance use";
  const cap = (c.capability ?? {}) as Rec;
  if (cap.status === "not computable") {
    const missing = ((cap.missing as string[]) ?? []).map((m) => m.replace("_usd", "").replace(/_/g, " "));
    return missing.length ? `not computable (${missing.join(", ")} missing)` : "not computable";
  }
  return months(c.payback_months);
}

export function ProductiveV2Page({ study, setMap, go, sub, part = "support" }: PageProps & { sub: 1 | 2 | 3; part?: "kind" | "support" }) {
  const [preferredPreview] = useV2Switch();
  const preview = preferredPreview && !tourIsReadOnly();
  const b4 = study.blocks.block4 as Rec | undefined;
  // a run with productive users from population reads its saved results, which computes
  // nothing, so the tour's read-only guard does not hold it back
  const populationOn = ((b4?.parameters as Rec | undefined)?.population_productive as Rec | undefined)?.value === true
    || study.status?.run.params.assumptions?.["block4.population_productive"] === true;
  const on = preview || populationOn;
  const runId = study.runId ?? "";
  const [pins, setPins] = useState<Rec[]>(PINS[runId] ?? []);
  const [pinKind, setPinKind] = useState("hammer_mill");
  const [pinning, setPinning] = useState(false);
  const { v2, error, busy, retry } = useV2(study, pins, on, populationOn);
  const existing = ((v2?.existing as Rec[] | undefined) ?? []).filter((e) => n(e.lon) !== null);
  const cands = (v2?.candidates as Rec[] | undefined) ?? [];
  const foundHere = !on && sub === 1;
  const found = useMemo(() => foundLayer(study.layers["block4/loads"]), [study.layers]);
  const layers = useMemo(() => {
    const base = siteLayer(study.site?.geometry ?? null);
    if (foundHere) return [...base, ...points("v2-found", found, OI.blue, 6)];
    if (!v2) return base;
    if (sub === 2) {
      const population = v2.population_productive as Rec | undefined;
      if (population) {
        const groups = Object.fromEntries(cands.map((c) => [String(c.name), String(c.group)]));
        return [...base, ...pointsOf("population-candidates", placementRows(population, cands), (p) => GROUP_COLOR[groups[String(p.activity)]] ?? OI.ink)];
      }
      const rows = cands
        .filter((c) => c.gates_passed && c.placement)
        .map((c) => {
          const p = c.placement as Rec;
          return { lon: Number(p.lon), lat: Number(p.lat), props: { activity: c.name, score: c.score, rule: p.rule, note: p.note } as Rec };
        });
      const groups: Record<string, string> = Object.fromEntries(cands.map((c) => [String(c.name), String(c.group)]));
      return [...base, ...pointsOf("v2-candidates", rows, (p) => GROUP_COLOR[groups[String(p.activity)]] ?? OI.ink)];
    }
    const rows = existing.map((e) => ({
      lon: Number(e.lon),
      lat: Number(e.lat),
      props: { activity: e.name, status: e.status, source: e.source } as Rec,
    }));
    return [...base, ...pointsOf("v2-existing", rows, (p) => (p.status === "pinned" ? OI.vermillion : OI.blue), 6)];
  }, [study.site, v2, sub, cands, existing, foundHere, found]);
  const legend = useMemo(
    () =>
      sub === 2 ? (
        <Legend
          title="Potential activities"
          items={[
            ["village processing", hex(OI.orange), "dot"],
            ["surplus chains", hex(OI.blue), "dot"],
            ["local trade and services", hex(OI.green), "dot"],
            ["hospitality", hex(OI.purple), "dot"],
          ]}
        />
      ) : foundHere ? (
        <Legend title="Productive use" items={[["a business found here", hex(OI.blue), "dot"]]} />
      ) : (
        <Legend
          title="Productive use v2"
          items={[
            ["found by block 4", hex(OI.blue), "dot"],
            ["pinned", hex(OI.vermillion), "dot"],
          ]}
        />
      ),
    [sub, foundHere],
  );
  usePageMap(
    setMap,
    layers,
    pinning
      ? "Click the map to pin the activity where it stands."
      : foundHere
        ? "Each business block 4 found here. Hover for its type and load."
        : populationOn ? "Saved productive locations: modelled potential to check in the field."
          : "Productive use v2 (preview): every point is a potential.",
    legend,
    pinning
      ? {
          drawMode: "point",
          onPoint: (p: [number, number]) => {
            const next = [...pins, { kind: pinKind, source: "pinned on the v2 preview", lon: p[0], lat: p[1] }];
            PINS[runId] = next;
            setPins(next);
            setPinning(false);
          },
        }
      : {},
  );
  const head = (
    <>
      <PageHead page="productive" n={5} title="Productive use" question="What could this place earn from power, and on what terms?" />
      <ProductivePopulation data={v2 ?? b4} />
    </>
  );
  if (foundHere) {
    return (
      <>
        {head}
        <FoundHere study={study} keepTab={() => go("productive1")} />
      </>
    );
  }
  // Business cases' Coming later line, drawn by the page (PLACED_BY_PAGE), on every return of the
  // tab, waiting or not
  const later = sub === 3 ? <PlannedHere page="productive" tab="business-cases" /> : null;
  if ((!on || populationOn) && sub === 3) {
    return (
      <>
        {head}
        {later}
        <StoredCases study={study} />
      </>
    );
  }
  if (!on) {
    return (
      <>
        {head}
        <Callout kind="info">
          Productive use v2 is a preview behind a switch. Turn it on to see it; it changes no number of the run. <V2Switch />
        </Callout>
      </>
    );
  }
  if (error) return (<>{head}{later}<div className="error">{error} <button onClick={retry}>Try again</button></div></>);
  if (!v2) return (<>{head}{later}<div className="note" role="status">{busy ? "Preparing the productive-use results..." : "Waiting for the community and demand results."}</div></>);
  if (v2.unavailable) return (<>{head}{later}<div className="note">{String(v2.message)} <button onClick={retry}>Try again</button></div></>);
  const fallbacks = (v2.fallbacks as string[]) ?? [];
  const warnings = (v2.warnings as string[]) ?? [];
  // the warnings and the sources, after a tab's content, or as Business cases' last part
  const trailer = (
    <>
      {warnings.length > 0 && (
        <More title="Warnings" count={`${warnings.length}`}>
          {warnings.map((w) => (
            <div key={w} className="note">{w}</div>
          ))}
        </More>
      )}
      {/* no per-page source list (Productive use): every source is on Settings, Data and licences;
         a licence that asks for its notice keeps it here */}
      <p className="note" data-testid="sources-pointer">
        Every source this page reads is listed on{" "}
        <button className="link" onClick={() => go("settings", "data-and-licences")}>
          Settings, Data and licences
        </button>
        .
      </p>
      {readsMapspam(v2.sources as string[]) && <MapspamLicence />}
    </>
  );
  return (
    <>
      {head}
      <Produse v2={v2} />
      {fallbacks.map((f) => (
        <Callout key={f}>{f}</Callout>
      ))}
      {sub === 1 && <WhatIsThere v2={v2} pins={pins} setPins={(p) => ((PINS[runId] = p), setPins(p))} pinKind={pinKind} setPinKind={setPinKind} pinning={pinning} setPinning={setPinning} />}
      {sub === 2 && <WhatItCouldSupport v2={v2} part={part} />}
      {sub === 3 && <BusinessCases v2={v2} extra={[{ id: "sources", title: "Warnings and sources", body: <Block title="Warnings and sources">{trailer}</Block> }]} />}
      {sub !== 3 && trailer}
    </>
  );
}

function WhatIsThere({
  v2,
  pins,
  setPins,
  pinKind,
  setPinKind,
  pinning,
  setPinning,
}: {
  v2: Rec;
  pins: Rec[];
  setPins: (p: Rec[]) => void;
  pinKind: string;
  setPinKind: (k: string) => void;
  pinning: boolean;
  setPinning: (b: boolean) => void;
}) {
  const ex = (v2.existing as Rec[]) ?? [];
  const byType: Record<string, number> = {};
  for (const e of ex) byType[String(e.name)] = (byType[String(e.name)] ?? 0) + 1;
  const kinds = [
    ...((v2.candidates as Rec[]) ?? []).map((c) => [String(c.activity_id), String(c.name)] as [string, string]),
    ...SITE_EVIDENCE_PINS,
  ];
  return (
    <>
      <Story>
        Layer one: what block 4 found on the map, mapped to the v2 catalogue, plus what you pin. {ex.filter((e) => e.status === "pinned").length} pinned,{" "}
        {ex.filter((e) => e.status !== "pinned").length} found.
      </Story>
      <Block title="Pin an activity" how="A mill, a cold room or any catalogue activity the tags miss: pinned here it gets its business case in /3 at once. Pins stay in this preview.">
        <div className="row">
          <select value={pinKind} onChange={(e) => setPinKind(e.target.value)}>
            {kinds.map(([id, name]) => (
              <option key={id} value={id}>{name}</option>
            ))}
          </select>
          <button onClick={() => setPinning(!pinning)}>{pinning ? "cancel" : "pin on the map"}</button>
          {pins.length > 0 && <button onClick={() => setPins([])}>clear {pins.length} pins</button>}
        </div>
      </Block>
      <Block title="By activity" how="Found by block 4 (its layer one) and pinned, by v2 activity.">
        <BarsH rows={Object.entries(byType).sort((a, b) => b[1] - a[1]).map(([label, value]) => ({ label, value, color: "var(--oi-blue)" }))} />
      </Block>
      <More title="Every activity found or pinned" count={`${ex.length}`}>
        <div className="tw">
          <table className="t">
            <thead><tr><th>Activity</th><th>Status</th><th>Tag</th><th>Where from</th></tr></thead>
            <tbody>
              {ex.map((e) => (
                <tr key={String(e.id)}>
                  <td>{String(e.name)}</td>
                  <td>{String(e.status)}</td>
                  <td><TagChip tag={e.tag as Tag} /></td>
                  <td className="note">{String(e.source)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </More>
    </>
  );
}

/** What kind of place this is (the archetypes) and what it could support (the scored candidates),
 * two sub-pages. The site's features with their sources are no longer listed here: every source is
 * on Settings, Data and licences. */
function WhatItCouldSupport({ v2, part }: { v2: Rec; part: "kind" | "support" }) {
  const arch = (v2.archetypes as Rec[]) ?? [];
  const cands = (v2.candidates as Rec[]) ?? [];
  const passing = cands.filter((c) => c.gates_passed);
  const fired = arch.filter((a) => a.triggered);
  return (
    <>
      {part === "kind" && (
        <Story>
          {fired.length
            ? `This place reads as: ${fired.map((a) => String(a.name).toLowerCase()).join(", ")}.`
            : "This place reads as none of the seven archetypes."}{" "}
          An archetype is a kind of community the geography points to, such as a fishing village or a market town, and it decides which
          activities are worth scoring. The strength tells a strong one from a place that only just qualifies.
        </Story>
      )}
      {part === "support" && (
        <>
          <Story>
            {passing.length} of {cands.length} activities pass their gates. The scores say where a place is like places where the activity
            already exists; they rank, they don't decide.
          </Story>
          <div className="tiles">
            <Tile label="Top candidate keeps first place" value={n(v2.top_candidate_stability)} unit="of weight draws" tag="default" digits={2} />
            <Tile label="Candidates passing their gates" value={passing.length} tag="default" />
          </div>
        </>
      )}
      {part === "kind" && <Block title="Archetypes" how="Seven community archetypes triggered by geography. Every clause must hold; alternatives inside a clause are either-or.">
        <div className="tw">
          <table className="t">
            <thead><tr><th>Archetype</th><th>Reads as</th><th>At low, central, high thresholds</th><th>Strength</th><th>Clauses</th></tr></thead>
            <tbody>
              {arch.map((a) => {
                const at = (a.triggered_at as Record<string, boolean>) ?? {};
                return (
                  <tr key={String(a.archetype_id)}>
                    <td>{String(a.name)}</td>
                    <td>{a.triggered ? "yes" : a.unknown ? "unknown" : "no"}{a.prompt ? ` · ${String(a.prompt)}` : ""}</td>
                    <td>{["low", "central", "high"].map((k) => (at[k] ? "yes" : "no")).join(" / ")}</td>
                    <td>
                      {n(a.strength) === null ? "-" : fmt(n(a.strength) as number, 2)}
                      {nationalRank(a.national as National) ? (
                        <div className={`note band-${String((a.national as Rec).band)}`}>{nationalRank(a.national as National)}</div>
                      ) : null}
                    </td>
                    <td className="note">
                      {((a.clauses as Rec[]) ?? [])
                        .map((c) => `${String(c.feature).replace(/_/g, " ")} ${c.op === "min" ? ">=" : c.op === "max" ? "<=" : "is"} ${c.threshold ?? "true"}: ${c.value === null ? "unknown" : String(c.value)}${c.holds ? " ✓" : c.holds === false ? " ✗" : " ?"}`)
                        .join("; ")}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Block>}
      {part === "kind" && arch
        .filter((a) => ((a.strength_terms as Rec[]) ?? []).length > 0)
        .map((a) => (
          <More key={`st-${String(a.archetype_id)}`} title={`What makes the ${String(a.name).toLowerCase()} strong or weak`} count={fmt(Number(a.strength), 2)}>
            <p className="note">
              The strength is {String(a.strength_basis)}. The trigger says whether the place could be one; the strength tells a strong one from a place
              that is merely by the water.{" "}
              {a.national ? `Ranked against ${String((a.national as Rec).source)}.` : "No national ranking on these terms yet."}
            </p>
            <div className="tw">
              <table className="t">
                <thead><tr><th>Term</th><th>Value</th><th>Function</th><th>Score</th><th>Weight</th><th>Source</th></tr></thead>
                <tbody>
                  {((a.strength_terms as Rec[]) ?? []).map((t) => (
                    <tr key={String(t.criterion_id)}>
                      <td>{String(t.criterion_id)}</td>
                      <td>{t.value === null ? "unknown" : String(t.value)}</td>
                      <td>{String(t.function)}</td>
                      <td>{fmt(Number(t.score), 2)}</td>
                      <td>{fmt(Number(t.weight), 2)}</td>
                      <td className="note">{String(t.source)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </More>
        ))}
      {part === "support" && (
      <Block title="Scored candidates" how="Score = weighted sum of resource, market and demand support, zero when a gate fails; the raw score beside it. Surplus chains also show the geometric mean.">
        <div className="tw">
          <table className="t">
            <thead><tr><th>#</th><th>Activity</th><th>Score</th><th>Resource</th><th>Market</th><th>Demand</th><th>Gates</th><th>Maturity</th><th>Where</th></tr></thead>
            <tbody>
              {cands.map((c) => {
                const comp = (c.components as Record<string, number | null>) ?? {};
                const p = c.placement as Rec | null;
                return (
                  <tr key={String(c.activity_id)}>
                    <td>{String(c.rank)}{tieNote(c.tied_with as string[]) ? "=" : ""}</td>
                    <td>
                      {String(c.name)}
                      {tieNote(c.tied_with as string[]) ? <div className="note">{tieNote(c.tied_with as string[])}</div> : null}
                    </td>
                    <td>{fmt(Number(c.score), 2)}{c.gates_passed ? "" : ` (raw ${fmt(Number(c.raw), 2)})`}</td>
                    <td>{comp.resource === null ? "-" : fmt(Number(comp.resource), 2)}</td>
                    <td>{comp.market === null ? "-" : fmt(Number(comp.market), 2)}</td>
                    <td>{comp.demand === null ? "-" : fmt(Number(comp.demand), 2)}</td>
                    <td>{c.gates_passed ? "pass" : `fails ${((c.failed_gates as string[]) ?? []).join(", ")}`}</td>
                    <td>{String(c.maturity ?? "")}</td>
                    <td className="note">{p ? String(p.rule).replace(/_/g, " ") : "-"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Block>
      )}
    </>
  );
}

/** The business cases the run stored while the preview's switch is off: each at the tariff the
 * lens's block 9 bills a productive kWh at, read from their tariff-free parts on the server, and
 * each activity's bill. A run that stored none (v2 not on, or a run from before) says so beside
 * the switch. */
function StoredCases({ study }: { study: Study }) {
  const runId = study.runId ?? "";
  const landed = study.blocks.block9 !== undefined;
  const [got, setGot] = useState<Rec | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!runId) return;
    let live = true;
    api
      .productiveCases(runId, study.lens)
      .then((r) => live && (setGot(r as Rec), setError(null)))
      .catch((e: unknown) => live && setError(String(e)));
    return () => {
      live = false;
    };
  }, [runId, study.lens, landed]);
  if (error) return <div className="error">{error}</div>;
  if (!got) return <div className="note">Reading the run's business cases...</div>;
  if (!got.stored) {
    return (
      <Callout kind="info">
        This run stores no business cases: productive use v2 was not on, or the run is from before they were stored with it. The preview computes them
        live. <V2Switch />
      </Callout>
    );
  }
  const t = Number(got.tariff_usd_kwh);
  const v2 = {
    business_cases: got.business_cases,
    reference_tariffs: got.reference_tariffs,
    tariff_usd_kwh: t,
    tariff_source: `the tariff block 9 bills a productive kWh at under the ${String(got.lens)} lens, the run's cases priced from their stored parts`,
    calendar: {},
    features: {},
  };
  return (
    <>
      <Callout kind="info">
        The run's own business cases, stored with it and shown at USD {fmt(t, 3)}/kWh, the tariff block 9 bills a productive kWh at. The preview
        computes them again live, with your pins. <V2Switch />
      </Callout>
      <DiscountNote rate={n(got.lens_rate)} lens={String(got.lens ?? "lens")} />
      <BusinessCases
        v2={v2}
        stored
        planned={false}
        extra={[{ id: "bills", title: "Bills", body: <ScrollBox label="Bills"><Bills bills={(got.bills as Rec) ?? {}} rate={n(got.payment_rate)} tariff={t} /></ScrollBox> }]}
      />
    </>
  );
}

/** Each activity's bill for block 6's design year: block 4's kWh by activity as block 9 bills them,
 * at its productive tariff, adding up to block 9's. The gross bill and the amount collected are
 * separate columns, and productive energy no activity carries is its own row. */
export function Bills({ bills, rate, tariff }: { bills: Rec; rate: number | null; tariff: number }) {
  const rows = (bills.rows as Rec[]) ?? [];
  if (!rows.length) return null;
  const collected = (x: unknown) => (n(x) === null ? "n/a" : usd(n(x)));
  const unallocated = rows.some((r) => r.kind === "unallocated");
  return (
    <Block
      title={`Each activity's bill, year ${String(bills.year)}`}
      how="Block 4's kWh by activity less the customers the connection cost cap leaves out and the energy not served, at the tariff block 9 bills a productive kWh at: together, the productive energy block 9 bills that year. Collected is the gross bill times block 9's payment rate, applied once."
    >
      <div className="tw">
        <table className="t" data-testid="activity-bills">
          <thead>
            <tr>
              <th>Activity</th><th>How</th><th>Users</th><th>kWh a year</th><th>Bill a month</th><th>Bill a year</th><th>Collected a year</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td>{String(r.name)}</td>
                <td>{String(r.kind).replace(/_/g, " ")}</td>
                <td>{n(r.units) === null ? "" : fmt(Number(r.units), 0)}</td>
                <td>{fmt(Number(r.kwh), 0)}</td>
                <td>{usd(n(r.usd_month))}</td>
                <td>{usd(n(r.usd_year))}</td>
                <td>{collected(r.collected_usd_year)}</td>
              </tr>
            ))}
            <tr>
              <td><b>Total</b></td><td></td><td></td>
              <td><b>{fmt(Number(bills.kwh), 0)}</b></td>
              <td><b>{usd(Number(bills.usd_year) / 12)}</b></td>
              <td><b>{usd(n(bills.usd_year))}</b></td>
              <td><b>{collected(bills.collected_usd_year)}</b></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div className="note">
        At USD {fmt(tariff, 3)}/kWh{rate !== null ? `; block 9 collects ${fmt(100 * rate, 0)}% of the gross bill, its payment rate, once` : ""}.
        {unallocated ? " The unallocated row is productive energy in block 4's load that no activity row carries." : ""}
        {bills.mismatch ? " The activity rows hold more energy than block 4's load that year: shown as stored, they do not reconcile." : ""}
        {bills.reconciliation === "reconciled within the display threshold" && n(bills.residual_kwh)
          ? ` The total is block 9's billed energy; the activity rows differ from it by ${fmt(Number(bills.residual_kwh), 2)} kWh, below the 0.5 kWh display threshold.`
          : ""}
        {bills.basis_note ? ` ${String(bills.basis_note)}` : ""}
      </div>
    </Block>
  );
}

export function DiscountNote({ rate, lens }: { rate: number | null; lens: string }) {
  return (
    <div className="note" data-testid="discount-note">
      Discounted payback: over each machine's catalogue life, at year end,{" "}
      {rate === null ? "with no rate, so not computable" : `at ${fmt(100 * rate, 1)}% real`}, the run's {lens} rate, not the business owner's own
      cost of capital, which the tool does not model. Simple payback stays the headline.
    </div>
  );
}

/** A stored venture's discounted payback over its machine's catalogue life at the run's lens rate,
 * beside the simple payback, which stays the headline. */
export function discountedWords(dp: unknown): string {
  if (!dp || typeof dp !== "object") return "n/a";
  const d = dp as Rec;
  if (d.status === "pays back") return `year ${String(d.year)}${d.later_deficit ? ", falls back later" : ""}`;
  if (d.status === "not computable") {
    const missing = ((d.missing as string[]) ?? []).map((m) => m.replace("_usd", "").replace(/_/g, " "));
    return `not computable (${missing.join(", ")} missing)`;
  }
  return `not within its ${String(d.horizon_years)}-year life, ${usd(n(d.remaining_usd))} short`;
}

/** Lever 3 on: a kept candidate's case is its reference-throughput case, not its first years'. */
export function referenceWords(comp: unknown): string {
  const c = (comp ?? {}) as Rec;
  return c.status === "reference throughput"
    ? ` · reference throughput, from year ${String(c.from_year)}; years before at ${fmt(100 * Number(c.retained_throughput), 0)}% of throughput`
    : "";
}

/** How a stored case's activity is in the run. */
export function inRunWords(ir: unknown): string {
  const r = (ir ?? {}) as Rec;
  const found = Number(r.found ?? 0);
  const words = [found ? `${found} found` : "", Number(r.candidate ?? 0) ? "sized in" : ""].filter(Boolean);
  return words.join(", ") || "not in the run";
}

// `extra`: the parts a caller adds after the cases' own (the stored run's bills, the preview's
//          warnings and sources), so nothing follows a part's scroll box
// `planned`: whether it draws the tab's Coming later line itself (the stored run's caller draws
// it, on its waiting returns too)
function BusinessCases({ v2, stored = false, extra = [], planned = true }: { v2: Rec; stored?: boolean; extra?: { id: string; title: string; body: ReactNode }[]; planned?: boolean }) {
  const cases = (v2.business_cases as Rec[]) ?? [];
  const lines = (v2.reference_tariffs as Record<string, number>) ?? {};
  const machines = cases.filter((c) => n(c.revenue_usd) !== null && c.model !== "service");
  const services = cases.filter((c) => c.model === "service");
  return (
    <>
      <Story>
        A business case per activity: what the place could produce, sell locally and export, the power it takes, and the payback beside the
        Handbook's range. Central at USD {fmt(Number(v2.tariff_usd_kwh), 3)}/kWh: {String(v2.tariff_source)}. The fee is never tuned to pass.
      </Story>
      {/* above the parts, as their last can end in a box that scrolls */}
      {planned && <PlannedHere page="productive" tab="business-cases" />}
      <Parts
        label="Parts of the business cases"
        parts={[
          {
            id: "machines",
            title: "Machines and processing",
            body: (
              <>
              <Block title="Machines and processing" how="Q = min(capacity, supply, local demand). Payback = capex over the monthly margin, flagged outside Table 3.4's range, with the payback at each tariff line and the throughput and tariff at which it would pay back in 12 months.">
                {(() => {
                  const cal = (v2.calendar as Rec) ?? {};
                  const f = (v2.features as Record<string, Rec>) ?? {};
                  const ggp = f.ggcmi_maize_planting_day?.value;
                  const ggm = f.ggcmi_maize_maturity_day?.value;
                  return (
                    <div className="note">
                      Seasonality: {cal.harvest_months ? `main harvest in months ${(cal.harvest_months as number[]).join(", ")} (${String(cal.zone)} zone, FEWS NET Mozambique Seasonal Calendar, October 2024); mills run at a lower level outside it, shellers and dryers only in it.` : "no harvest calendar for this place: flat through the year."}{" "}
                      {ggp != null ? `Cross-check, not used: GGCMI Phase 3 rainfed maize plants on day ${String(ggp)} and matures on day ${String(ggm)} (source flag Dimou et al. 2018), about three months after FEWS NET's harvest.` : ""}
                    </div>
                  );
                })()}
                <div className="note">
                  ⚑ outside the Handbook's Table 3.4 range. A documented case: Jumeme's mills in Tanzania pay USD 0.32/kWh (ESMAP 2022, Mini Grids for Half a
                  Billion People, p.124).
                </div>
                <ScrollBox label="Machines and processing">
                  <div className="tw">
                    <table className="t">
                      <thead>
                        <tr>
                          <th>Activity (potential)</th>{stored && <th>In the run</th>}<th>Output</th><th>Bound by</th><th>Local / export</th><th>Revenue</th><th>Margin</th><th>kWh a year</th>
                          <th>Payback</th>{stored && <th>Discounted payback</th>}<th>Table 3.4</th>{Object.keys(lines).map((k) => (<th key={k}>{k}: USD {fmt(lines[k], 3)}</th>))}<th>For 12 months</th><th>Bill a buyer pays</th><th>Payment</th>
                        </tr>
                      </thead>
                      <tbody>
                        {machines.map((c) => {
                          const ref = (c.payback_ref_months as (number | null)[]) ?? [];
                          const at = (c.payback_at_tariffs as Record<string, number | null>) ?? {};
                          return (
                            <tr key={String(c.activity_id)}>
                              <td>{String(c.name)}</td>
                              {stored && <td>{inRunWords(c.in_run)}</td>}
                              <td>{fmt(Number(c.production), 1)} {String(c.unit)}</td>
                              <td>{String(c.binding ?? "")}</td>
                              <td>{n(c.local_share) === null ? "-" : `${fmt(100 * Number(c.local_share), 0)}% / ${fmt(100 * Number(c.export_share), 0)}%`}</td>
                              <td>{usd(n(c.revenue_usd))}</td>
                              <td>{usd(n(c.margin_usd))}</td>
                              <td>{fmt(Number(c.kwh_year), 0)}</td>
                              <td>
                                {paybackWords(c)}
                                {c.outside_ref ? " ⚑" : ""}
                                {c.beyond_life ? ` · longer than its ${fmt(Number(c.lifetime_years), 0)}-year life` : ""}
                                {referenceWords(c.comparability)}
                              </td>
                              {stored && <td>{discountedWords(c.discounted_payback)}</td>}
                              <td>{ref[0] ?? "-"} to {ref[1] ?? "-"}</td>
                              {Object.keys(lines).map((k) => (<td key={k}>{months(at[k])}</td>))}
                              <td className="note">
                                {n(c.for_12_months_per_day) !== null ? `${fmt(Number(c.for_12_months_per_day), 0)} ${String(c.per_day_unit)}` : ""}
                                {n(c.tariff_for_12_months_usd_kwh) !== null ? ` · USD ${fmt(Number(c.tariff_for_12_months_usd_kwh), 3)}/kWh` : ""}
                              </td>
                              <td>{n(c.bill_usd_month) === null ? "-" : `${usd(n(c.bill_usd_month))} a month`}</td>
                              <td>{String(c.payment_models ?? "")}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </ScrollBox>
              </Block>
              </>
            ),
          },
          {
            id: "services",
            title: "Services",
            body: (
              <>
              <Block title="Services" how="Welding, a salon, a bar, a shop: the power they use, the bill and the generator spend it replaces. No profit: PRODUSE found none on average.">
                <ScrollBox label="Services">
                  <div className="tw">
                    <table className="t">
                      <thead><tr><th>Activity (potential)</th>{stored && <th>In the run</th>}<th>kWh a month</th><th>Bill</th><th>Generator spend today</th><th>Switches</th></tr></thead>
                      <tbody>
                        {services.map((c) => {
                          const fs = (c.fuel_spend_usd_month as number[]) ?? [];
                          return (
                            <tr key={String(c.activity_id)}>
                              <td>{String(c.name)}</td>
                              {stored && <td>{inRunWords(c.in_run)}</td>}
                              <td>{fmt(Number(c.production), 1)}</td>
                              <td>{usd(n(c.bill_usd_month))}</td>
                              <td>{fs.length ? `${usd(fs[0])} to ${usd(fs[1])}` : "-"}</td>
                              <td>{c.switches ? "yes" : "no"}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </ScrollBox>
              </Block>
              </>
            ),
          },
          {
            id: "inputs",
            title: "Every input, with its source",
            body: (
              <>
              <Block title="Every input, with its source" how="Each case's inputs: the value, its unit, where it comes from and how good it is.">
                {readsMapspam(cases.flatMap((c) => ((c.inputs as Rec[]) ?? []).map((l) => (l.source as string) ?? ""))) && (
                  <MapspamLicence />
                )}
                <ScrollBox label="Every input, with its source">
                  {cases.map((c) => (
                    <div key={String(c.activity_id)}>
                      <b>{String(c.name)}</b> <span className="note">{String(c.note ?? "")}</span>
                      <div className="tw">
                        <table className="t">
                          <tbody>
                            {((c.inputs as Rec[]) ?? []).map((l, i) => (
                              <tr key={i}>
                                <td>{String(l.name)}</td>
                                <td>{l.value === null ? "unknown" : String(l.value)} {String(l.unit ?? "")}</td>
                                <td className="note">{String(l.source ?? "")}</td>
                                <td>{String(l.quality ?? "")}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  ))}
                </ScrollBox>
              </Block>
              </>
            ),
          },
          ...extra,
        ]}
      />
    </>
  );
}
