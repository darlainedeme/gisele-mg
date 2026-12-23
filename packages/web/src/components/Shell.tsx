// The frame of every page in interface v3: the top bar, the rail of the 14 steps, the page's header
// with its tabs, and the footer. The rail's dots are the run's progress on each step, as before v3,
// and a page not built yet has a dashed ring; a tab has no dot when live and the dashed ring when
// planned (build status does not belong in the rail).

import { useEffect, useRef, useState, type ReactNode } from "react";
import { deskShare } from "../deskShare";
import { FINISHED, LENS_LABEL, LENS_NOTE, LENSES, splitBranch } from "../lens";
import { AFTER_STEPS, PAGE_DEF, RAIL_GROUPS, sequence, shownTabsOf, type MainPage, type PageDef } from "../pagedefs";
import { blockState, type Study } from "../study";
import type { Config, Lens } from "../types";
import { TariffChip } from "../drawnAt";
import { TagChip } from "./Num";
import { Rail as Progress } from "./Rail";
import { LENS_HELP, LENS_MECHANICS, SCENARIO_HELP, SwitchHelp } from "./SwitchHelp";
import { RunChanges } from "./RunChanges";
import { WorkingNotesSwitch, useWorkingNotes } from "../workingNotes";
import { WhatsNext } from "./WhatsNext";
import { footerWords } from "../footerWords";
import { TourButton } from "../tour/launcher";

/** A step's dot in the rail: the run's progress on it (ready, computing, failed, not in this run),
 * or planned for a page not built yet. Supply alone has a state between computing and ready: its
 * quick sizing is in and its detailed sizing is not. */
export type StepDot = "none" | "running" | "partial" | "ready" | "failed" | "planned";

const DOT_TEXT: Record<StepDot, string> = {
  none: "not in this run",
  running: "computing",
  partial: "quick sizing ready, detailed sizing computing",
  ready: "ready",
  failed: "failed",
  planned: "planned, not built yet",
};

/** Supply's detailed sizing, MicroGridsPy's step under each lens: computing until every one
 * has finished, failed when one has, and absent from a run that sizes on the quick sizing
 * alone (Study options, or a batch's run) or was saved before the step. */
export function detailedSizing(study: Study): "absent" | "running" | "done" | "failed" {
  const all = study.statusAll ?? study.status;
  const params = all?.run.params;
  if (!all || params?.supply_engine === "preview_only") return "absent";
  const rows = all.blocks.filter((b) => splitBranch(b.block)[0] === "block6_mgpy");
  if (!rows.length) {
    // the step's rows not listed yet on a run that holds it: still to come
    return all.run.status === "running" && params && "supply_engine" in params && !params.batch ? "running" : "absent";
  }
  if (rows.some((b) => b.status === "failed")) return "failed";
  return rows.every((b) => FINISHED.has(b.status)) ? "done" : "running";
}

function DotMark({ dot, className = "d" }: { dot: StepDot; className?: string }) {
  return <i className={`${className} ${dot}`} aria-label={DOT_TEXT[dot]} title={DOT_TEXT[dot]} />;
}

/** The run's progress on a page's step, as the rail drew it before v3: its block's state
 * (a block shown from an earlier run while this one computes counts as computing). The
 * site is ready once one is fixed; Risks, the field plan and the report, which have no
 * step of their own and read the whole run, are ready once the run is, as the run state
 * counts them. A page not built yet is planned, open or not. */
export function stepDot(study: Study, p: PageDef): StepDot {
  // a page not built yet, closed, or open to show what is planned
  if (!p.open || p.dot === "planned") return "planned";
  if (p.id === "site") return study.site ? "ready" : "none";
  if (p.block) {
    const s = blockState(study, p.block);
    if (p.id === "supply" && s === "ready") {
      // green only once MicroGridsPy has finished; orange while the quick sizing stands alone
      const detailed = detailedSizing(study);
      return detailed === "running" ? "partial" : detailed === "failed" ? "failed" : "ready";
    }
    return s === "stale" ? "running" : s;
  }
  if (!study.runId || !study.status) return study.runId ? "running" : "none";
  if (study.status.run.status === "failed") return "failed";
  return study.status.run.status === "running" ? "running" : "ready";
}

const DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

/** The study's place in the top bar: its name, its district and province, its buildings
 * counted before the run and the day the run was made. */
/** The study's name as the header shows it, or null before a site is picked. */
export function siteName(study: Study): string | null {
  const card = study.site?.site;
  if (!card) return null;
  return card.name || card.district.value || "Site";
}

/** The browser tab's title: the study, the page, the tool (UX review change 9). */
export function documentTitle(study: Study, page: MainPage, missing = false): string {
  if (missing) return "Page not found · GISEle-L";
  const name = page === "home" ? null : siteName(study);
  return [name, PAGE_DEF[page].title, "GISEle-L"].filter(Boolean).join(" · ");
}

function SiteChip({ study }: { study: Study }) {
  const card = study.site?.site;
  if (!card) return <div className="sitechip"><b>No site yet</b><small>pick one on the Site page</small></div>;
  const name = siteName(study) as string;
  const where = [card.district.value, card.province.value].filter(Boolean).join(", ");
  const n = card.buildings?.value;
  const made = study.status?.run.created_at;
  const parts = [
    where,
    typeof n === "number" ? `${n.toLocaleString("en-US")} buildings` : null,
    made ? `run of ${DATE.format(new Date(made))}` : null,
  ].filter(Boolean);
  return (
    <div className="sitechip" data-testid="sitechip" title={`${name}, ${parts.join(" · ")}`}>
      <StudyName study={study} name={name} />
      <small>{parts.join(" · ")}</small>
    </div>
  );
}

/** The study's name, which a click turns into a field to rename it: Enter or "save" keeps it,
 * Escape or "cancel" puts it back. The name is all the server changes, so the run, its figures and
 * its address stay as they are. */
function StudyName({ study, name }: { study: Study; name: string }) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(name);
  const [why, setWhy] = useState<string | null>(null);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (editing) field.current?.select();
  }, [editing]);
  if (!editing)
    return (
      <button
        className="studyname"
        data-testid="study-name-button"
        title="rename this study"
        // what a screen reader hears: what the button does, then the name it shows; the title is
        // only a tooltip
        aria-label={`Rename the study, ${name}`}
        onClick={() => {
          setText(name);
          setWhy(null);
          setEditing(true);
        }}
      >
        {name}
      </button>
    );
  const save = async () => {
    const next = text.trim();
    if (!next || next.length > 120) return setWhy("a name of 1 to 120 characters");
    if (next === name) return setEditing(false);
    if (await study.renameSite(next)) setEditing(false);
  };
  return (
    <form
      className="studyname-edit"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <input
        ref={field}
        aria-label="The study's name"
        data-testid="study-name-field"
        value={text}
        maxLength={120}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && setEditing(false)}
      />
      <button type="submit">save</button>
      <button type="button" className="link" onClick={() => setEditing(false)}>
        cancel
      </button>
      {why && <span className="note">{why}</span>}
    </form>
  );
}

/** The run in one line (all its steps ready, computing, or a step failed), and on a click
 * the step chips with their times (the progress rail of before v3). */
function RunState({ study, ready, total }: { study: Study; ready: number; total: number }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    window.addEventListener("mousedown", close);
    return () => window.removeEventListener("mousedown", close);
  }, [open]);
  const run = study.status?.run;
  const failed = (study.status?.blocks ?? []).filter((b) => b.status === "failed").length;
  const cached = (study.statusAll?.blocks ?? []).length > 0 && (study.statusAll?.blocks ?? []).every((b) => b.status === "cached");
  let state: "none" | "running" | "done" | "failed" = "none";
  let text = "no run yet";
  if (run && failed) {
    state = "failed";
    text = `${failed} step${failed === 1 ? "" : "s"} failed`;
  } else if (run?.status === "running") {
    state = "running";
    text = `computing · ${ready} of ${total} steps ready`;
  } else if (run) {
    state = "done";
    text = `all ${total} steps ready${cached ? " · cached" : ""}`;
  }
  return (
    <div className="runstate-box" ref={box}>
      <button className={`runstate ${state}`} onClick={() => setOpen((o) => !o)} aria-expanded={open} data-testid="runstate">
        <i />
        {text}
      </button>
      {open && (
        <div className="runstate-pop" role="dialog" aria-label="The run's steps">
          <Progress study={study} />
        </div>
      )}
    </div>
  );
}

// the run's cases in the order the switch shows them
const CASES = ["low", "central", "high"];

export function TopBar({
  study,
  page,
  tab,
  bundle,
  pickBundle,
  ready,
  total,
  onAssumptions,
  onReport,
}: {
  study: Study;
  page: MainPage;
  tab: string;
  bundle: string;
  pickBundle: (b: string) => void;
  ready: number;
  total: number;
  onAssumptions: () => void;
  onReport: () => void;
}) {
  const lens = study.lens;
  const oneLens = Boolean(study.runId) && study.lenses.length === 1;
  const runBundles = study.status?.run.params.bundles ?? [];
  const held = CASES.filter((b) => runBundles.includes(b));
  return (
    <header className="top">
      {/* the logo, its colour-on-white or colour-on-dark lockup as the
         theme is */}
      <span className="brand" role="img" aria-label="GISEle-L" data-testid="brand">
        <img className="brand-light" src={`${import.meta.env.BASE_URL}brand/gisele-l-horizontal-on-white.svg`} alt="" width={113} height={28} />
        <img className="brand-dark" src={`${import.meta.env.BASE_URL}brand/gisele-l-horizontal-on-dark.svg`} alt="" width={113} height={28} />
      </span>
      <SiteChip study={study} />
      <RunState study={study} ready={ready} total={total} />
      <span className="grow" />
      {/* row T1: the low, central and high switch shows only the cases the run holds, and only when
         it holds more than one, so a click never starts a run. Every pinned example holds central
         alone, so the bar has no switch on them; Study options keeps the choice of cases for a
         study someone runs on purpose. */}
      {held.length > 1 && (
        <>
          <span className="seg" aria-label="Scenario" data-testid="scenario-switch" title="the bundle of assumptions the pages show">
            {held.map((b) => (
              <button key={b} className={b === bundle ? "on" : ""} aria-pressed={b === bundle} onClick={() => pickBundle(b)}>
                {b}
              </button>
            ))}
          </span>
          <SwitchHelp label="What low, central and high mean" lines={SCENARIO_HELP} />
        </>
      )}
      {/* Summary shows the planner and the investor side by side, so the switch stays on the pages
         after it */}
      {page !== "summary" && (
        <>
          <span
            className="seg"
            aria-label="Lens"
            data-testid="lens-switch"
            title={`${LENS_NOTE.planner}; ${LENS_NOTE.investor}. Both are in every run: the switch recomputes nothing.`}
          >
            {LENSES.map((l: Lens) => {
              const held = !oneLens || study.lenses.includes(l);
              return (
                <button
                  key={l}
                  className={lens === l ? "on" : ""}
                  aria-pressed={lens === l}
                  onClick={() => study.setLens(l)}
                  disabled={!held}
                  title={
                    held
                      ? LENS_NOTE[l]
                      : `this run was saved before both lenses were in every run: it holds the ${study.lenses[0]} lens only. Run it again to compute both.`
                  }
                >
                  {LENS_LABEL[l]}
                </button>
              );
            })}
          </span>
          <SwitchHelp label="What planner and investor mean" lines={LENS_HELP} extra={LENS_MECHANICS} />
        </>
      )}
      <TariffChip study={study} page={page} tab={tab} />
      {/* Every edit on any page waits here for one run */}
      <RunChanges study={study} />
      {/* B5: the tour is always a click away near the top; Home's Studies tab leads with its own
         button, so the bar doesn't repeat it there */}
      {!(page === "home" && tab === "studies") && <TourButton top />}
      <button className="btn" onClick={onAssumptions} disabled={!study.runId}>
        Assumptions
      </button>
      <button className="btn dark" onClick={onReport} disabled={!study.site}>
        Report
      </button>
    </header>
  );
}

/** Home, the 14 steps with the run's progress on each, then Portfolio, Run map, Study
 * options and Settings. A page not built yet has the dashed ring and says so; the steps
 * wait for a site. */
export function StepRail({ page, study, go }: { page: MainPage; study: Study; go: (p: MainPage) => void }) {
  const hasSite = Boolean(study.site);
  const item = (p: PageDef, sec = false): ReactNode => {
    const needsSite = p.n !== null && p.id !== "site" && !hasSite;
    const disabled = !p.open || needsSite;
    const why = !p.open ? "planned: its page is not built yet" : needsSite ? "fix a site first" : undefined;
    return (
      <button
        key={p.id}
        className={`step${sec ? " sec" : ""}${page === p.id ? " cur" : ""}`}
        aria-current={page === p.id ? "page" : undefined}
        onClick={() => go(p.id)}
        disabled={disabled}
        title={why}
        data-page={p.id}
      >
        {p.n !== null && <span className="n">{p.n}</span>}
        {sec ? !p.open && <DotMark dot="planned" /> : <DotMark dot={stepDot(study, p)} />}
        {p.rail ?? p.title}
      </button>
    );
  };
  return (
    <nav className="steprail" aria-label="Pages">
      <button className={`step home${page === "home" ? " cur" : ""}`} onClick={() => go("home")} data-page="home">
        <span className="n">⌂</span>Home
      </button>
      {item(PAGE_DEF.summary)}
      <div className="railsep" />
      {/* the steps in five groups, each under its heading; a phone's rail, which runs sideways, and
         the folded rail show a line between groups instead */}
      {RAIL_GROUPS.map((g) => (
        <div key={g.title} className="railgroup" role="group" aria-label={g.title}>
          <div className="railhead" aria-hidden="true">
            {g.title}
          </div>
          {g.pages.map((id) => item(PAGE_DEF[id]))}
        </div>
      ))}
      <div className="railsep" />
      {AFTER_STEPS.map((id) => item(PAGE_DEF[id], true))}
    </nav>
  );
}

/** The page's number, title and question, then its tabs: a planned one has the dashed
 * ring, a live one no dot. */
export function PageHeader({
  page,
  tab,
  setTab,
  aside,
}: {
  page: MainPage;
  tab: string;
  setTab: (t: string) => void;
  // beside the title: the floating panel's width switch in frame v4
  aside?: ReactNode;
}) {
  const def = PAGE_DEF[page];
  const notes = useWorkingNotes();
  // the open tab in sight in its strip on a narrow screen, centred where it was out of view,
  // without moving the page (at 390 People sat off-screen)
  const strip = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const s = strip.current;
    const b = s ? Array.from(s.children).find((el) => (el as HTMLElement).dataset.tab === tab) : undefined;
    if (!s || !b) return;
    const sr = s.getBoundingClientRect();
    const br = b.getBoundingClientRect();
    if (br.left < sr.left || br.right > sr.right) s.scrollLeft += br.left - sr.left - (sr.width - br.width) / 2;
  }, [tab, page]);
  const tabs = shownTabsOf(page, notes);
  return (
    <div className="ph" data-tour="page-heading">
      <h1>
        {def.n !== null && (
          <>
            <span className="pn">{def.n}</span>
            <span className="sr-only">. </span>
          </>
        )}
        {def.title}
      </h1>
      {/* What's next, a button beside the title */}
      <WhatsNext page={page} title={def.title} />
      {aside}
      <span className="q">{def.question}</span>
      <div className="tabsrow">
        <div className="tabs" role="tablist" aria-label={`${def.title}'s tabs`} ref={strip}>
          {tabs.map((t) => (
            <button
              key={t.slug}
              role="tab"
              className={`tab${t.slug === tab ? " on" : ""}`}
              aria-selected={t.slug === tab}
              onClick={() => setTab(t.slug)}
              data-tab={t.slug}
            >
              {t.dot === "planned" && <DotMark dot="planned" className="" />}
              {t.title}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

/** Next and Previous under every sub-page: the sub-page before and after this one in the study's
 * order, across pages, and where the reader is in this page's sub-pages. It stands at the panel's
 * foot, outside what scrolls. */
export function SubpageNav({ page, tab, go }: { page: MainPage; tab: string; go: (p: MainPage, t: string) => void }) {
  const notes = useWorkingNotes();
  const seq = sequence(notes);
  const i = seq.findIndex((s) => s.page === page && s.slug === tab);
  if (i < 0) return null;
  const prev = seq[i - 1];
  const next = seq[i + 1];
  const own = seq.filter((s) => s.page === page);
  const k = own.findIndex((s) => s.slug === tab);
  // a step on another page names its page too
  const label = (s: { page: MainPage; title: string }) => footerWords(s.page === page ? s.title : `${PAGE_DEF[s.page].title}: ${s.title}`);
  return (
    <nav className="subnav" aria-label="Previous and next" data-testid="subnav">
      {prev ? (
        <button className="prev" onClick={() => go(prev.page, prev.slug)} data-testid="subnav-prev">
          <span aria-hidden="true">‹ </span>
          {label(prev)}
        </button>
      ) : (
        <span />
      )}
      <span className="where" data-testid="subnav-where">
        {k + 1} of {own.length} in {PAGE_DEF[page].title}
      </span>
      {next ? (
        <button className="next" onClick={() => go(next.page, next.slug)} data-testid="subnav-next">
          {next.page === page ? "Next: " : "Next page, "}
          {label(next)}
          <span aria-hidden="true"> ›</span>
        </button>
      ) : (
        <span />
      )}
    </nav>
  );
}

/** The run's id, code version, git sha and seed, its desk-based share and the tag legend; then the
 * way to the data and licences and the colours. */
export function Footer({
  study,
  config,
  onData,
  theme,
}: {
  study: Study;
  config: Config;
  onData: () => void;
  theme: ReactNode;
}) {
  const run = study.status?.run;
  const [desk, setDesk] = useState<{ desk: number; total: number } | null>(null);
  useEffect(() => {
    setDesk(null);
    if (!run?.run_id) return;
    let live = true;
    deskShare(run.run_id, study.lens)
      .then((d) => live && setDesk(d))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [run?.run_id, study.lens]);
  const parts = run
    ? [
        `run ${run.run_id}`,
        `code ${run.code_version}`,
        `sha ${run.git_sha.slice(0, 7)}`,
        `seed ${run.seed}`,
        desk ? `${desk.desk} of ${desk.total} inputs desk-based` : null,
      ].filter(Boolean)
    : [`GISEle-L ${config.version}`, config.profile, "open data", "EUPL-1.2"];
  return (
    <footer className="foot" data-testid="footer">
      <span>{parts.join(" · ")}</span>
      <span className="legend" aria-label="provenance tags">
        every number carries its tag:
        <TagChip tag="measured" /> measured <TagChip tag="proxy" /> proxy <TagChip tag="default" /> assumed{" "}
        <TagChip tag="user" /> user <TagChip tag="reference" /> reference
      </span>
      <span className="grow" />
      <button className="link" onClick={onData} disabled={!study.runId}>
        data and licences
      </button>
      <WorkingNotesSwitch />
      {theme}
    </footer>
  );
}
