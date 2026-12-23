import { BusinessMethods } from "./pages/businessSections";
import type { TwinFeature } from "./twinEdits";
import { twinLayers, TwinLegend } from "./map/twinLayers";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Layer, PickingInfo } from "@deck.gl/core";
import { GeoJsonLayer } from "@deck.gl/layers";
import { cropLayer, cropTooltip, feedstockTooltip, layersFor, rasterSpec, rgba, type RasterSpec, type RunLayer } from "./runLayers";
import { askLayersAgain, useLayersState, useRunLayers } from "./useRunLayers";
import { mapNotice, type RasterState } from "./mapNotice";
import { readLandChange } from "./pages/landChange";
import { watchPanel } from "./panelWidth";
import { useRanks } from "./useRanks";
import { COUNTRY } from "./countries";
import { placesFigures } from "./ranks";
import { RankBlock } from "./components/RankBlock";
import { RANKS_PLACED_BY_PAGE, RanksContext } from "./ranksContext";
import { RwiLicence } from "./components/RwiLicence";
import { studyPageCredits } from "./rwiCredit";
import { NarrativeExtraContext, nextExtra, withExtra, type ExtraSetter, type NarrativeExtra } from "./narrativeExtra";
import { RunLayersKey } from "./components/RunLayersKey";
import { api } from "./api";
import { KeysPanel } from "./components/Keys";
import { DeskContext, fmt } from "./components/Num";
import { PriceDatesContext } from "./components/PriceDate";
import { AssumptionsDrawer, DataDrawer } from "./components/Drawers";
import { Footer, PageHeader, StepRail, SubpageNav, TopBar, documentTitle } from "./components/Shell";
import { PlannedHere } from "./components/Planned";
import { PLACED_BY_PAGE } from "./content/planned";
import { MapView, type DrawMode, type FlyTo } from "./map/MapView";
import { WIDTH_RANGE, readWidth, storeWidth, useFrame, widthFromPx, type PanelWidth } from "./frame";
import { pageHash, parseHash, PAGE_IDS, target, type MainPage } from "./route";
import { PAGE_DEF, STEPS, defaultTabOf, defaultWidthOf, hasMap, shownTabsOf, tabsOf } from "./pagedefs";
import { useWorkingNotes } from "./workingNotes";
import { blockState, useStudy, type Study } from "./study";
import type { Config } from "./types";
import { SummaryPage } from "./pages/Summary";
import { HomePage } from "./pages/Home";
import { SitePage } from "./pages/Site";
import { ContextPage } from "./pages/Context";
import { CommunityPage } from "./pages/Community";
import { DemandPage } from "./pages/Demand";
import { ProductivePage } from "./pages/ProductiveRedesign";
import { ResourcePage } from "./pages/Resource";
import { SupplyPage } from "./pages/Supply";
import { HistoryPage } from "./pages/History";
import { SeenPage } from "./pages/Seen";
import { loadHistory, useHistoryFor } from "./history";
import { useHouseholdTypes } from "./householdTypes";
import { NetworkPage } from "./pages/Network";
import { Model3DPage } from "./pages/Model3D";
import { loadModel3d } from "./model3d/load";
import { CostTable, CostsPage } from "./pages/Costs";
import { Parts } from "./components/ui";
import { BusinessPage, useAnnual } from "./pages/Business";
import { RunMapPage } from "./pages/RunMap";
import { OptionsPage } from "./pages/Options";
import { PortfolioPage } from "./pages/Portfolio";
import { ReportPage } from "./pages/Report";
import { FieldPlanPage } from "./pages/FieldPlan";
import { RisksPage } from "./pages/Risks";

import type { PageId } from "./route";
import { Narrative, TabWords } from "./components/Narrative";
import { narrativeValues } from "./narrativeValues";
import { TourButton, TourLauncher } from "./tour/launcher";
import { readOnlyStudy, type TourBridge } from "./tour/bridge";
import { REFERENCE_RUN, readProgress, tourIsReadOnly } from "./tour/state";
export type { PageId, MainPage } from "./route";

export interface PageMap {
  layers: Layer[];
  legend?: ReactNode;
  hint?: string | null;
  drawMode?: DrawMode;
  editableFeatures?: TwinFeature[];
  onShape?: (id: string, geometry: GeoJSON.Geometry) => void;
  onDrawn?: (p: GeoJSON.Polygon) => void;
  onPoint?: (p: [number, number]) => void;
  tooltip?: (info: PickingInfo) => string | null;
  showTiles?: boolean;
  // fly the map to a search hit: a new key flies again
  flyTo?: FlyTo | null;
  // the view after each move (the DRE Atlas outlines in view)
  onView?: (bbox: [number, number, number, number], zoom: number) => void;
  // the pointer left the map, for a page's hover (a homestead drawn together)
  onLeave?: () => void;
  // the tariff and lens the map is drawn at, with its switch
  drawnAt?: ReactNode;
  // a page's own canvas over the map, with its own buttons: the map stays mounted under it, so
  // leaving the page loses nothing
  scene?: ReactNode;
  sceneBar?: ReactNode;
  // a page's own card over the map, bottom left, in the map's open part beside the floating page (a
  // study's card from its dot on Home)
  card?: ReactNode;
}

// dark and light mode: the system's by default, a choice kept per browser
const THEMES = ["system", "light", "dark"] as const;
type Theme = (typeof THEMES)[number];
const THEME_LABEL: Record<Theme, string> = { system: "Auto", light: "Light", dark: "Dark" };

function readTheme(): Theme {
  try {
    const t = localStorage.getItem("gisele.theme");
    return t === "light" || t === "dark" ? t : "system";
  } catch {
    return "system";
  }
}

export function applyTheme(t: Theme): void {
  if (t === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = t;
  try {
    if (t === "system") localStorage.removeItem("gisele.theme");
    else localStorage.setItem("gisele.theme", t);
  } catch {
    // private windows: the choice holds for the session only
  }
}

function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>(readTheme);
  useEffect(() => applyTheme(theme), [theme]);
  const next = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];
  return (
    <button
      className="theme"
      data-testid="theme-toggle"
      title={`Colours: ${THEME_LABEL[theme]} (the system's setting when Auto). Click for ${THEME_LABEL[next]}.`}
      onClick={() => setTheme(next)}
    >
      {THEME_LABEL[theme]}
    </button>
  );
}

export interface PageProps {
  study: Study;
  config: Config;
  bundle: string;
  go: (page: PageId, tab?: string | null) => void;
  setMap: (m: PageMap) => void;
  // the page's tab on screen (interface v3): a page draws the sections under it
  tab: string;
}

// a page's own path (/demand, /demand/r_..., what the smoke test fetches) opens the
// same page as its hash route; the server answers every app path with the app
(function pathToHash() {
  const [, page, run] = window.location.pathname.split("/");
  if (!window.location.hash && (PAGE_IDS as string[]).includes(page)) {
    window.history.replaceState(null, "", `/${window.location.search}#/${page}${run && run.startsWith("r_") ? `/${run}` : ""}`);
  }
})();

const WIDTH_LABEL: Record<PanelWidth, string> = { narrow: "Narrow", wide: "Wide", full: "Full" };
const CHOSEN_WIDTH_KEY = "gisele.panelWidth";

/** The floating panel's three widths over the map. */
function WidthSwitch({ width, set, hide }: { width: PanelWidth; set: (w: PanelWidth) => void; hide: () => void }) {
  return (
    <span className="widths" role="group" aria-label="Panel width" data-testid="panel-width">
      {(["narrow", "wide", "full"] as const).map((w) => (
        <button key={w} className={w === width ? "on" : ""} aria-pressed={w === width} onClick={() => set(w)}>
          {WIDTH_LABEL[w]}
        </button>
      ))}
      <button className="hidepanel" title="hide the page and see the whole map; the rail and the top bar stay" onClick={hide} data-testid="hide-panel">
        Hide
      </button>
    </span>
  );
}

/** The panel's left edge, dragged to set the width the panel is in (for Wide and Full too),
 * each width within its own range, or by the arrow keys a step at a time; each width's size is
 * kept in this browser. */
function PanelGrip({ mode, value, set }: { mode: PanelWidth; value: number; set: (v: number) => void }) {
  const r = WIDTH_RANGE[mode];
  const clamp = (v: number) => Math.round(Math.min(r.max, Math.max(r.min, v)));
  return (
    <div
      className="panelgrip"
      role="separator"
      aria-orientation="vertical"
      aria-label="Drag to set the panel's width"
      aria-valuemin={r.min}
      aria-valuemax={r.max}
      aria-valuenow={value}
      aria-valuetext={r.unit === "px" ? `${value} pixels` : `${value}% of the map's width`}
      tabIndex={0}
      data-testid="panel-grip"
      data-mode={mode}
      onPointerDown={(e) => {
        const panel = (e.currentTarget.parentElement as HTMLElement | null)?.getBoundingClientRect();
        const map = (e.currentTarget.parentElement?.parentElement as HTMLElement | null)?.getBoundingClientRect();
        if (!panel || !map) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        const right = panel.right;
        const move = (ev: PointerEvent) => set(widthFromPx(mode, right - ev.clientX, map.width));
        const up = () => {
          window.removeEventListener("pointermove", move);
          window.removeEventListener("pointerup", up);
        };
        window.addEventListener("pointermove", move);
        window.addEventListener("pointerup", up);
      }}
      onKeyDown={(e) => {
        if (e.key === "ArrowLeft") set(clamp(value + r.step));
        else if (e.key === "ArrowRight") set(clamp(value - r.step));
        else return;
        e.preventDefault();
      }}
    />
  );
}

/** The page a tab of a page draws, in the panel: a page draws the sections of its tab. */
function TabBody({ page, props, focus, setFocus, openFocus }: {
  page: MainPage;
  props: PageProps;
  focus: string | null;
  setFocus: (k: string | null) => void;
  openFocus: (key: string) => void;
}) {
  const tab = props.tab;
  switch (page) {
    case "summary":
      return <SummaryPage {...props} />;
    case "home":
      return <HomePage {...props} />;
    case "site":
      return <SitePage {...props} />;
    case "context":
      if (tab === "growth" || tab === "night-lights" || tab === "people" || tab === "age-and-sex") return <HistoryPage {...props} part={tab} />;
      return tab === "seen-and-said" ? <SeenPage {...props} /> : <ContextPage {...props} />;
    case "community":
      return <CommunityPage {...props} />;
    case "demand":
      return <DemandPage {...props} />;
    case "productive":
      return <ProductivePage key={`${props.study.runId}|${props.study.lens}|${tab}`} {...props} />;
    case "resource":
      return <ResourcePage {...props} />;
    case "supply":
      return <SupplyPage {...props} />;
    case "network":
      return <NetworkPage {...props} />;
    case "model3d":
      return <Model3DPage {...props} />;
    case "costs":
      return <CostsPage {...props} />;
    case "business":
      return <BusinessPage {...props} />;
    case "risks":
      return <RisksPage {...props} />;
    case "fieldplan":
      return <FieldPlanPage {...props} />;
    case "report":
      return <ReportPage {...props} />;
    case "runmap":
      return <RunMapPage {...props} focus={focus} setFocus={setFocus} />;
    case "portfolio":
      return <PortfolioPage {...props} />;
    case "options":
      return <OptionsPage {...props} />;
    case "settings":
      // the Assumptions drawer promoted to a page, the Data drawer as its data tab; both drawers
      // stay reachable from the top bar and the footer
      if (tab === "keys-and-sources")
        return <KeysPanel />;
      return tab === "data-and-licences" ? (
        <DataDrawer study={props.study} bundle={props.bundle} onClose={() => undefined} asPage />
      ) : (
        // Costs' Where rates come from is Assumptions' second part, so each part fits
        // one screen; a run with no costs yet has the list alone
        props.study.blocks.block8 ? (
          <Parts
            key="assumptions"
            label="Parts of Assumptions"
            parts={[
              { id: "list", title: "Assumptions", body: <AssumptionsDrawer study={props.study} onClose={() => undefined} onFocus={openFocus} asPage /> },
              { id: "rates", title: "Where the cost rates come from", body: <CostTable study={props.study} go={props.go} /> },
              ...(props.study.blocks.block9 ? [{ id: "business-methods", title: "Business model methods", body: <BusinessMethods study={props.study} /> }] : []),
            ]}
          />
        ) : (
          <AssumptionsDrawer study={props.study} onClose={() => undefined} onFocus={openFocus} asPage />
        )
      );
    default:
      return null;
  }
}

/** What an address that names no page opens: it says so, and goes home. */
function NotFound({ onHome }: { onHome: () => void }) {
  return (
    <div className="notfound" data-testid="not-found">
      <h2>Page not found</h2>
      <p>This address names no page of GISEle-L. The link may be old or mistyped.</p>
      <button className="btn" onClick={onHome}>
        Go to Studies
      </button>
    </div>
  );
}

export function App() {
  const [config, setConfig] = useState<Config | null>(null);
  const [configError, setConfigError] = useState<string | null>(null);
  const [route, setRoute] = useState(() => parseHash());
  const page = route.page;
  const [bundle, setBundle] = useState("central");
  const [drawer, setDrawer] = useState<"data" | "assumptions" | null>(null);
  // the input the run map highlights, set there or from the drawer
  const [focus, setFocus] = useState<string | null>(null);
  const [mapError, setMapError] = useState<string | null>(null);
  const [map, setMap] = useState<PageMap>({ layers: [] });
  const userStudy = useStudy();
  const referenceStudy = useStudy("planner");
  const [tourActive, setTourActive] = useState(false);
  const study = tourActive ? readOnlyStudy(referenceStudy) : userStudy;
  // each step's time when it last finished in this session, by step
  const lastDuration = useRef(new Map<string, number>());
  // frame v4: the floating panel's width on each page, and the rail folded to icons
  const v4 = useFrame() === "v4";
  // the reader's width for a sub-page, while they stay on it, and Narrow's width in px, set by
  // dragging the panel's edge and kept in this browser
  const [widths, setWidths] = useState<Record<string, PanelWidth>>({});
  // the reader's own width, once they pick one: kept on every page for the rest of the session
  // (this tab, a reload included), and gone in a new one, which opens Narrow
  const [chosen, setChosen] = useState<PanelWidth | null>(() => {
    try {
      const v = sessionStorage.getItem(CHOSEN_WIDTH_KEY);
      return v === "narrow" || v === "wide" || v === "full" ? v : null;
    } catch {
      return null;
    }
  });
  // each width's own size, dragged at the panel's edge
  const [sizes, setSizes] = useState<Record<PanelWidth, number>>(() => ({ narrow: readWidth("narrow"), wide: readWidth("wide"), full: readWidth("full") }));
  const [panelHidden, setPanelHidden] = useState(false);
  const [railMini, setRailMini] = useState(false);
  useEffect(() => {
    document.body.classList.toggle("frame-v4", v4);
  }, [v4]);
  // the page's default tab, its first
  const asked = route.tab ?? defaultTabOf(page);
  // a tab off the reader's tabs (a step's output in full, a planned box alone) opens the page's
  // default one while working notes are off
  const notes = useWorkingNotes();
  const tab = shownTabsOf(page, notes).some((t) => t.slug === asked) ? asked : defaultTabOf(page);
  // a page or tab opens at its top, its first line clear of the page's head, never at the scroll
  // the last tab was left at
  useEffect(() => {
    document.getElementById("panel")?.scrollTo({ top: 0 });
  }, [page, tab]);

  useEffect(() => {
    api
      .config()
      .then(setConfig)
      .catch((e: unknown) => setConfigError(e instanceof Error ? e.message : String(e)));
    // Reloading a tour restores the original study separately from the reference.
    const { run } = parseHash(readProgress()?.returnHash ?? window.location.hash);
    if (run) void userStudy.openRun(run);
    const onHash = () => setRoute(parseHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
    // once, on load
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // the browser tab names the study and the page
  const title = documentTitle(study, page, Boolean(route.missing));
  useEffect(() => {
    document.title = title;
  }, [title]);

  // keep the run in the address, so a reload or a shared link reopens it; a numbered
  // sub-page of before v3 (#/context/2) is written back as its tab's address. An address
  // that names no page stays as it is, so the reader sees what they asked for.
  useEffect(() => {
    if (route.missing) return;
    const t = pageHash(page, route.tab, study.runId);
    if (window.location.hash !== t) window.history.replaceState(null, "", t);
  }, [page, route.tab, route.missing, study.runId]);

  // the scenario follows the run's bundles
  const runBundles = study.status?.run.params.bundles;
  useEffect(() => {
    if (runBundles && runBundles.length && !runBundles.includes(bundle)) setBundle(runBundles[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runBundles?.join(",")]);

  // a page, a sub-page of before v3 (`go("mgpy")`) or a tab of the page on screen
  const go = useCallback((p: PageId, t: string | null = null) => {
    setRoute((r) => ({ ...target(p, t), run: r.run, missing: false }));
    window.scrollTo({ top: 0 });
  }, []);
  const setTab = useCallback((t: string) => setRoute((r) => ({ ...r, tab: t })), []);
  const tourSnapshot = useRef<{ widths: typeof widths; panelHidden: boolean; drawer: typeof drawer; bundle: string }>();
  const tourCurrent = useRef({ widths, panelHidden, drawer, bundle, referenceStudy });
  tourCurrent.current = { widths, panelHidden, drawer, bundle, referenceStudy };
  const tourBridge = useMemo<TourBridge>(() => ({
    async begin() {
      const current = tourCurrent.current;
      tourSnapshot.current = { widths: current.widths, panelHidden: current.panelHidden, drawer: current.drawer, bundle: current.bundle };
      setDrawer(null);
      setBundle("central");
      setTourActive(true);
      if (current.referenceStudy.runId !== REFERENCE_RUN || !current.referenceStudy.site) {
        await current.referenceStudy.openRun(REFERENCE_RUN);
      }
      // Opening the frozen study includes its saved outputs. The 3 s target deadline
      // starts after this, so a quick Next never races the initial block loads.
      const deadline = performance.now() + 20_000;
      while (tourIsReadOnly() && performance.now() < deadline) {
        const reference = tourCurrent.current.referenceStudy;
        if (reference.site && STEPS.every((p) => !p.open || !p.block || blockState(reference, p.block) === "ready")) return;
        await new Promise<void>((done) => window.setTimeout(done, 50));
      }
      if (tourIsReadOnly()) throw new Error("Reference study unavailable");
    },
    end(returnHash) {
      setTourActive(false);
      const snapshot = tourSnapshot.current;
      if (snapshot) {
        setWidths(snapshot.widths);
        setPanelHidden(snapshot.panelHidden);
        setDrawer(snapshot.drawer);
        setBundle(snapshot.bundle);
      }
      setRoute(parseHash(returnHash));
    },
    open: () => setPanelHidden(false),
    close: () => setPanelHidden(true),
    setWidth: (p, t, width) => setWidths((all) => ({ ...all, [`${p}/${t}`]: width })),
    goToSubpage: (p, t) => go(p, t),
  }), [go]);
  // row T1: the top bar offers only the cases the run holds, so a pick reads one and never
  // starts a run (a study that wants another case runs it from Study options)
  const pickBundle = (b: string) => {
    if ((runBundles ?? []).includes(b)) setBundle(b);
  };

  // how this place has changed (Context's Growth, Night lights and People) starts once the run's
  // pages have landed, so it never shares the worker with them and is ready when the tab opens
  const pagesDone = Boolean(study.runId) && study.status?.run.status !== "running" && Boolean(study.blocks.block2);
  useEffect(() => {
    if (page !== "summary" && pagesDone && study.runId) void loadHistory(study.runId).catch(() => undefined);
  }, [page, pagesDone, study.runId]);
  // Context's Growth, Night lights and People fill their narrative from it
  const historyTab = page === "context" && (tab === "growth" || tab === "night-lights" || tab === "people" || tab === "age-and-sex");
  const history = useHistoryFor(historyTab && pagesDone ? study.runId : null);
  // block 9's yearly table for Business model's cash, payments and finance sentences (the second
  // sentence pass): the page's own request, read from its cache
  const annual = useAnnual(study, page === "business");
  // Demand's Households by group fills its sentence from the same request as its table
  const typesTab = page === "demand" && tab === "households-by-group";
  const types = useHouseholdTypes(typesTab && pagesDone ? study.runId : null, bundle, 1);
  // the 3D model's heights and ground, the same way, once the network has landed
  const networkDone = page !== "summary" && pagesDone && Boolean(study.blocks.block7);
  useEffect(() => {
    if (networkDone && study.runId) void loadModel3d(study.runId, study.lens).catch(() => undefined);
  }, [networkDone, study.runId, study.lens]);

  // the run state's count: the open steps whose block has landed for this run (a step
  // with no block of its own, as Risks, is ready once the run is)
  const { ready, total } = useMemo(() => {
    // a planned page, open to show what is planned, is not a step of the run
    const open = STEPS.filter((p) => p.open && p.dot !== "planned");
    const done = study.runId && study.status?.run.status !== "running";
    const n = open.filter((p) => (p.block ? blockState(study, p.block) === "ready" : Boolean(done))).length;
    return { ready: n, total: open.length };
  }, [study]);

  const snapshot = study.status?.run.params.features;
  const snapshotDeleted = study.status?.user_layer?.status === "user layer deleted";
  const snapshotLayers = useMemo(() => twinLayers(snapshot ?? []), [snapshot]);
  const mapLayers = useMemo(() => map.editableFeatures || !snapshotLayers.length ? map.layers : [...map.layers, ...snapshotLayers], [map.layers, map.editableFeatures, snapshotLayers]);
  const pageLegend = map.editableFeatures || (!snapshot?.length && !snapshotDeleted)
    ? map.legend
    : <>{map.legend}<TwinLegend features={snapshot ?? []} deleted={snapshotDeleted} /></>;
  // the run's own layers the open sub-page talks about: its rasters under the national lines,
  // Wealth's cells under the page's own layers, each toggled in the map key, the reader's choice
  // kept until the sub-page changes
  const runLayers = useRunLayers(study.runId, study.status);
  // the ranks: read once a sub-page that places a figure is open
  const ranks = useRanks(study.runId, placesFigures(`${page}/${tab}`));
  // the country by its name for the country row's sentence ("in Mozambique"); a code with no name
  // in the list reads "the country"
  const ranksCountry = COUNTRY[study.site?.site.country.value ?? ""] ?? null;
  const ranksHere = useMemo(() => ({ ranks, scope: `${page}/${tab}`, country: ranksCountry }), [ranks, page, tab, ranksCountry]);
  // the figures a tab reads for itself, handed to its finding sentence (narrativeExtra.tsx)
  const [narrativeExtra, setNarrativeExtraState] = useState<NarrativeExtra | null>(null);
  const setNarrativeExtra = useCallback<ExtraSetter>((scope, values) => setNarrativeExtraState((cur) => nextExtra(cur, scope, values)), []);
  const layerScope = `${page}/${tab}`;
  // Trees and crops offers the crops recorded around the site, which come with its figures
  const [crops, setCrops] = useState<{ runId: string; layer: RunLayer | null } | null>(null);
  const wantsCrops = layerScope === "context/trees-and-crops" ? study.runId : null;
  useEffect(() => {
    if (!wantsCrops) return;
    let live = true;
    readLandChange(wantsCrops)
      .then((b) => live && setCrops({ runId: wantsCrops, layer: cropLayer(b.crops) }))
      .catch(() => {}); // the page says its figures did not load
    return () => {
      live = false;
    };
  }, [wantsCrops]);
  const offered = useMemo(() => {
    const own = layersFor(runLayers, layerScope);
    return wantsCrops && crops?.runId === wantsCrops && crops.layer ? [...own, { layer: crops.layer, on: false }] : own;
  }, [runLayers, layerScope, wantsCrops, crops]);
  const [layerChoice, setLayerChoice] = useState<Record<string, boolean>>({});
  useEffect(() => setLayerChoice({}), [layerScope, study.runId]);
  const shownLayers = useMemo(() => offered.filter((o) => layerChoice[o.layer.id] ?? o.on).map((o) => o.layer), [offered, layerChoice]);
  // what the map says where the sub-page's own layer is not on it
  const layersState = useLayersState(study.runId);
  const [rasterStates, setRasterStates] = useState<Record<string, RasterState>>({});
  const [mapZoom, setMapZoom] = useState<number | null>(null);
  const [again, setAgain] = useState(0);
  const notice = mapNotice({
    scope: layerScope,
    run: Boolean(study.runId),
    state: layersState,
    shown: shownLayers,
    opens: offered.filter((o) => o.on).map((o) => o.layer),
    rasters: rasterStates,
    zoom: mapZoom,
  });
  const rasters = useMemo(() => shownLayers.map(rasterSpec).filter((r): r is RasterSpec => r !== null), [shownLayers]);
  const runVectors = useMemo(
    () =>
      shownLayers
        .filter((l) => l.kind === "vector" && l.data)
        .map(
          (l) =>
            new GeoJsonLayer({
              id: `run-${l.id}`,
              data: l.data as GeoJSON.FeatureCollection,
              filled: true,
              stroked: true,
              // Wealth's cells near opaque, each with a dark edge: they fill the map, and the
              // index varies little between neighbours
              getFillColor: (f: GeoJSON.Feature) => rgba(String((f.properties as Record<string, unknown>)?.colour ?? ""), l.layer === "wealth" ? 200 : 140),
              getLineColor: l.layer === "wealth" ? [43, 36, 32, 170] : [255, 255, 255, 90],
              lineWidthUnits: "pixels",
              getLineWidth: 0.5,
              pickable: true,
            }),
        ),
    [shownLayers],
  );
  const mapLegend = offered.length ? (
    <>
      {pageLegend}
      <RunLayersKey offered={offered} shown={(id) => shownLayers.some((l) => l.id === id)} toggle={(id, on) => setLayerChoice((c) => ({ ...c, [id]: on }))} />
    </>
  ) : pageLegend;
  const allLayers = useMemo(() => (runVectors.length ? [...runVectors, ...mapLayers] : mapLayers), [runVectors, mapLayers]);
  const pageTooltip = map.tooltip;
  const mapTooltip = useMemo(
    () =>
      runVectors.length
        ? (info: PickingInfo) => {
            const cell = info.object as GeoJSON.Feature | undefined;
            const layer = shownLayers.find((l) => info.layer?.id === `run-${l.id}`);
            const feedstock = feedstockTooltip(layer, cell);
            if (feedstock !== undefined) return feedstock;
            const crop = cropTooltip(layer, cell);
            if (crop !== undefined) return crop;
            const p = cell?.properties as Record<string, unknown> | undefined;
            if (info.layer?.id?.startsWith("run-wealth") && p && typeof p.rwi === "number")
              return `Relative wealth index ${fmt(p.rwi, 2)}, error ${fmt(Number(p.error), 2)}`;
            return pageTooltip?.(info) ?? null;
          }
        : pageTooltip,
    [runVectors, pageTooltip, shownLayers],
  );

  if (configError)
    return (
      <div className="error" style={{ margin: 20 }}>
        {`The API did not answer: ${configError}`}
      </div>
    );
  if (!config) return <div className="note" style={{ padding: 20 }}>Loading…</div>;

  const props: PageProps = { study, config, bundle, go, setMap, tab };
  const openFocus = (key: string) => {
    setFocus(key);
    setDrawer(null);
    go("runmap", "what-a-change-re-runs");
  };
  const country = study.site?.site.country.value ?? config.countries_with_data[0] ?? null;
  // the tab on screen as the page header lists it: with nothing live under it
  const tabDef = tabsOf(page).find((t) => t.slug === tab);
  const boxOnly = Boolean(tabDef?.boxOnly);
  const running = study.status && study.status.run.status === "running";
  // the sub-page's own default until the reader picks a width for it
  const widthKey = `${page}/${tab}`;
  // the tour's width for a sub-page first, then the reader's own, then the sub-page's default
  const width = widths[widthKey] ?? chosen ?? defaultWidthOf(page, tab);
  const setWidth = (w: PanelWidth) => {
    setChosen(w);
    setWidths((m) => {
      const { [widthKey]: _gone, ...rest } = m;
      return rest;
    });
    try {
      sessionStorage.setItem(CHOSEN_WIDTH_KEY, w);
    } catch {
      // a browser that keeps nothing: the choice lasts while the page is open
    }
  };
  // the edge sets the size of the width the panel is in, which it keeps
  const setSize = (v: number) => {
    setSizes((all) => ({ ...all, [width]: v }));
    storeWidth(width, v);
  };
  const mapView = (
    <MapView
      styleUrl={config.basemap_style}
      country={country}
      layers={allLayers}
      editableFeatures={map.editableFeatures}
      onShape={map.onShape}
      tiles={config.tiles ?? []}
      rasters={rasters}
      notice={notice}
      again={again}
      onAgain={() => {
        askLayersAgain(study.runId);
        setAgain((n) => n + 1);
      }}
      onRasters={setRasterStates}
      onZoom={setMapZoom}
      showTiles={map.showTiles ?? true}
      fitTo={study.site?.geometry ?? null}
      flyTo={map.flyTo ?? null}
      drawMode={map.drawMode ?? "none"}
      onDrawn={map.onDrawn}
      onPoint={map.onPoint}
      onView={map.onView}
      onLeave={map.onLeave}
      tooltip={mapTooltip}
      legend={mapLegend}
      scope={`${page}/${tab}`}
      hint={map.hint}
      drawnAt={map.drawnAt}
      scene={map.scene}
      sceneBar={map.sceneBar}
      card={map.card}
      busy={study.busy ?? (study.connection ? null : running ? "computing" : null)}
      satellite={config.satellite}
      onError={setMapError}
    />
  );
  // the step that fills the page still computing: its time on this session's last run of it,
  // when one finished here, for the narrative block's "Still computing: about N seconds"
  const pageBlock = PAGE_DEF[page]?.block ?? null;
  const pageState = pageBlock ? blockState(study, pageBlock) : null;
  for (const b of study.statusAll?.blocks ?? []) {
    if (typeof b.duration_ms === "number") lastDuration.current.set(b.block.split("@")[0], b.duration_ms);
  }
  const lastMs = pageBlock ? lastDuration.current.get(pageBlock) : undefined;
  const computing = pageState === "running" || pageState === "stale" ? { seconds: lastMs !== undefined ? lastMs / 1000 : null } : null;
  const panelSection = (
    <section ref={watchPanel} className="panel" id="panel" tabIndex={-1} data-tour="page-panel" data-tour-ready={!pageBlock || pageState === "ready"} data-page={page} data-tab={tab}>
      {page === "settings" && <TourButton replay />}
      {study.connection && <div className="error">{study.connection}</div>}
      {mapError && (
        <div className="note">
          {mapError}{" "}
          <button className="link" onClick={() => setMapError(null)}>
            dismiss
          </button>
        </div>
      )}
      {study.error && (
        <div className="error">
          {study.error}{" "}
          <button className="link" onClick={() => study.setError(null)}>
            dismiss
          </button>
        </div>
      )}
      {route.missing ? (
        <NotFound onHome={() => go("home")} />
      ) : (
        <>
          {boxOnly ? (
            // a tab that is only planned shows its box and nothing invented; the page
            // is still drawn, hidden, so its map stays the page's own
            <div hidden>
              <TabBody key={tourActive ? "reference" : "study"} page={page} props={props} focus={focus} setFocus={setFocus} openFocus={openFocus} />
            </div>
          ) : (
            <>
              {/* what the tab shows, why it matters and what can be changed */}
              {/* Risks, Field plan and Productive use fill their openings inside the page. */}
              {page !== "risks" && page !== "fieldplan" && page !== "productive" && <Narrative page={page} tab={tab} values={withExtra(narrativeValues(study, page, tab, bundle, history, annual, types && "data" in types ? types.data : null), narrativeExtra, `${page}/${tab}`)} computing={computing} />}
              {/* F6: the line that tells uptake from who connects, under the opening of each tab that uses the words */}
              {page !== "risks" && page !== "fieldplan" && page !== "productive" && <TabWords page={page} tab={tab} />}
              <RanksContext.Provider value={ranksHere}>
                <NarrativeExtraContext.Provider value={setNarrativeExtra}>
                  <TabBody key={tourActive ? "reference" : "study"} page={page} props={props} focus={focus} setFocus={setFocus} openFocus={openFocus} />
                </NarrativeExtraContext.Provider>
              </RanksContext.Provider>
              {/* the ranks: this place among its district's, province's and country's settlements,
                  after the content, unless the sub-page places it (ranksContext.tsx) */}
              {!RANKS_PLACED_BY_PAGE.has(`${page}/${tab}`) && <RankBlock ranks={ranks} scope={`${page}/${tab}`} country={ranksCountry} />}
              {/* The Relative Wealth Index's credit, once on each page from Demand onward that
                 reads it (rwiCredit.ts) */}
              {studyPageCredits(page, tab, study.blocks) && <RwiLicence />}
            </>
          )}
          {/* what is planned here, one "Coming later" line at the bottom */}
          {!PLACED_BY_PAGE.has(`${page}/${tab}`) && <PlannedHere page={page} tab={tab} />}
        </>
      )}
    </section>
  );

  return (
    <DeskContext.Provider value={false}>
      <PriceDatesContext.Provider value={{ runDate: study.status?.run.created_at, sources: study.status?.price_sources }}>
      <div className="app">
        {/* the first stop for a keyboard: straight to the page */}
        <a
          className="skip"
          href="#panel"
          onClick={(e) => {
            e.preventDefault();
            document.getElementById("panel")?.focus();
          }}
        >
          Skip to the page
        </a>
        {/* in full-screen map mode the top bar hides until the pointer reaches this edge */}
        <div className="topedge" aria-hidden="true" />
        <TopBar
          study={study}
          page={page}
          tab={tab}
          bundle={bundle}
          pickBundle={pickBundle}
          ready={ready}
          total={total}
          onAssumptions={() => setDrawer("assumptions")}
          onReport={() => go("report")}
        />
        {v4 ? (
          <div className={`body v4${railMini ? " rail-mini" : ""}`}>
            <StepRail page={page} study={study} go={(p) => go(p)} />
            <button
              className="railtoggle"
              aria-pressed={railMini}
              title={railMini ? "show the steps' names" : "fold the steps to their numbers"}
              onClick={() => setRailMini((m) => !m)}
            >
              {railMini ? "»" : "«"}
            </button>
            <main
              className={`canvas w-${width}${panelHidden ? " panel-hidden" : ""}`}
              data-width={width}
              style={{ "--narrow": `${sizes.narrow}px`, "--wide": `${sizes.wide}%`, "--full": `${sizes.full}%` } as React.CSSProperties}
            >
              {mapView}
              <div className="floatpanel" data-testid="floatpanel" hidden={panelHidden}>
                <PanelGrip mode={width} value={sizes[width]} set={setSize} />
                <PageHeader
                  page={page}
                  tab={tab}
                  setTab={setTab}
                  aside={<WidthSwitch width={width} set={setWidth} hide={() => setPanelHidden(true)} />}
                />
                {panelSection}
                <SubpageNav page={page} tab={tab} go={(p, t) => go(p, t)} />
              </div>
              {panelHidden && (
                // the hidden card stays findable where it was: the page and sub-page it holds, and
                // the button that brings it back, clear of the map's controls
                <div className="showpanel" data-testid="hidden-card">
                  <span className="sp-where">
                    {PAGE_DEF[page].n !== null && <span className="n">{PAGE_DEF[page].n}</span>}
                    <b>{PAGE_DEF[page].title}</b>
                    {tabsOf(page).find((t) => t.slug === tab)?.title && <> · {tabsOf(page).find((t) => t.slug === tab)?.title}</>}
                  </span>
                  <button className="btn dark" onClick={() => setPanelHidden(false)} data-testid="show-panel">
                    <span aria-hidden="true">‹ </span>Show the page
                  </button>
                </div>
              )}
            </main>
          </div>
        ) : (
          <div className="body">
            <StepRail page={page} study={study} go={(p) => go(p)} />
            <main className="pagemain">
              <PageHeader page={page} tab={tab} setTab={setTab} />
              <div className={`work${hasMap(page, tab) ? "" : " wide"}`}>
                {mapView}
                {panelSection}
              </div>
            </main>
          </div>
        )}
        <Footer study={study} config={config} onData={() => go("settings", "data-and-licences")} theme={<ThemeToggle />} />
      </div>
      <TourLauncher bridge={tourBridge} ready={Boolean(config)} />
      {drawer === "data" && <DataDrawer study={study} bundle={bundle} onClose={() => setDrawer(null)} />}
      {drawer === "assumptions" && (
        <AssumptionsDrawer study={study} onClose={() => setDrawer(null)} onFocus={openFocus} />
      )}
      </PriceDatesContext.Provider>
    </DeskContext.Provider>
  );
}
