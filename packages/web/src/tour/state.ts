export const PROGRESS_KEY = "gisele.tour.v1";
export const DONE_KEY = "gisele.tour.done.v1";
export const REFERENCE_RUN = "r_20260101000000_0000e8a0";
export const REFERENCE_SITE = "s_00000000e8a0e8a0";

export interface Progress {
  index: number;
  skipped: number[];
  automatic: boolean;
  skipAsked: boolean;
  returnHash: string;
}

export function readProgress(): Progress | null {
  try {
    const p = JSON.parse(sessionStorage.getItem(PROGRESS_KEY) ?? "null") as Progress | null;
    return p && Number.isInteger(p.index) && p.index >= 0 && p.index < 30 &&
      Array.isArray(p.skipped) && p.skipped.every((n) => Number.isInteger(n) && n >= 0 && n < 30) &&
      typeof p.automatic === "boolean" && typeof p.skipAsked === "boolean" &&
      typeof p.returnHash === "string" && p.returnHash.startsWith("#/") ? p : null;
  } catch { return null; }
}

export function saveProgress(p: Progress | null): void {
  try { sessionStorage.setItem(PROGRESS_KEY, JSON.stringify(p)); } catch { /* this visit still works */ }
}

export function isDone(): boolean {
  try { return localStorage.getItem(DONE_KEY) === "1"; } catch { return false; }
}

export function markDone(): void {
  try { localStorage.setItem(DONE_KEY, "1"); } catch { /* private browsing */ }
}

/** Read once before any route normalisation, preserving every other query and the hash. */
export function takeStartIntent(): boolean {
  const url = new URL(window.location.href);
  const requested = url.searchParams.get("tour") === "1";
  if (requested) {
    url.searchParams.delete("tour");
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  }
  return requested;
}

let readOnly = false;
export const tourIsReadOnly = () => readOnly;
export function setTourReadOnly(value: boolean): void { readOnly = value; }

export function assertTourRead(method: string): void {
  if (readOnly && !["GET", "HEAD"].includes(method.toUpperCase())) {
    throw new Error("The reference study is read-only during the tour.");
  }
}
