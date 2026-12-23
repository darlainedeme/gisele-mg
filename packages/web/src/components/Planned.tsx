// The planned boxes: "Coming later", what a tab says is planned, and "Also planned here", which
// lists the page's Later entries of What's next (content/roadmap.ts), read from there, not typed.
// The boxes say what is planned; nothing in one is built and no number in one is the run's
// (content/planned.ts). "Also planned here" opens in a drawer rather than in place, so it never
// pushes the panel past one screen.

import { useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { drawerRoot } from "./WhatsNext";
import { planFor } from "../content/roadmap";
import { plannedOn, type PlannedBox } from "../content/planned";
import { PAGE_DEF, type MainPage } from "../pagedefs";
import { useWorkingNotes } from "../workingNotes";
import { Drawer } from "./Drawer";
import { firstSentence } from "./WhatsNext";

function PlannedNotice({ children, boxId, testId = "planned", tight = false }: {
  children: ReactNode;
  boxId?: string;
  testId?: string;
  tight?: boolean;
}) {
  return (
    <div className={tight ? "later tight" : "later"} data-testid={testId} data-box={boxId}>
      <b>Coming later</b>{" "}{children}
    </div>
  );
}

/** One planned feature, using the same notice as the tab's shared plan. */
export function Planned({ box }: { box: PlannedBox }) {
  const notes = useWorkingNotes();
  return (
    <PlannedNotice boxId={box.id}>
      {box.text}
      {notes && <span className="later-ms"> ({box.milestone})</span>}
    </PlannedNotice>
  );
}

/** The page's Later entries of What's next, in a drawer that opens from a dashed box. */
export function AlsoPlanned({ page }: { page: MainPage }) {
  const [open, setOpen] = useState(false);
  const later = planFor(page).filter((x) => x.status === "Later");
  if (!later.length) return null;
  const title = PAGE_DEF[page].title;
  return (
    <>
      <button
        type="button"
        className="planned also"
        data-testid="also-planned"
        onClick={() => setOpen(true)}
        title="everything else planned for this page, from What's next"
      >
        <b className="h">Also planned here</b>
        <span className="muted">
          {" "}
          · {later.length} {later.length === 1 ? "item" : "items"} · click to open
        </span>
      </button>
      {open &&
        createPortal(
          <Drawer title={`Also planned here: ${title}`} onClose={() => setOpen(false)}>
            <p className="note">
              Everything else planned for this page, from its What&rsquo;s next list. None of it is built yet.
            </p>
            <table className="t" data-testid="also-planned-list">
              <thead>
                <tr>
                  <th>What</th>
                </tr>
              </thead>
              <tbody>
                {later.map((x) => (
                  <tr key={`${x.milestone} ${x.text}`}>
                    <td>{x.text}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Drawer>,
          drawerRoot(),
        )}
    </>
  );
}

/** What a page's tab draws of the plan: one compact "Coming later" line at the bottom of the
 * sub-page, the same everywhere, at most one a sub-page, its first box's first sentence. The rest,
 * and the page's other planned work, are in the What's next drawer by the page's title. With
 * working notes on, the line names the box's milestone. */
/** `tight`: placed by the page right under its sentence block, so no rule or space of its own. */
export function PlannedHere({ page, tab, tight = false }: { page: MainPage; tab: string; tight?: boolean }) {
  const boxes = plannedOn(page, tab);
  const notes = useWorkingNotes();
  if (!boxes.length) return null;
  const more = boxes.length - 1;
  return (
    <PlannedNotice tight={tight} testId="planned-here">
      {firstSentence(boxes[0].text)}
      {more > 0 ? ` And ${more} more under What’s next.` : ""}
      {notes && <span className="later-ms"> ({boxes[0].milestone})</span>}
    </PlannedNotice>
  );
}
