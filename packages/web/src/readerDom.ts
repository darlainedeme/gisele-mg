// Reader mode on the page itself: the reader's text of every block of the app, kept as React and
// the map write it. React owns the text nodes; this only rewrites their values and never adds,
// moves or removes a node, so React's next write simply lands and is read again. Tooltips and
// accessible names are rewritten the same way. Nothing here touches what the API stores or returns.
//
// A block is an element that is not inline (a paragraph, a cell, a heading, a button). Its
// text is the run of its text nodes, those inside its inline elements included, up to any
// block nested in it, which is read on its own. readerMode.ts says what each block keeps.

import { SEAM, hasLabel, hasName, hasReference, readerText, readerTracked, tracked } from "./readerMode";

// HTML's inline elements, and SVG's: the rest are blocks
const INLINE = new Set([
  "A",
  "ABBR",
  "B",
  "BDI",
  "BDO",
  "CITE",
  "CODE",
  "DATA",
  "DFN",
  "EM",
  "I",
  "KBD",
  "MARK",
  "Q",
  "S",
  "SAMP",
  "SMALL",
  "SPAN",
  "STRONG",
  "SUB",
  "SUP",
  "TIME",
  "U",
  "VAR",
  "TSPAN",
]);
// never read: code, styles, and what the reader types
const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEXTAREA", "INPUT", "CANVAS"]);
const ATTRS = ["title", "aria-label", "alt", "placeholder"];

function tagOf(el: Element): string {
  return el.tagName.toUpperCase();
}

function isInline(el: Element): boolean {
  return INLINE.has(tagOf(el));
}

/** The block a node's text belongs to. */
function blockOf(node: Node): Element | null {
  let el = node.nodeType === Node.ELEMENT_NODE ? (node as Element) : node.parentElement;
  while (el && isInline(el) && el.parentElement) el = el.parentElement;
  return el;
}

/** A block's own text nodes, in order, with null (a seam) at each edge of an inline element
 * and where a nested block parts them. A label and the note styled under it
 * (`Road buffer<span class="note">…</span>`) are then never one sentence. */
function textsOf(block: Element): (Text | null)[] {
  const out: (Text | null)[] = [];
  const walk = (el: Element) => {
    for (const child of el.childNodes) {
      if (child.nodeType === Node.TEXT_NODE) out.push(child as Text);
      else if (child.nodeType === Node.ELEMENT_NODE) {
        const e = child as Element;
        if (SKIP.has(tagOf(e))) continue;
        // What's next's "built in #NNN" keeps its number for the reader: its text is never
        // rewritten, and stands as a seam
        if (e.hasAttribute("data-reader-pr")) {
          out.push(null);
          continue;
        }
        out.push(null);
        if (isInline(e)) {
          walk(e);
          out.push(null);
        }
      }
    }
  };
  walk(block);
  return out;
}

/** One block's text nodes rewritten to what a reader sees, each keeping its own share. */
function rewriteBlock(block: Element): void {
  if (SKIP.has(tagOf(block)) || (block as HTMLElement).isContentEditable) return;
  const parts = textsOf(block);
  const nodes = parts.filter((p): p is Text => p !== null);
  if (!nodes.length) return;
  // the lexicon's names everywhere but where a reader reads a source as itself: a "How this is
  // calculated" box and a table marked data-reader-keep (the Assumptions, the data ledger). A
  // block with neither a team reference nor such a name is left alone
  const raw = nodes.map((n) => n.nodeValue ?? "").join("");
  const lexicon = !block.closest(".why-box, [data-reader-keep]");
  if (!hasReference(raw) && !(lexicon && (hasName(raw) || hasLabel(raw)))) return;
  // the block's text, a seam where a nested block parts it; each character's text node
  let joined = "";
  const owner: number[] = [];
  let index = 0;
  for (const p of parts) {
    if (p === null) {
      joined += SEAM;
      owner.push(-1);
      continue;
    }
    const v = p.nodeValue ?? "";
    joined += v;
    for (let i = 0; i < v.length; i++) owner.push(index);
    index += 1;
  }
  // a figure's own cell (a version, a code) keeps its value: "precompute" there is a version
  const out = readerTracked(tracked(joined), lexicon, lexicon && !block.closest(".num, code, kbd, samp"));
  const shares = nodes.map(() => "");
  for (let i = 0; i < out.text.length; i++) {
    const ch = out.text[i];
    if (ch === SEAM) continue;
    const o = out.from[i];
    const n = o >= 0 ? owner[o] : -1;
    if (n >= 0) shares[n] += ch;
  }
  nodes.forEach((node, i) => {
    if (node.nodeValue !== shares[i]) node.nodeValue = shares[i];
  });
}

function rewriteAttrs(el: Element): void {
  for (const name of ATTRS) {
    const v = el.getAttribute(name);
    if (v && hasReference(v)) el.setAttribute(name, readerText(v));
  }
}

/** Every block and every attribute under an element, the element's own block included. */
function rewriteUnder(el: Element, blocks: Set<Element>, attrs: Set<Element>): void {
  const own = blockOf(el);
  if (own) blocks.add(own);
  if (!isInline(el)) blocks.add(el);
  attrs.add(el);
  for (const d of el.querySelectorAll("*")) {
    if (!isInline(d)) blocks.add(d);
    attrs.add(d);
  }
}

const OBSERVE: MutationObserverInit = {
  subtree: true,
  childList: true,
  characterData: true,
  attributes: true,
  attributeFilter: ATTRS,
};

/** Reader mode on everything under `root`, now and as it changes. Returns its stop. */
export function startReader(root: Element): () => void {
  const apply = (blocks: Set<Element>, attrs: Set<Element>) => {
    for (const b of blocks) if (b.isConnected) rewriteBlock(b);
    for (const a of attrs) if (a.isConnected) rewriteAttrs(a);
  };
  const first = { blocks: new Set<Element>(), attrs: new Set<Element>() };
  rewriteUnder(root, first.blocks, first.attrs);
  apply(first.blocks, first.attrs);

  const observer = new MutationObserver((records) => {
    const blocks = new Set<Element>();
    const attrs = new Set<Element>();
    for (const r of records) {
      if (r.type === "characterData") {
        const b = blockOf(r.target);
        if (b) blocks.add(b);
      } else if (r.type === "attributes") attrs.add(r.target as Element);
      else
        for (const n of r.addedNodes) {
          if (n.nodeType === Node.ELEMENT_NODE) rewriteUnder(n as Element, blocks, attrs);
          else {
            const b = blockOf(n);
            if (b) blocks.add(b);
          }
        }
    }
    // this pass's own writes are not read again
    observer.disconnect();
    apply(blocks, attrs);
    observer.takeRecords();
    observer.observe(root, OBSERVE);
  });
  observer.observe(root, OBSERVE);
  return () => observer.disconnect();
}
