// Study options: what the study may do, as the board's six groups of switches. The wired switches set the
// run's parameters: changes are held for the top bar's "Run with changes" (components/Held.tsx), which names
// what they re-run, read from the run graph (options.ts) and never typed, and starts one run as the
// Assumptions drawer's edits do. A switch whose feature runs on every study with no parameter to switch it is
// drawn locked on; one not built is drawn off with its milestone; one live on another tab is drawn off with
// the tab's name. A view row is live with or without a run: it changes only what the pages and the report
// show, holds nothing and re-runs nothing (views.ts). Presets are planned: the row is drawn, disabled. The
// groups sit in five sections: Demand, Supply, Costs, Money and Risk, each a fold of an accordion, all closed
// but the one holding the switch the viewer last changed (kept in this browser), so the board fits one screen
// with any one open.

import { useEffect, useState } from "react";
import type { PageProps } from "../App";
import { incomeEnabled } from "../incomeFeedback";
import { api } from "../api";
import { Opt } from "../components/Opt";
import { RowValue } from "../components/RowValue";
import { RerunTable } from "../components/RerunTable";
import { CapAmount, FromYear, HeldBar, sourceTag, useHeld } from "../components/Held";
import { Headline } from "../components/ui";
import { askRow } from "../assumptionLink";
import { setView, useViews } from "../views";
import {
  GROUPS,
  PRESETS,
  SECTIONS,
  SWITCHES,
  offWith,
  type SectionId,
  type Switch,
  type WiredSwitch,
} from "../options";
import { useNarrativeExtra } from "../narrativeExtra";
import type { GraphExport } from "../types";

export function OptionsPage({ study, tab, go }: PageProps) {
  const on = (t: string) => tab === t;
  const held = useHeld(study);
  const views = useViews();
  const [g, setG] = useState<GraphExport | null>(null);
  const [incomeGraph, setIncomeGraph] = useState<GraphExport | null>(null);
  const withIncome = incomeEnabled(study.status?.run.params);
  const rerunsTab = on("what-each-switch-re-runs");
  useEffect(() => {
    api.graph().then(setG).catch(() => setG(null));
  }, []);
  // the income feedback graph is read only by the re-runs table, so it is asked for only when that
  // tab opens: the board and Presets make the requests they made before the switch, and a page's
  // first load stays as it was
  useEffect(() => {
    if (!rerunsTab) return;
    incomeGraphOnce()
      .then(setIncomeGraph)
      .catch(() => setIncomeGraph(null));
  }, [rerunsTab]);

  const [open, setOpen] = useState<SectionId | null>(lastSection);
  const remember = (id: SectionId) => {
    setOpen(id);
    saveSection(id);
  };
  // the finding sentence's figures: the switches that change the study, and how many of them are
  // set away from their default, once the run's rows are read
  useNarrativeExtra("options/what-the-study-may-do", on("what-the-study-may-do") ? switchFigures(SWITCHES, held) : null);
  const counts = {
    wired: SWITCHES.filter((s) => s.state === "wired").length,
    view: SWITCHES.filter((s) => s.state === "view").length,
    locked: SWITCHES.filter((s) => s.state === "locked").length,
    elsewhere: SWITCHES.filter((s) => s.state === "elsewhere").length,
    planned: SWITCHES.filter((s) => s.state === "planned").length,
  };

  return (
    <>
      {on("what-the-study-may-do") && (
        <>
          <Headline>
            {/* one line at 1440 x 900: each locked switch says "always runs, not yet switchable" itself */}
            {counts.wired} switches change this study today, {counts.view} only what the pages show, {counts.locked} always
            run, {counts.elsewhere} are live on other tabs, and {counts.planned} come with their features.
          </Headline>
          <div className="presets" data-testid="presets" title="Planned, not built yet">
            <b>Presets</b>
            {PRESETS.map((p) => (
              <button key={p} className="chip" disabled>
                {p}
              </button>
            ))}
            <em className="ms">Planned</em>
          </div>
          <div className="optsections" data-testid="optgrid">
            {SECTIONS.map((sec) => {
              const all = SWITCHES.filter((x) => sec.groups.includes(x.group));
              const isOpen = open === sec.id;
              const changed = all.filter((x) => x.state === "wired" && held.isHeld(x)).length;
              return (
                <section key={sec.id} className={`optsection${isOpen ? " open" : ""}`} data-section={sec.id}>
                  <button
                    className="sechead"
                    aria-expanded={isOpen}
                    aria-controls={`optsec-${sec.id}`}
                    onClick={() => setOpen(isOpen ? null : sec.id)}
                  >
                    <span className="chev" aria-hidden="true">
                      {isOpen ? "▾" : "▸"}
                    </span>
                    <b>{sec.title}</b>
                    <span className="secsum">{summary(all)}</span>
                    {changed > 0 && <span className="secheld">{changed} changed, not yet re-run</span>}
                  </button>
                  {isOpen && (
                    <div className={`optgrid n${sec.groups.length}`} id={`optsec-${sec.id}`}>
                      {sec.groups.map((gid) => {
                        const grp = GROUPS.find((g) => g.id === gid)!;
                        return (
                          <div key={grp.id} className="card optcard" data-group={grp.id}>
                            {sec.groups.length > 1 || grp.title !== sec.title ? <h3>{grp.title}</h3> : null}
                            <div className="optrows">
                              {SWITCHES.filter((x) => x.group === grp.id).map((x) =>
                                x.state === "wired" ? (
                                  <Opt
                                    key={x.id}
                                    sw={x}
                                    value={held.valueOf(x)}
                                    staged={held.isHeld(x)}
                                    disabled={!held.runId || offWith(x, held.valueOf)}
                                    onChange={(v) => {
                                      remember(sec.id);
                                      held.set(x, v);
                                    }}
                                    tag={sourceTag(held, x)}
                                    choiceLabels={x.choicesFrom ? held.row(x.choicesFrom)?.choices : undefined}
                                    extra={
                                      x.id === "cap" ? (
                                        <span onInput={() => remember(sec.id)}>
                                          <CapAmount held={held} />
                                        </span>
                                      ) : x.id === "everyone" ? (
                                        <span onChange={() => remember(sec.id)}>
                                          <FromYear held={held} sw={x} />
                                        </span>
                                      ) : x.shows ? (
                                        <RowValue
                                          label={x.shows.label}
                                          edited={x.shows.edited}
                                          row={held.row(x.shows.key)}
                                          onOpen={() => {
                                            askRow(x.shows!.key);
                                            go("settings");
                                          }}
                                        />
                                      ) : undefined
                                    }
                                  />
                                ) : x.state === "view" ? (
                                  <Opt
                                    key={x.id}
                                    sw={x}
                                    value={views[x.view]}
                                    onChange={(v) => {
                                      remember(sec.id);
                                      setView(x.view, v === true);
                                    }}
                                  />
                                ) : (
                                  <Opt key={x.id} sw={x} />
                                ),
                              )}
                            </div>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>
              );
            })}
          </div>
          <HeldBar
            held={held}
            study={study}
            idle={
              <span className="note">
                A switch that is off costs nothing. Change one and this line says what it re-runs before you run it.
              </span>
            }
          />
        </>
      )}
      {rerunsTab && <RerunTable g={withIncome ? incomeGraph : g} incomeGraph={incomeGraph} />}
    </>
  );
}

// the graph with the income feedback's two steps, fetched once, the first time the re-runs
// tab opens; a failed fetch is asked again the next time
let incomeOnce: Promise<GraphExport> | null = null;
function incomeGraphOnce(): Promise<GraphExport> {
  incomeOnce ??= api.graph(true).catch((e: unknown) => {
    incomeOnce = null;
    throw e;
  });
  return incomeOnce;
}

/** What the study may do's figures: the switches that change the study, and those set away
 * from their default (read through each switch, as its tag is); none until the run's rows load. */
export function switchFigures(
  all: readonly Switch[],
  held: { row: (key: string) => { default?: unknown } | undefined; valueOf: (s: WiredSwitch) => unknown },
): { n_switches: string; n_on: string } | null {
  const wired = all.filter((s): s is WiredSwitch => s.state === "wired");
  if (!wired.some((s) => s.source && held.row(s.source.key))) return null;
  const changed = wired.filter((s) => held.valueOf(s) !== s.read({ params: {}, value: (k) => held.row(k)?.default }));
  return { n_switches: String(wired.length), n_on: String(changed.length) };
}

/** A section's switches counted by state, for its closed heading: the live-elsewhere ones
 * by the tab they are live on ("3 live on Closing the gap, 1 on Demand"). */
function summary(all: Switch[]): string {
  const n = (st: Switch["state"]) => all.filter((x) => x.state === st).length;
  const where = new Map<string, number>();
  for (const x of all) if (x.state === "elsewhere") where.set(x.where, (where.get(x.where) ?? 0) + 1);
  const elsewhere = [...where].map(([w, k], i) => `${k}${i === 0 ? " live" : ""} on ${w}`).join(", ");
  const parts = [
    n("wired") ? `${n("wired")} change this study` : "",
    n("view") ? `${n("view")} only what the pages show` : "",
    n("locked") ? `${n("locked")} always run` : "",
    elsewhere,
    n("planned") ? `${n("planned")} come with their features` : "",
  ].filter(Boolean);
  return `${all.length} switches: ${parts.join(", ")}`;
}

// the section of the switch this viewer last changed, kept in this browser only: a viewer's
// convenience, so the board opens where they left it, and closed when nothing is kept
const LAST_SECTION = "gisele.options.lastSection";

function lastSection(): SectionId | null {
  try {
    const v = window.localStorage.getItem(LAST_SECTION);
    return SECTIONS.some((x) => x.id === v) ? (v as SectionId) : null;
  } catch {
    return null;
  }
}

function saveSection(id: SectionId): void {
  try {
    window.localStorage.setItem(LAST_SECTION, id);
  } catch {
    // storage may be blocked (a private window): the board then opens closed
  }
}
