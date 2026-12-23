// The 3D model page: the village in 3D on "The model" tab, its own deck.gl canvas over the map
// (model3d/Village3D), buildings white at their measured heights or at the storey convention with a
// pale roof, the ground from block 5's elevation model, colour on the ground and the network draped
// on it in two colours. The heights and the ground come from one read of the stored run (GET
// /api/runs/{run_id}/model3d?lens=), never a block rerun. Stored poles, plant, tags and energy
// complete the design; the Business headline is shared in the browser. Image download follows in
// 10.3.

import { useEffect, useMemo, useRef, useState } from "react";
import type { PageProps } from "../App";
import { DrawnAt, offerDrawn, OFFER } from "../drawnAt";
import { fmt, fmtGrouped } from "../components/Num";
import { Headline, Tile } from "../components/ui";
import type { Tag } from "../types";
import { useBaseTiles } from "../model3d/base";
import { loadModel3d } from "../model3d/load";
import {
  BEARINGS,
  BUILDING,
  FALLBACK_ROOF,
  GROUND,
  GROUND_ORDER,
  LV,
  MV,
  groundOf,
  terrainText,
  turn,
  type Model3D,
} from "../model3d/scene";
import { EnergyDonut, VerdictPanel } from "../model3d/content";
import { verdictPanel } from "./BusinessGrid";
import { ATTRIBUTION, Village3D } from "../model3d/Village3D";
import { EXPORT_H, EXPORT_W, composeExport, groupSlices, exportFileName, exportLegend, sceneCrop, type ExportSpec, type HomeCell } from "../model3d/exportImage";
import { demandCells } from "./demandCells";
import { useDemandDownload } from "./demandHeat";
import { lookup } from "../lexicon";
import { GRANT_LABEL, SHORTFALL_LABEL_CAP } from "../grant";
import { hex } from "./legends";
import { Legend, usePageMap } from "./maps";
import { ResultsMap } from "./resultsMap";
import { feederLines, walks as walkAll, type LonLat } from "../model3d/walkLine";
import { useHeightGrid, WalkPanel } from "./walkTab";
import { useNarrativeExtra } from "../narrativeExtra";

function bboxOf(g: GeoJSON.Geometry | null | undefined): [number, number, number, number] | null {
  if (!g) return null;
  const xs: number[] = [];
  const ys: number[] = [];
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") {
      xs.push(c[0] as number);
      ys.push(c[1] as number);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  walk((g as { coordinates?: unknown }).coordinates);
  return xs.length ? [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)] : null;
}

/** Page 10, the Results map: Map, every layer of the study read-only, is its first
 * sub-page, and the 3D model its other mode. Each draws its own map, so the 3D scene is built only
 * on its sub-page. */
export function Model3DPage(props: PageProps) {
  return props.tab === "map" ? <ResultsMap {...props} /> : <Village3DTab {...props} />;
}

function Village3DTab({ study, config, bundle, setMap, tab }: PageProps) {
  const L = study.layers;
  const runId = study.runId;
  const hasBuildings = Boolean(L["block2/buildings"]);
  const [m3, setM3] = useState<Model3D | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => {
    if (!runId || !hasBuildings) return;
    let live = true;
    setM3(null);
    setFailed(null);
    loadModel3d(runId, study.lens)
      .then((v) => live && setM3(v))
      .catch((e: unknown) => live && setFailed(String(e instanceof Error ? e.message : e)));
    return () => {
      live = false;
    };
  }, [runId, hasBuildings, study.lens]);

  const [bearing, setBearing] = useState<number>(BEARINGS[0]);
  const base = useBaseTiles(config.basemap_style);
  const rows = useMemo(() => {
    const demand = study.blocks.block3;
    const r = demand?.bundles[bundle] ?? Object.values(demand?.bundles ?? {})[0];
    return r?.buildings ?? [];
  }, [study.blocks.block3, bundle]);
  const ground = useMemo(() => groundOf(L, rows, study.blocks.block4), [L, rows, study.blocks.block4]);
  const fit = useMemo(() => bboxOf(study.site?.geometry) ?? bboxOf(L["block2/buildings"]?.features[0]?.geometry), [study.site, L]);

  // Export: the homes as the demand step's 100 m squares, read only on that tab, and only the
  // buildings that are no home; no service drop leads to a home
  const exportTab = tab === "export";
  const homesRead = useDemandDownload(runId, exportTab);
  const homeCells = useMemo<HomeCell[] | null>(() => {
    if (!exportTab || !homesRead) return null;
    if (!("data" in homesRead)) return [];
    const d = demandCells(homesRead.data, bundle);
    return d ? d.cells.map((c) => ({ bounds: c.bounds, households: c.households, few: c.few })) : [];
  }, [exportTab, homesRead, bundle]);
  const keep = useMemo(() => (exportTab ? (p: Record<string, unknown>) => ["public", "productive"].includes(ground(p)) : undefined), [exportTab, ground]);
  const capture = useRef<(() => Promise<HTMLCanvasElement | null>) | null>(null);

  // Walk the line: each feeder's longest branch, its poles in order and the ground under them, read
  // from the stored layers and the terrain image the view draws
  const walkTab = tab === "walk-the-line";
  const heightsRead = useHeightGrid(runId, m3?.terrain ?? null, walkTab);
  const walks = useMemo(() => {
    if (!walkTab || !m3) return [];
    const ph = L["block7/power_house"]?.features[0]?.geometry;
    const source: LonLat | null = ph?.type === "Point" ? [ph.coordinates[0], ph.coordinates[1]] : null;
    const poles = (m3.poles?.points ?? []).map((p) => ({ lon: p[0], lat: p[1], kind: p[2] }));
    return walkAll(feederLines(L["block7/backbone"]), poles, source, heightsRead.grid);
  }, [walkTab, m3, L, heightsRead.grid]);
  const [feeder, setFeeder] = useState<number | null>(null);
  const [pole, setPole] = useState<number | null>(null);
  const walked = walks.find((w) => w.feeder === feeder) ?? walks[0];
  // the finding sentences' figures: the feeders walked, the chosen one's longest branch and the
  // ground under its poles; the homes' 100 m squares
  const groundRange = walked ? walked.poles.map((p) => p.ground_m).filter((z): z is number => z !== null) : [];
  useNarrativeExtra(
    "model3d/walk-the-line",
    walkTab && walked
      ? {
          n_feeders: String(walks.length),
          walk_feeder: String(walked.feeder + 1),
          walk_km: (walked.length_m / 1000).toFixed(walked.length_m < 10000 ? 2 : 1),
          walk_poles: String(walked.poles.length),
          ...(groundRange.length ? { ground_min_m: String(Math.round(Math.min(...groundRange))), ground_max_m: String(Math.round(Math.max(...groundRange))) } : {}),
        }
      : null,
  );
  useNarrativeExtra("model3d/export", exportTab && homeCells && homeCells.length ? { n_home_cells: fmtGrouped(homeCells.length) } : null);
  const poleAt = walked && pole ? walked.poles.find((p) => p.n === pole) : undefined;
  const walkShown = useMemo(
    () => (walkTab && walked ? { path: walked.path, at: poleAt ? ([poleAt.lon, poleAt.lat] as [number, number]) : null } : null),
    [walkTab, walked, poleAt],
  );

  const heights = m3?.heights ?? null;
  const terrain = m3?.terrain ?? null;
  // Keep the canvas stable while the tour overlay or panel changes.
  const verdict = useMemo(() => verdictPanel(study, study.lens), [study.lensView, study.lenses, study.site, study.lens]);
  const emptyLayers = useMemo(() => [], []);
  const scene = useMemo(
    () =>
      hasBuildings ? (
        <>
        <Village3D
          model={m3}
          buildings={L["block2/buildings"]}
          mv={L["block7/mv_line"]}
          feeders={L["block7/backbone"]}
          drops={exportTab ? undefined : L["block7/drops"]}
          powerHouse={L["block7/power_house"]}
          ground={ground}
          heights={heights}
          terrain={terrain}
          bearing={bearing}
          fit={fit}
          baseTiles={base.tiles}
          homes={exportTab ? (homeCells ?? []) : null}
          keep={keep}
          capture={capture}
          walk={walkShown}
        />
        <div className="model-overlays"><EnergyDonut donut={m3?.donut} /><VerdictPanel panel={verdict} /></div>
        </>
      ) : null,
    [hasBuildings, L, ground, heights, terrain, bearing, fit, base.tiles, m3, verdict, exportTab, homeCells, keep, walkShown],
  );
  const sceneBar = useMemo(
    () => (
      <>
        <button title="turn the view a quarter turn to the left" aria-label="turn left 90 degrees" onClick={() => setBearing((b) => turn(b, -1))}>
          ⟲ 90°
        </button>
        <button title="turn the view a quarter turn to the right" aria-label="turn right 90 degrees" onClick={() => setBearing((b) => turn(b, 1))}>
          ⟳ 90°
        </button>
      </>
    ),
    [],
  );

  const counts = heights?.counts;
  const exportRows = useMemo(() => exportLegend(homeCells ?? []), [homeCells]);
  const legend = useMemo(
    () => exportTab ? (
      <Legend title="The image" items={exportRows.map((r): [string, string, "line"?] => (r.kind === "line" ? [r.label, r.colour, "line"] : [r.label, r.colour]))}>
        <div className="note">{terrainText(terrain)}</div>
      </Legend>
    ) : (
      <Legend
        title="The village in 3D"
        items={[
          [
            counts ? `buildings at their measured height (${fmt(counts.measured)} of ${fmt(counts.total)})` : "buildings at their measured height",
            hex(BUILDING),
          ],
          [
            counts
              ? `pale roof: no measured height, drawn at 3 m a storey (${fmt(counts.fallback)} of ${fmt(counts.total)})`
              : "pale roof: no measured height, drawn at 3 m a storey",
            hex(FALLBACK_ROOF),
          ],
          ...GROUND_ORDER.map((g): [string, string] => [`on the ground: ${GROUND[g].label}`, hex(GROUND[g].fill)]),
          ["LV lines: feeders and service drops", hex(LV), "line"],
          ["MV line", hex(MV), "line"],
        ]}
      >
        <div className="note">{terrainText(terrain)}</div>
        <div className="note">
          Heights: Google Open Buildings 2.5D Temporal{heights ? `, ${heights.dataset.epoch.slice(0, 4)}` : ""}, CC BY 4.0
          {heights && !heights.available ? `. ${heights.note}` : ""}
        </div>
        <div className="note">{m3?.poles?.label ?? m3?.poles?.note}</div>
        <div className="note">{m3?.plant?.note}</div>
        {base.note && <div className="note">{base.note}</div>}
      </Legend>
    ),
    [counts, terrain, heights, base.note, m3, exportTab, exportRows],
  );

  const offer = offerDrawn(study);
  const tariff = offer?.tariff;
  const chip = useMemo(
    () =>
      tariff === undefined ? null : (
        <DrawnAt
          drawn={{ kind: "offer", tariff, words: OFFER }}
          lens={study.lens}
          held={["offer"]}
          why={{ verdict: "The model draws the network's design, at the offer tariff" }}
        />
      ),
    [tariff, study.lens],
  );
  const hint = failed
    ? `The heights and the ground did not load (${failed}); the buildings are drawn at 3 m a storey on flat ground.`
    : m3
      ? "Drag to pan and scroll to zoom; the two buttons turn the view a quarter turn. Point at a building for its height and where it comes from."
      : "Reading the heights and the ground for this site.";
  usePageMap(setMap, emptyLayers, hint, legend, { drawnAt: chip, scene, sceneBar });
  if (exportTab) {
    const spec: ExportSpec = {
      site: study.site?.site.name ?? "The site",
      runId: runId ?? "",
      view: `${study.lens === "investor" ? "Investor" : "Planner"}'s view${["low", "central", "high"].includes(bundle) ? `, the ${bundle} case` : ""}`,
      date: new Date().toISOString().slice(0, 10),
      tariff: verdict.tariff,
      grant: verdict.subsidy,
      grantLabel: verdict.beforeGrant ? `${SHORTFALL_LABEL_CAP}, per connection` : GRANT_LABEL,
      sentence: verdict.sentence ?? "",
      donut: m3?.donut?.available
        ? { year: m3.donut.year ?? null, total: m3.donut.load_kwh ?? 0, slices: groupSlices((m3.donut.slices ?? []).map((x) => ({ name: lookup(x.name)?.reader ?? x.name, kwh: x.kwh }))) }
        : null,
      legend: exportRows,
      attribution: ATTRIBUTION,
    };
    return <ExportPanel spec={spec} capture={capture} ready={homeCells !== null && m3 !== null} homes={homeCells} lens={study.lens} />;
  }
  if (walkTab) {
    return (
      <WalkPanel
        walks={walks}
        feeder={walked?.feeder ?? null}
        setFeeder={(f) => {
          setFeeder(f);
          setPole(null);
        }}
        chosen={pole}
        choose={setPole}
        heights={heightsRead}
        polesNote={m3?.poles?.label ?? null}
      />
    );
  }
  if (tab !== "3d-model") return null;
  const share = counts && counts.total ? counts.measured / counts.total : null;
  return (
    <>
    <Headline
      tiles={
        <>
          <Tile
            label="buildings at a measured height"
            value={counts ? counts.measured : null}
            tag={(heights?.tags.measured ?? "proxy") as Tag}
            sub={counts ? `of ${fmt(counts.total)}, ${fmt((share ?? 0) * 100, 0)}%; Open Buildings 2.5D Temporal ${heights?.dataset.epoch.slice(0, 4) ?? ""}` : undefined}
          />
          <Tile
            label="drawn at 3 m a storey"
            value={counts ? counts.fallback : null}
            tag={(heights?.tags.fallback ?? "default") as Tag}
            sub="no measured height; a pale roof on the view"
          />
          <Tile
            label="ground under the view"
            value={terrain?.available && terrain.min_m != null && terrain.max_m != null ? `${fmt(terrain.min_m)} to ${fmt(terrain.max_m)}` : null}
            unit="m"
            tag="proxy"
            empty={terrain && !terrain.available ? "flat" : undefined}
            sub={terrain?.available ? `shown ×${terrain.exaggeration}; the elevation model Site and resource reads` : terrain?.note}
          />
        </>
      }
    >
      {counts
        ? `${fmt(counts.measured)} of the ${fmt(counts.total)} buildings stand at the height Open Buildings 2.5D Temporal measures; the other ${fmt(counts.fallback)}, mostly the smallest, are drawn at 3 m a storey with a pale roof. The ground is block 5's elevation model, and colour sits on it, not on the buildings.`
        : "Reading the heights and the ground for this site."}
    </Headline>
    <div className="model-tag-list" data-testid="model-tag-list">
      {m3?.labels?.items?.map(l => <div key={l.id}><b>{l.number}</b> <img src={new URL(`../model3d/icons/${l.icon}.svg`, import.meta.url).href} alt={l.icon} width="16" height="16" /> <span title={l.name}>{l.name}</span></div>)}
      {m3?.labels && !m3.labels.available && <div>Tags: {m3.labels.note}</div>}
    </div>
    </>
  );
}

/** Export: what the image holds, and the button that makes it from the view on screen, the scene
 * left of the panel fitted whole beside the verdict, the energy, the legend, the run and every
 * source. */
function ExportPanel({ spec, capture, ready, homes, lens }: {
  spec: ExportSpec;
  capture: React.MutableRefObject<(() => Promise<HTMLCanvasElement | null>) | null>;
  ready: boolean;
  homes: HomeCell[] | null;
  lens: string;
}) {
  const [made, setMade] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const shown = homes?.filter((c) => !c.few).length ?? 0;
  const make = async () => {
    setBusy(true);
    try {
      const scene = (await capture.current?.()) ?? null;
      // the floating panel covers the view's right side: keep what is left of it
      const canvas = document.querySelector(".village3d canvas") as HTMLCanvasElement | null;
      const panel = document.querySelector("main .panel") as HTMLElement | null;
      const c = canvas?.getBoundingClientRect();
      const p = panel?.getBoundingClientRect();
      const k = scene && c && c.width > 0 ? scene.width / c.width : 1;
      const covered = c && p && p.left > c.left && p.left < c.right ? (p.left - c.left) * k : null;
      const crop = scene ? sceneCrop(scene.width, scene.height, covered) : ([0, 0, 0, 0] as [number, number, number, number]);
      const image = composeExport(scene, crop, spec);
      const name = exportFileName(spec.site, spec.runId, lens);
      const blob = await new Promise<Blob | null>((resolve) => image.toBlob(resolve, "image/png"));
      if (blob) {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = name;
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000);
      }
      setMade(name);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="block" data-testid="model-export">
      <h2>The view as an image</h2>
      <p>
        The image is the view on screen as you have turned and zoomed it, {fmt(EXPORT_W)} by {fmt(EXPORT_H)} pixels: the village in 3D with
        the homes as 100 m squares{homes ? `, ${fmt(shown)} of them with their count` : ""}, the network and the plant, beside the verdict
        at the affordable tariff, the design year&apos;s energy, the legend, the run, the view, the date and every source.
      </p>
      <p className="note">
        It is a copy to hand out: homes show only as counts in 100 m squares, a square with fewer than 3 shows no count, and no service line
        leads to a home. The buildings that are no home stand at their height. The report keeps its own maps.
      </p>
      <button className="primary" data-testid="export-download" disabled={!ready || busy} onClick={() => void make()}>
        {busy ? "Making the image" : "Download the image (PNG)"}
      </button>
      {!ready && <p className="note">Reading the homes&apos; squares and the heights for this run.</p>}
      {made && <p className="note" data-testid="export-made">Made {made}.</p>}
    </section>
  );
}
