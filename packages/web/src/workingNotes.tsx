// "Show working notes": off by default, kept per browser like the colour theme. Off, the app reads
// in reader mode (readerDom.ts). On, every note reads as the team wrote it. Turning the notes on
// reloads the page, so React writes its own text again; turning them off rewrites the page in
// place.

import { useSyncExternalStore } from "react";
import { startReader } from "./readerDom";
import { startTermHints } from "./termHints";

const KEY = "gisele.notes";

let notesOn = read();
const listeners = new Set<() => void>();
let stop: (() => void) | null = null;

function read(): boolean {
  try {
    return localStorage.getItem(KEY) === "on";
  } catch {
    return false;
  }
}

/** Whether the working notes are shown. */
export function workingNotes(): boolean {
  return notesOn;
}

/** Show or hide the working notes, and remember the choice in this browser. */
export function setWorkingNotes(on: boolean): void {
  try {
    if (on) localStorage.setItem(KEY, "on");
    else localStorage.removeItem(KEY);
  } catch {
    // a private window: the choice holds for this page only
  }
  if (on === notesOn) return;
  notesOn = on;
  for (const l of listeners) l();
  if (on) {
    stop?.();
    stop = null;
    window.location.reload();
  } else readerOn();
}

/** Reader mode on the app's root, unless the notes are shown. */
export function readerOn(): void {
  const root = document.getElementById("root");
  if (notesOn || stop || !root) return;
  const reader = startReader(root);
  // the acronyms and raw dataset names reader mode leaves explain themselves
  const hints = startTermHints(root);
  stop = () => {
    reader();
    hints();
  };
}

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useWorkingNotes(): boolean {
  // the server's snapshot is the browser's: a page rendered to markup (the unit tests) reads
  // the same choice
  return useSyncExternalStore(subscribe, workingNotes, workingNotes);
}

/** The switch, in the footer and at the head of Settings. */
export function WorkingNotesSwitch({ explain = false }: { explain?: boolean }) {
  const on = useWorkingNotes();
  return (
    <label className={explain ? "notes-switch notes-switch-long" : "notes-switch"} data-testid="working-notes">
      <input type="checkbox" role="switch" checked={on} onChange={(e) => setWorkingNotes(e.target.checked)} />{" "}
      <span>
        Show working notes
        {explain && (
          <span className="note">
            {" "}
            Off: method notes keep their method and their source, and the team&apos;s own references are hidden. On:
            every note as the team wrote it.
          </span>
        )}
      </span>
    </label>
  );
}
