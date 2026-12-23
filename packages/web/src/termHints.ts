// Term hints: in reader mode, every acronym and raw dataset name left on a page ("SMOD", "PS6",
// "LCOE", "gridfinder") is underlined with dots and explains itself, from the lexicon, on hover and
// on tap. The underline is a CSS custom highlight, so nothing is added to the nodes React owns. The
// explanation is one box at the end of the body, outside the app's root, so reader mode never reads
// it.

import { SPELLINGS, isAcronym, type LexiconRow, type Spelling } from "./lexicon";

/** Whether a spelling earns a hint where a page leaves it: one that holds an acronym ("SMOD",
 * "CCG units", "IFC PS6"), a dataset's raw one-word name ("gridfinder"), or a term's code
 * name (part B: "buy_down", "run.as_of_year"), which a page pass rewords. */
export function hinted(s: Spelling): boolean {
  if (!s.row.hover) return false;
  if (s.row.kind === "unit") return true;
  if (s.row.kind === "term" && /^[A-Za-z][A-Za-z0-9]*(?:[_.][A-Za-z0-9]+)+$/.test(s.text)) return true;
  return s.text.split(/\s+/).some(isAcronym) || (s.row.kind === "dataset" && !/\s/.test(s.text));
}

const HINTS = SPELLINGS.filter(hinted);
const ROW = new Map(HINTS.map((s) => [s.text, s.row]));
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
// longest first, as SPELLINGS is sorted, so "GHS-SMOD" is one term and not "SMOD"; a term
// stands alone, so "MV" is not found in "MVA" nor "LP" in "help"
const TERM = new RegExp(`(?<![\\p{L}\\p{N}_&])(?:${HINTS.map((s) => esc(s.text)).join("|")})(?![\\p{L}\\p{N}_&])`, "gu");

export interface Term {
  at: number;
  end: number;
  text: string;
  row: LexiconRow;
}

/** The terms in a text, where each starts and ends. */
export function termsIn(text: string): Term[] {
  const out: Term[] = [];
  for (const m of text.matchAll(TERM)) {
    const row = ROW.get(m[0]);
    if (row) out.push({ at: m.index ?? 0, end: (m.index ?? 0) + m[0].length, text: m[0], row });
  }
  return out;
}

/** What the box says: the reader's name, unless it is the term itself, then the explanation. */
export function hintOf(term: string, row: LexiconRow): { name: string; text: string } {
  return { name: row.reader && row.reader !== term ? row.reader : term, text: row.hover };
}

// never scanned: code, styles, what the reader types, and the box itself
const SKIP = "script, style, noscript, textarea, input, select, [contenteditable], .term-hint";

interface Hit {
  range: Range;
  term: Term;
}

type HighlightRegistry = Map<string, unknown>;
type HighlightCtor = new (...ranges: Range[]) => unknown;

/** The hints on everything under `root`, now and as it changes. Returns its stop. */
export function startTermHints(root: Element): () => void {
  const registry = (globalThis.CSS as unknown as { highlights?: HighlightRegistry } | undefined)?.highlights;
  const Highlight = (globalThis as unknown as { Highlight?: HighlightCtor }).Highlight;
  // the hits under each element, so a pointer finds its own in a few steps
  let byParent = new Map<Element, Hit[]>();

  const box = document.createElement("div");
  box.className = "term-hint";
  box.id = "term-hint";
  box.setAttribute("role", "tooltip");
  box.hidden = true;
  document.body.append(box);
  let shown: Hit | null = null;
  let pinned = false;

  const scan = () => {
    byParent = new Map();
    const ranges: Range[] = [];
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const text = n as Text;
      const parent = text.parentElement;
      if (!parent || !text.data.trim() || parent.closest(SKIP)) continue;
      for (const term of termsIn(text.data)) {
        const range = document.createRange();
        range.setStart(text, term.at);
        range.setEnd(text, term.end);
        ranges.push(range);
        const hits = byParent.get(parent) ?? [];
        hits.push({ range, term });
        byParent.set(parent, hits);
      }
    }
    if (registry && Highlight) registry.set("term", new Highlight(...ranges));
    if (shown && !shown.range.startContainer.isConnected) hide();
  };

  const hide = () => {
    shown = null;
    pinned = false;
    box.hidden = true;
    document.body.classList.remove("term-hover");
  };

  const show = (hit: Hit, rect: DOMRect) => {
    shown = hit;
    const { name, text } = hintOf(hit.term.text, hit.term.row);
    box.replaceChildren();
    const b = document.createElement("strong");
    b.textContent = name;
    box.append(b, ` ${text}`);
    box.hidden = false;
    // below the term, or above it where the screen ends, and never past either side
    const w = box.offsetWidth;
    const h = box.offsetHeight;
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - w - 8));
    const below = rect.bottom + 6;
    const top = below + h > window.innerHeight - 8 ? Math.max(8, rect.top - h - 6) : below;
    box.style.left = `${left}px`;
    box.style.top = `${top}px`;
  };

  /** The hit under a point, and the rectangle of its line there. */
  const hitAt = (target: EventTarget | null, x: number, y: number): [Hit, DOMRect] | null => {
    if (!(target instanceof Element)) return null;
    for (const hit of byParent.get(target) ?? []) {
      for (const r of hit.range.getClientRects()) {
        if (x >= r.left && x <= r.right && y >= r.top && y <= r.bottom) return [hit, r];
      }
    }
    return null;
  };

  const onMove = (e: PointerEvent) => {
    if (e.pointerType !== "mouse" || pinned) return;
    const found = hitAt(e.target, e.clientX, e.clientY);
    if (!found) {
      if (shown) hide();
      return;
    }
    document.body.classList.add("term-hover");
    if (found[0] !== shown) show(found[0], found[1]);
  };

  // a tap (or a click) shows the hint and keeps it until the next tap elsewhere
  const onClick = (e: MouseEvent) => {
    const found = hitAt(e.target, e.clientX, e.clientY);
    if (!found) {
      if (pinned) hide();
      return;
    }
    if (pinned && found[0] === shown) return hide();
    show(found[0], found[1]);
    pinned = true;
  };

  const onKey = (e: KeyboardEvent) => {
    if (e.key === "Escape" && shown) hide();
  };

  let timer: number | null = null;
  const later = () => {
    if (timer === null) timer = window.setTimeout(() => ((timer = null), scan()), 120);
  };
  const onScroll = () => {
    if (shown) hide();
  };

  scan();
  const observer = new MutationObserver(later);
  observer.observe(root, { subtree: true, childList: true, characterData: true });
  document.addEventListener("pointermove", onMove, { passive: true });
  document.addEventListener("click", onClick, true);
  document.addEventListener("keydown", onKey);
  window.addEventListener("scroll", onScroll, { capture: true, passive: true });
  window.addEventListener("resize", onScroll, { passive: true });
  return () => {
    observer.disconnect();
    if (timer !== null) window.clearTimeout(timer);
    document.removeEventListener("pointermove", onMove);
    document.removeEventListener("click", onClick, true);
    document.removeEventListener("keydown", onKey);
    window.removeEventListener("scroll", onScroll, { capture: true });
    window.removeEventListener("resize", onScroll);
    registry?.delete("term");
    box.remove();
  };
}
