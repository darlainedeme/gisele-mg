// Home: the saved studies as cards, each with its last run's state and its headline number, and the
// studies on the map at their sites' centres. No verdict colour: no rule today sorts a study into
// the board's three, so the colour rule is a planned box (content/planned.ts, Home.colours) and the
// map's points are all one colour.
//
// Home lists studies: the tool's own smoke, probe and test runs (a site's kind) are off the cards,
// the map and the saved runs until one switch shows them.

import { DotCard, useNarrow } from "./homeDotCard";
import { useEffect, useMemo, useRef, useState } from "react";
import { ScatterplotLayer } from "@deck.gl/layers";
import type { PickingInfo } from "@deck.gl/core";
import { api } from "../api";
import type { RunSummary, Study } from "../types";
import { CARDS_PER_PAGE, NO_FILTER, cardPage, filterChoices, filterStudies, recentStudies, type StudyFilter } from "./studies";
import { suggestedName } from "../newStudy";
import type { PageProps } from "../App";
import { ScrollBox } from "../components/ui";
import { PlannedHere } from "../components/Planned";
import { TagChip, fmt } from "../components/Num";
import { CORRECTIONS, beforeCorrections, cardHead, headline, runInfo, stateText, type CardHead, type RunInfo } from "../studyCard";
import { Legend, usePageMap } from "./maps";
import { FindSitesSection } from "./PortfolioFindSites";
import { ENTRY_MODE } from "./siteCard";
import { InternalSwitch, KindTag } from "../components/InternalSwitch";
import type { FlyTo } from "../map/MapView";
import { TourButton } from "../tour/launcher";
import { useNarrativeExtra } from "../narrativeExtra";
import { fmtGrouped } from "../components/Num";

const DOT: [number, number, number, number] = [60, 60, 60, 220];
// the ring round the dot whose card is open
const PICKED: [number, number, number, number] = [37, 99, 235, 255];

/** The map's view of every placed study: their bounds, with one key per set. */
export function studiesView(placed: Study[]): FlyTo | null {
  if (!placed.length) return null;
  const xs = placed.map((r) => r.centroid_lon as number);
  const ys = placed.map((r) => r.centroid_lat as number);
  const b: [number, number, number, number] = [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
  return { lon: (b[0] + b[2]) / 2, lat: (b[1] + b[3]) / 2, zoom: 6, bounds: b, key: `studies:${placed.length}:${b.join(",")}` };
}

// a map setter that sets nothing, for a tab whose section owns the map
const NO_MAP: PageProps["setMap"] = () => undefined;

export function HomePage({ study, go, setMap, tab }: PageProps) {
  // the sections of the tab on screen
  const on = (t: string) => tab === t;
  // studies only, until the switch adds the internal runs
  const [internal, setInternal] = useState(false);
  const [runs, setRuns] = useState<RunSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  // Open a study's two lists: the saved studies, or the recent runs
  const [view, setView] = useState<"saved" | "recent">("saved");
  const SHOWN = 12;
  const [studies, setStudies] = useState<Study[] | null>(null);
  // the study whose dot was selected, by a click or from the map key's picker, and so whose card is
  // open; where the focus was, to give it back as the card closes
  const [picked, setPicked] = useState<string | null>(null);
  const [pickFly, setPickFly] = useState<FlyTo | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const narrow = useNarrow();
  // the study cards: the six most recent a search finds, and a pager
  const [q, setQ] = useState("");
  const [pageN, setPageN] = useState(0);
  // filters by country, province and district, the search within them
  const [filter, setFilter] = useState<StudyFilter>(NO_FILTER);
  const choices = useMemo(() => filterChoices(studies ?? [], filter), [studies, filter]);
  const found = useMemo(() => recentStudies(filterStudies(studies ?? [], filter), q), [studies, filter, q]);
  // the finding sentence's figures: how many studies, and the one run last
  useNarrativeExtra("home/studies", on("studies") ? studiesFigures(studies) : null);
  // the first visit's four steps, until dismissed in this browser (draw or pick, check, run)
  const [welcomed, setWelcomed] = useState(() => {
    try {
      return localStorage.getItem("gisele.welcomed") === "1";
    } catch {
      return false;
    }
  });
  const firstVisit = !welcomed || (studies !== null && studies.length === 0);
  const dismissWelcome = () => {
    setWelcomed(true);
    try {
      localStorage.setItem("gisele.welcomed", "1");
    } catch {
      // the panel stays dismissed for this visit
    }
  };
  // while the first visit's panel shows, a page holds four cards, so Home stays one screen
  const cards = cardPage(found, pageN, firstVisit ? 4 : CARDS_PER_PAGE);

  // each card's figures, read once per finished run, and every card's run date and engine
  const [heads, setHeads] = useState<Record<string, CardHead>>({});
  const [infos, setInfos] = useState<Record<string, RunInfo>>({});
  useEffect(() => {
    let live = true;
    for (const r of cards.rows) {
      if (!r.last_run) continue;
      const id = r.last_run;
      if (!infos[id]) void runInfo(id).then((i) => live && setInfos((x) => ({ ...x, [id]: i })));
      if (r.last_status !== "done" || heads[id]) continue;
      void cardHead(id).then((h) => live && setHeads((x) => ({ ...x, [id]: h })));
    }
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cards.rows]);

  // the studies at their sites' centres, all one colour: no colour rule yet
  const placed = useMemo(() => (studies ?? []).filter((r) => typeof r.centroid_lon === "number" && typeof r.centroid_lat === "number"), [studies]);
  // the selected dot's study, while it is still on the map (a switch or a reload can take it off)
  const pickedStudy = useMemo(() => (picked ? placed.find((r) => r.site_id === picked) ?? null : null), [picked, placed]);
  // its card's figures, read once per run as the list's cards read theirs
  useEffect(() => {
    let live = true;
    const id = pickedStudy?.last_run;
    if (!id) return;
    if (!infos[id]) void runInfo(id).then((i) => live && setInfos((x) => ({ ...x, [id]: i })));
    if (pickedStudy.last_status === "done" && !heads[id]) void cardHead(id).then((h) => live && setHeads((x) => ({ ...x, [id]: h })));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pickedStudy]);
  const pick = (siteId: string | null, from: Element | null) => {
    if (siteId) opener.current = from instanceof HTMLElement ? from : null;
    setPicked(siteId);
  };
  const closeCard = () => {
    setPicked(null);
    const back = opener.current;
    opener.current = null;
    // the focus goes back where the card was opened from: the key's picker, or the map
    const target = back?.isConnected ? back : (document.querySelector(".mapwrap .maplibregl-canvas") as HTMLElement | null);
    target?.focus();
  };
  const layers = useMemo(
    () =>
      on("studies") && placed.length
        ? [
            new ScatterplotLayer<Study>({
              id: "home-studies",
              data: placed,
              getPosition: (r) => [r.centroid_lon as number, r.centroid_lat as number],
              getFillColor: DOT,
              getRadius: 6,
              radiusUnits: "pixels",
              stroked: true,
              getLineColor: [255, 255, 255, 230],
              lineWidthMinPixels: 1,
              pickable: true,
              // a dot opens its study's card
              onClick: (info: PickingInfo) => {
                const r = info.object as Study | undefined;
                if (!r) return false;
                pick(r.site_id, document.activeElement);
                return true;
              },
            }),
            ...(pickedStudy
              ? [
                  new ScatterplotLayer<Study>({
                    id: "home-studies-picked",
                    data: [pickedStudy],
                    getPosition: (r) => [r.centroid_lon as number, r.centroid_lat as number],
                    getRadius: 11,
                    radiusUnits: "pixels",
                    filled: false,
                    stroked: true,
                    getLineColor: PICKED,
                    lineWidthMinPixels: 3,
                  }),
                ]
              : []),
          ]
        : [],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [placed, tab, pickedStudy],
  );
  const legend = useMemo(
    () => (layers.length ? <Legend title={`${placed.length} of ${(studies ?? []).length} ${internal ? "studies and internal runs" : "studies"}`} items={[["a study, at its site's centre: select it for its card", "rgb(60,60,60)", "dot"]]}>
            {placed.length < (studies ?? []).length && <div className="note">studies saved without a site centre are not drawn</div>}
            {/* the dots from the keyboard: one study's card, the map moved to its dot */}
            <select
              className="dot-picker"
              aria-label="Open a study's card on the map"
              data-testid="dot-picker"
              value={picked ?? ""}
              onChange={(e) => {
                const r = placed.find((x) => x.site_id === e.target.value);
                if (!r) return pick(null, null);
                pick(r.site_id, e.target);
                setPickFly({ lon: r.centroid_lon as number, lat: r.centroid_lat as number, zoom: 9, key: `dot:${r.site_id}` });
              }}
            >
              <option value="">Open a study's card…</option>
              {placed.map((r) => (
                <option key={r.site_id} value={r.site_id}>
                  {studyTitle(r)}
                </option>
              ))}
            </select>
          </Legend> : undefined),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [layers.length, placed, studies, internal, picked],
  );
  // the selected study's card, built once per change of what it shows: the map takes it as a
  // node, so a new one each render would set the map again without end
  const card = useMemo(
    () =>
      pickedStudy && on("studies") ? (
        <DotCard
          study={pickedStudy}
          title={studyTitle(pickedStudy)}
          info={pickedStudy.last_run ? infos[pickedStudy.last_run] : undefined}
          head={pickedStudy.last_run ? heads[pickedStudy.last_run] : undefined}
          open={(runId) => void study.openRun(runId).then(() => go("summary"))}
          close={closeCard}
        />
      ) : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [pickedStudy, tab, pickedStudy?.last_run ? infos[pickedStudy.last_run] : undefined, pickedStudy?.last_run ? heads[pickedStudy.last_run] : undefined],
  );
  // with no study open, the map shows every saved study; opening one flies to its site, and the map
  // keeps its place from there
  const fit = useMemo(() => (!study.runId && layers.length ? studiesView(placed) : null), [study.runId, layers.length, placed]);
  // a study chosen from the key's picker: the map moves to its dot
  // on Find sites the section draws the map itself; Home's studies stay off it
  usePageMap(on("find-sites") ? NO_MAP : setMap, layers, null, legend, {
    showTiles: true,
    flyTo: pickFly ?? fit,
    // on a wide screen the card sits over the map; on a phone, at the top of the page below it
    card: narrow ? undefined : card ?? undefined,
    tooltip: (info: PickingInfo) => {
      const r = info.object as Study | undefined;
      if (!r || info.layer?.id !== "home-studies") return null;
      return [studyTitle(r), stateText(r, r.last_run ? infos[r.last_run] : undefined), headline(r.last_run ? heads[r.last_run] : undefined) ?? ""]
        .filter(Boolean)
        .join("\n");
    },
  });
  useEffect(() => {
    api
      .runs(internal)
      .then((r) => setRuns(r.runs))
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)));
    api
      .studies(internal)
      .then((r) => {
        setStudies(r.studies);
        setPageN(0);
      })
      .catch(() => setStudies([]));
  }, [study.runId, internal]);

  const open = async (r: RunSummary) => {
    await study.openRun(r.run_id);
    go("context");
  };

  const newStudy = () => {
    if (firstVisit) dismissWelcome();
    study.reset();
    go("site");
  };

  // the runs, newest first: Open a study's second list
  const recentList = (
    <>
      {error && <div className="error">{error}</div>}
      {!runs && !error && <p className="note">Loading…</p>}
      {runs && runs.length === 0 && <p className="note">No runs yet.</p>}
      <div className="home-runs" data-testid="recent-runs">
        {runs?.slice(0, all ? undefined : SHOWN).map((r) => (
          <button key={r.run_id} className={`runcard ${r.status}`} onClick={() => void open(r)}>
            <div className="name" data-user-text>
              {r.name || "Unnamed study"}
              <KindTag kind={r.kind} />
            </div>
            <div className="note">
              {r.iso3 ?? "?"} · {r.area_km2 ? `${r.area_km2.toFixed(2)} km²` : "–"} · {ENTRY_MODE[r.entry_mode] ?? r.entry_mode}
            </div>
            <div className="note">
              {new Date(r.created_at).toLocaleString("en-GB", {
                dateStyle: "medium",
                timeStyle: "short",
              })}{" "}
              · {r.status}
            </div>
          </button>
        ))}
      </div>
      {runs && runs.length > SHOWN && (
        <div className="row">
          <button className="link" onClick={() => setAll((a) => !a)}>
            {all ? `the latest ${SHOWN} only` : `show all ${runs.length} runs`}
          </button>
        </div>
      )}
    </>
  );

  return (
    <>
      {/* the title, the question and What's next are the shell's page header since v3 */}
      {on("studies") && (
        <>
      {narrow && card}
      <div className="row"><TourButton /></div>
      {/* the tab's Coming later line above the two paths, so they sit together and the cards' box
         ends the tab (the fit rule; Home opens Narrow) */}
      <PlannedHere page="home" tab="studies" />
      {/* Home's two paths, a new study or one already made. The first visit's four steps sit in the
         first, with its one New study button */}
      <section className="home-path" data-testid="path-new" aria-labelledby="path-new-title">
        <h3 id="path-new-title">New study</h3>
        <div className={firstVisit ? "welcome" : undefined} data-testid={firstVisit ? "first-visit" : undefined}>
          {firstVisit ? (
            <ol aria-label="A pre-feasibility study in four steps">
              <li>find the place, by its name, an address or its coordinates;</li>
              <li>draw or pick the area;</li>
              <li>check the outline;</li>
              <li>run the study, then read it page by page.</li>
            </ol>
          ) : (
            <p className="note">Find any place, draw or pick its area, check the outline and run the study.</p>
          )}
          <div className="row">
            <button className="primary" onClick={newStudy}>
              New study
            </button>
            {firstVisit && studies !== null && studies.length > 0 && (
              <button className="link" onClick={dismissWelcome}>
                got it
              </button>
            )}
          </div>
        </div>
        {/* both live on Portfolio, where these open */}
        <div className="row home-more">
          <span className="note">Or, on Portfolio:</span>
          <button className="link" onClick={() => go("portfolio", "compare-two-runs")}>Compare two runs</button>
          <button className="link" onClick={() => go("portfolio")}>Portfolio or batch run</button>
        </div>
      </section>

      <section className="home-path" data-testid="path-open" aria-labelledby="path-open-title">
        <h3 id="path-open-title">Open a study</h3>
        <div className="row">
          <div className="seg" role="group" aria-label="Open a study from">
            <button aria-pressed={view === "saved"} className={view === "saved" ? "on" : undefined} onClick={() => setView("saved")}>
              Saved studies
            </button>
            <button aria-pressed={view === "recent"} className={view === "recent" ? "on" : undefined} onClick={() => setView("recent")}>
              Recent runs
            </button>
          </div>
          <InternalSwitch on={internal} set={setInternal} />
        </div>
        {view === "recent" ? recentList : (
          <>
        <div className="row">
          <input
            type="search"
            className="grow"
            placeholder="Search the studies (name, country, province, district)"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setPageN(0);
            }}
            aria-label="search the studies"
          />
        </div>
        <div className="row filters" data-testid="study-filters">
          <select
            aria-label="Country"
            value={filter.country}
            onChange={(e) => {
              setFilter({ country: e.target.value, province: "", district: "" });
              setPageN(0);
            }}
          >
            <option value="">Country</option>
            {choices.countries.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <select
            aria-label="Province"
            value={filter.province}
            onChange={(e) => {
              setFilter({ ...filter, province: e.target.value, district: "" });
              setPageN(0);
            }}
          >
            <option value="">Province</option>
            {choices.provinces.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
          <select
            aria-label="District"
            value={filter.district}
            onChange={(e) => {
              setFilter({ ...filter, district: e.target.value });
              setPageN(0);
            }}
          >
            <option value="">District</option>
            {choices.districts.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>
        {studies && studies.length === 0 && <p className="note">No studies yet.</p>}
        {studies && studies.length > 0 && found.length === 0 && <p className="note">No study matches the search and the filters.</p>}
        {/* the pager above the cards, so the cards end the block in their own box
            (Home opens Narrow, and its list scrolls in its box) */}
        {cards.pages > 1 && (
          <div className="row pager" data-testid="study-pager">
            <button disabled={cards.page === 0} onClick={() => setPageN(cards.page - 1)}>
              ‹ newer
            </button>
            <span className="note">
              {cards.from} to {cards.to} of {found.length}
            </span>
            <button disabled={cards.page >= cards.pages - 1} onClick={() => setPageN(cards.page + 1)}>
              older ›
            </button>
          </div>
        )}
        {cards.rows.length > 0 && (
          <ScrollBox label="Saved studies">
          <div className="home-runs" data-testid="study-cards">
            {cards.rows.map((r) => (
              <button
                key={r.site_id}
                className={`runcard ${r.last_status ?? ""}`}
                data-run={r.last_run ?? undefined}
                disabled={!r.last_run}
                title={r.last_run ? "open its last run" : "no run yet"}
                onClick={() => {
                  if (!r.last_run) return;
                  void study.openRun(r.last_run).then(() => go("context"));
                }}
              >
                {/* the study's name is its author's own words: the acronym check reads past it */}
                <div className="name" data-user-text>
                  {studyTitle(r)}
                  <KindTag kind={r.kind} />
                </div>
                <div className="note">
                  {[r.admin2, r.admin1, r.iso3].filter(Boolean).join(", ")}
                  {r.last_run && heads[r.last_run]?.buildings != null
                    ? ` · ${fmt(heads[r.last_run].buildings as number)} ${heads[r.last_run].buildings === 1 ? "building" : "buildings"}`
                    : r.area_km2 === null
                      ? ""
                      : ` · ${r.area_km2.toFixed(2)} km²`}
                </div>
                {r.last_run && r.last_status === "done" && (
                  <div
                    className="head"
                    data-testid="card-headline"
                    title="the business model's first column on the planner's lens: the subsidy per connection at the site's own affordable tariff, present value over the project's life, the figure Portfolio ranks sites on"
                  >
                    {headline(heads[r.last_run]) ?? "…"} {heads[r.last_run]?.subsidy != null && <TagChip tag="default" />}
                  </div>
                )}
                <div className="note" data-testid="card-state">
                  {stateText(r, r.last_run ? infos[r.last_run] : undefined)}
                  {r.last_run && beforeCorrections(infos[r.last_run]?.createdAt ?? r.last_run_at) && (
                    <>
                      {" "}
                      <span className="stale" title={CORRECTIONS.title} data-testid="card-before">
                        {CORRECTIONS.label}
                      </span>
                    </>
                  )}
                </div>
              </button>
            ))}
          </div>
          </ScrollBox>
        )}
          </>
        )}
      </section>
        </>
      )}

      {on("find-sites") && <FindSitesSection study={study} go={go} setMap={setMap} />}
    </>
  );
}

/** A study's name on its card: its own, else its district as a suggestion that says it is one,
 * until the study is renamed. */
/** Studies' finding sentence: how many there are, and the one run last with its date. */
export function studiesFigures(studies: Study[] | null): { n_studies: string; study_name: string; date: string } | null {
  const ran = (studies ?? []).filter((r) => r.last_run_at);
  if (!studies?.length || !ran.length) return null;
  const latest = ran.reduce((a, b) => (String(b.last_run_at) > String(a.last_run_at) ? b : a));
  const date = new Date(String(latest.last_run_at)).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" });
  return { n_studies: fmtGrouped(studies.length), study_name: studyTitle(latest), date };
}

function studyTitle(r: Study): string {
  if (r.name?.trim()) return r.name;
  const s = suggestedName(r);
  return s ? `${s} (suggested name)` : "Unnamed study";
}
