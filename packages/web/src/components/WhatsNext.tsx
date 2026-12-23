// "What's next" on every page: the planned work for the page, and on Home the whole plan in
// order. It is a small button beside the page's title that opens this drawer. Each entry has a
// status chip in light colours, green for done, amber for now or next, grey for later. A sub-page
// that holds nothing but a planned box is left off the reader's tabs and listed here instead.
// Everything it lists comes from content/roadmap.ts.

import { useState } from "react";
import { createPortal } from "react-dom";
import { planFor, updatedText, type PlanItem, type Status } from "../content/roadmap";
import { plannedOn } from "../content/planned";
import { PAGE_DEF, tabsOf, type MainPage } from "../pagedefs";
import { useWorkingNotes } from "../workingNotes";
import { Drawer } from "./Drawer";

/** Where a drawer opened from inside a page is drawn: the app's root, above every page layer
 * and inside what reader mode reads (workingNotes.tsx). */
export function drawerRoot(): Element {
  return document.getElementById("root") ?? document.body;
}

const CHIP: Record<Status, string> = { Done: "done", Now: "next", Next: "next", Later: "later" };

/** The first sentence of a planned box's text, for one line. */
export function firstSentence(text: string): string {
  const m = /^(.+?[.!?])(?:\s|$)/.exec(text);
  return m ? m[1] : text;
}

/** The sub-pages of a page that hold nothing but a planned box, each with its own What's next
 * entry's first sentence where it has one, else its first box's: off the reader's tabs, listed in
 * the drawer. */
export function plannedTabs(page: string): { title: string; text: string }[] {
  if (!(page in PAGE_DEF)) return [];
  return tabsOf(page as MainPage)
    .filter((t) => t.boxOnly)
    .map((t) => {
      const entry = planFor(page).find((x) => x.tab === t.slug);
      const box = plannedOn(page as MainPage, t.slug)[0];
      return { title: t.title, text: firstSentence(entry?.text ?? box?.text ?? "") };
    });
}

/** A page's planned work: Home's is the whole plan in order. */
export function WhatsNextList({ page, notes }: { page: string; notes: boolean }) {
  const items: PlanItem[] = planFor(page);
  const later = plannedTabs(page);
  return (
    <>
      <div className="meta" data-testid="whats-next-updated">
        Last updated {updatedText()}
      </div>
      {later.length > 0 && (
        <div className="wn-coming" data-testid="whats-next-coming">
          <h3>Coming later on this page</h3>
          <ul>
            {later.map((l) => (
              <li key={l.title}>
                <b>{l.title}.</b> {l.text}
              </li>
            ))}
          </ul>
        </div>
      )}
      {items.length === 0 ? (
        <p className="note">Nothing is planned for this page yet.</p>
      ) : (
        <ul className="wn-list" data-testid="whats-next">
          {items.map((x) => (
            <li key={`${x.milestone} ${x.text}`} data-status={x.status}>
              <span className={`wn-chip wn-${CHIP[x.status]}`}>{x.status}</span>
              <span className="wn-text">
                {x.text}
                {notes && <span className="wn-ms"> {x.milestone}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function WhatsNextDrawer({ page, title, onClose }: { page: string; title: string; onClose: () => void }) {
  const notes = useWorkingNotes();
  return (
    <Drawer title={`What's next: ${title}`} onClose={onClose}>
      <WhatsNextList page={page} notes={notes} />
    </Drawer>
  );
}

/** The button beside a page's title, and its drawer. */
export function WhatsNext({ page, title }: { page: string; title: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="whatsnext" onClick={() => setOpen(true)} data-testid="whats-next-button" aria-haspopup="dialog">
        What&rsquo;s next
      </button>
      {/* drawn at the app's root: in the map-as-canvas frame the button sits in the floating panel,
         whose layer would hold the drawer under the top bar, and the root is where reader mode
         reads */}
      {open && createPortal(<WhatsNextDrawer page={page} title={title} onClose={() => setOpen(false)} />, drawerRoot())}
    </>
  );
}
