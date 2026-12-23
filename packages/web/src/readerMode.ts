// Reader mode: with working notes off, which is the default, a step's internal number reads as
// its page and the code's names read as the lexicon's. Nothing stored changes: the text is the
// run's and the app's as before, and "Show working notes" puts every word back.
//
// The rules, in order, on one block of text (a paragraph, a cell, a tooltip):
// 1. Plain substitutions: a tariff's consumption block becomes a band ("first block 0 to
//    300 kWh" is "first band 0 to 300 kWh"), a step's internal number becomes its page ("block
//    7" is "the Network step"), an atlas location keeps its number without the hash.
// 2. A bracket holding a number no page has loses that part.
// 3. A sentence that still holds one goes whole.
// 4. Punctuation left dangling is tidied.
//
// Every output character remembers the input character it came from, so the page's own text
// nodes can each take back their share (readerDom.ts) and no node is added or removed.

import { READER_RULE } from "./readerRule";
import { LEXICON } from "./lexicon";

// a step's internal number, by the page that shows it
const STEP_PAGE: Record<string, string> = {
  "0": "Site",
  "1": "Context",
  "2": "Community",
  "3": "Demand",
  "4": "Productive use",
  "5": "Site and resource",
  "6": "Supply",
  "7": "Network",
  "8": "Costs",
  "9": "Business model",
  "10": "Risks",
  "11": "Field plan",
  "12": "Report",
  "13": "Portfolio",
};

// a boundary between two text nodes of different elements: a sentence never runs across it
export const SEAM = "\u0000";

/** A string whose every character remembers where it came from (-1: nowhere, a seam). */
export interface Tracked {
  text: string;
  from: number[];
}

export function tracked(text: string): Tracked {
  // one origin a UTF-16 unit, as matchAll, slice and length count them: a character outside
  // the basic plane (an emoji) is two units and keeps both
  return { text, from: Array.from({ length: text.length }, (_, i) => i) };
}

type Replacer = string | ((m: RegExpMatchArray) => string);

/** Each match replaced: the replacement's characters come from the match's first one, and
 * a replacement that keeps a stretch of the match verbatim keeps that stretch's origins. */
function replace(t: Tracked, re: RegExp, by: Replacer): Tracked {
  const flags = re.flags.includes("g") ? re.flags : `${re.flags}g`;
  const g = new RegExp(re.source, flags);
  let text = "";
  const from: number[] = [];
  let last = 0;
  for (const m of t.text.matchAll(g)) {
    const at = m.index ?? 0;
    if (m[0] === "" && at === last && at > 0) continue;
    text += t.text.slice(last, at);
    from.push(...t.from.slice(last, at));
    const out = typeof by === "string" ? by.replace(/\$(\d)/g, (_, d: string) => m[Number(d)] ?? "") : by(m);
    const kept = out ? m[0].indexOf(out) : -1;
    text += out;
    if (kept >= 0) from.push(...t.from.slice(at + kept, at + kept + out.length));
    else for (let i = 0; i < out.length; i++) from.push(t.from[at] ?? -1);
    last = at + m[0].length;
  }
  text += t.text.slice(last);
  from.push(...t.from.slice(last));
  return { text, from };
}

/** Whether a text holds anything the reader rule forbids. */
export function hasReference(text: string): boolean {
  return READER_RULE.some(({ pattern }) => pattern.test(text));
}

/** A part of a bracket with its references gone, or null when nothing is left. */
function partKept(part: string): string | null {
  if (!hasReference(part)) return part;
  const kept = part.split(/,\s+/).filter((s) => !hasReference(s));
  return kept.length ? kept.join(", ") : null;
}

/** A bracket's content with its referencing parts gone, or null when nothing is left. */
function bracketKept(inner: string): string | null {
  const kept = inner.split(/;\s+/).map(partKept).filter((p): p is string => p !== null && p.trim() !== "");
  const out = kept.join("; ").trim();
  return out ? out : null;
}

/** Rule 2: the brackets, innermost first. */
function brackets(t: Tracked): Tracked {
  let out = t;
  for (let round = 0; round < 4; round++) {
    let changed = false;
    out = replace(out, /(\s*)\(([^()]*)\)/g, (m) => {
      const inner = m[2];
      if (!hasReference(inner.replaceAll(SEAM, ""))) return m[0];
      changed = true;
      const kept = bracketKept(inner);
      return kept === null ? "" : `${m[1]}(${kept})`;
    });
    if (!changed) break;
  }
  return out;
}

/** Rule 1: the substitutions that keep a sentence. */
function substitutions(t: Tracked): Tracked {
  let out = t;
  // a tariff's consumption block is a band
  out = replace(out, /\bblock (\d+) to (\d+)/gi, "band $1 to $2");
  // steps' internal numbers are their pages
  out = replace(out, /\b([Bb])locks (\d+) and (\d+)/g, (m) => {
    const a = STEP_PAGE[m[2]];
    const b = STEP_PAGE[m[3]];
    return a && b ? `${m[1] === "B" && opens(m) ? "The" : "the"} ${a} and ${b} steps` : m[0];
  });
  out = replace(out, /\b([Bb])lock (\d+)('s)?/g, (m) => {
    const page = STEP_PAGE[m[2]];
    if (!page) return m[0];
    // a capital opens a sentence; inside one it is the server's own capital, so "the" there
    return `${m[1] === "B" && opens(m) ? "The" : "the"} ${page} step${m[3] ?? ""}`;
  });
  // an atlas location keeps its number
  out = replace(out, /\b(Location|Atlas id|Atlas name) #(\d+)/g, "$1 $2");
  return out;
}

/** Rule 3: a sentence that still holds a reference goes whole. */
function sentences(t: Tracked): Tracked {
  if (!hasReference(t.text.replaceAll(SEAM, ""))) return t;
  // a sentence, or a clause, ends at a full stop, a question or exclamation mark, a
  // semicolon or a colon followed by a space or the end (so "1.03 km²" and "16:54" stay
  // whole), or at a seam
  return replace(t, /(?:[^.!?;:\u0000]|[.!?;:](?![.!?;:]*(?:\s|$|\u0000)))*(?:[.!?;:]+\s*|\u0000|$)/g, (m) =>
    m[0] && hasReference(m[0].replaceAll(SEAM, "")) ? (m[0].endsWith(SEAM) ? SEAM : "") : m[0],
  );
}

/** Rule 4: what the cuts leave dangling. */
function tidy(t: Tracked): Tracked {
  let out = t;
  out = replace(out, /[ \t]*\(\s*\)/g, "");
  out = replace(out, /[ \t]*[,;][ \t]*\)/g, ")");
  out = replace(out, /\([ \t]*[,;][ \t]*/g, "(");
  out = replace(out, /[ \t]+([,.;:)])/g, "$1");
  out = replace(out, /\(\s+/g, "(");
  out = replace(out, /([,;:])\1+/g, "$1");
  out = replace(out, /,\s*([.;:])/g, "$1");
  out = replace(out, /[ \t]{2,}/g, " ");
  out = replace(out, /^[ \t]*[,;:][ \t]*/g, "");
  out = replace(out, /[ \t]*[,;:]?[ \t]*$/g, "");
  return out;
}

// ------------------------------------------------------------------ the lexicon

const esc = (x: string) => x.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

// a dataset's spellings, longest first, for the brackets that name one as a line's source: the
// lexicon's datasets but for the tool's own tables (renamed below, not dropped), and
// OpenStreetMap, which the lexicon names through its lines
const DATASET_SPELLINGS = [
  ...LEXICON.filter((r) => r.kind === "dataset" && !r.publisher.startsWith("the tool")).flatMap((r) => [...r.internal, ...r.also]),
  "OpenStreetMap",
]
  .filter((x) => x.length >= 2 && !/et al\./.test(x))
  .sort((a, b) => b.length - a.length);
const DATASET_PART = new RegExp(`^(?:${DATASET_SPELLINGS.map(esc).join("|")})(?: \\d{4}| v\\d+)?$`, "i");

const NAME_HINT =
  /MicroGridsPy|MGPy|mgpy|github\.com\/|preview|\bLP\b|country register|\[\d+\]|to check|not re-read|\b[a-z][a-z0-9_]*\.[a-z0-9_.]*_[a-z0-9_]*\b/;
const DATASET_ANY = new RegExp(DATASET_SPELLINGS.map(esc).join("|"), "i");

// a dataset's spellings, and a term's code names (part B: "battery_kwh",
// "block9.public_billing"), each with its reader's name, for a name that is the whole of its
// element (a legend entry, a column header, a source cell, a chip, a table's key): there it
// reads as the lexicon's name, as a figure's engine tag does. Only the
// spellings that differ from the reader's name, in the lexicon's own case ("li" is the night
// lights' source, "Li" a person), and no citation ("Arderne et al. 2020"), which the sources
// list carries. A term's acronym ("LCOE") keeps its hint instead
const CODE_NAME = /^[A-Za-z][A-Za-z0-9]*(?:[_.][A-Za-z0-9]+)+$/;
const LABEL_OF = new Map<string, string>();
for (const r of LEXICON) {
  if (!r.reader || (r.kind !== "dataset" && r.kind !== "term")) continue;
  for (const x of [...r.internal, ...r.also]) {
    if (r.kind === "term" && !CODE_NAME.test(x)) continue;
    if (x.length >= 2 && x.toLowerCase() !== r.reader.toLowerCase() && !/et al\./.test(x) && !LABEL_OF.has(x)) LABEL_OF.set(x, r.reader);
  }
}
const LABEL_SOURCE = `(?<![\\p{L}\\p{N}_&-])(${[...LABEL_OF.keys()]
  .sort((a, b) => b.length - a.length)
  .map(esc)
  .join("|")})( \\d{4}| v\\d+)?(?![\\p{L}\\p{N}_&-])`;
const LABEL = new RegExp(LABEL_SOURCE, "gu");
const LABEL_ANY = new RegExp(LABEL_SOURCE, "u");

/** Whether a text holds a dataset's name standing as a word (a cheap test, before the label
 * rewrite). */
export function hasLabel(text: string): boolean {
  return LABEL_ANY.test(text);
}

/** Whether a text holds a name the lexicon gives a reader's form (a cheap test, before the
 * rewrite): an engine's name, the country register, a dotted field, or a bracket that may name
 * a dataset. */
export function hasName(text: string): boolean {
  return NAME_HINT.test(text) || (text.includes("(") && DATASET_ANY.test(text));
}

/** Whether a match opens a sentence: nothing but space and seams before it, or a full stop. */
function opens(m: RegExpMatchArray): boolean {
  return /(?:^|[.!?])[\s\u0000]*$/.test((m.input ?? "").slice(0, m.index ?? 0));
}

/** Whether a match is all the text of its element: a label, such as a figure's engine tag. */
function alone(m: RegExpMatchArray): boolean {
  const input = m.input ?? "";
  const at = m.index ?? 0;
  return /(?:^|\u0000)\s*$/.test(input.slice(0, at)) && /^\s*(?:\u0000|$)/.test(input.slice(at + m[0].length));
}

/** The lexicon's names: the two sizing engines by their reader names, a line's
 * source dropped from its bracket (it sits in the hover and the sources list), the country
 * table by its name, "to check" as "to be confirmed", and a dotted internal field by its last
 * word. Not in "How this is calculated", tooltips or a sources list, which keep their names. */
function names(t: Tracked, label = false): Tracked {
  if (!hasName(t.text)) return t;
  let out = t;
  // a bracket's part that is only a dataset's name (with a year or a version)
  out = replace(out, /\(([^()]*)\)/g, (m) => {
    const parts = m[1].split(/,\s+/);
    const kept = parts.filter((p) => !DATASET_PART.test(p.replaceAll(SEAM, "").trim()));
    if (kept.length === parts.length) return m[0];
    return kept.length ? `(${kept.join(", ")})` : "";
  });
  // a bracket that cites the code's repository ("(github.com/MicroGridsPy/MicroGridsPy, commit
  // 1838a6c)"): a source, which the sources list and working notes keep
  out = replace(out, /\s*\((?:https?:\/\/)?github\.com\/[^()]*\)/g, "");
  // the detailed sizing (the lexicon: MicroGridsPy sizing is "Detailed sizing"). The match
  // is the name alone, so its reader's words stay in the name's own text node, and whether it
  // opens a sentence is read from the text before it
  out = replace(out, /\b(?:MicroGridsPy|MGPy|mgpy)(?:'s sizing| sizing)\b/g, (m) => `${opens(m) ? "The" : "the"} detailed sizing`);
  out = replace(out, /\b(MicroGridsPy|MGPy|mgpy)('s)?(?![\w-])/g, (m) => {
    if (alone(m)) return "Detailed sizing";
    return `${opens(m) ? "The" : "the"} detailed sizing${m[2] ?? ""}`;
  });
  // the quick sizing (the lexicon: the preview's LP is "Quick sizing")
  out = replace(out, /\b([Tt])he preview's LP\b/g, (m) => `${m[1]}he quick sizing`);
  // not the report's preview ("the preview, the downloads, the PDF", "the preview on screen")
  out = replace(out, /\b([Tt])he preview(?!['\w-]| pages?\b| app\b| links?\b|,? the downloads\b| on screen\b)/g, (m) => `${m[1]}he quick sizing`);
  out = replace(out, /\b([Tt])he preview's\b/g, (m) => `${m[1]}he quick sizing's`);
  // a label of its own, as the figures' engine tag is: the lexicon's name as a label
  out = replace(out, /\b(?:preview|LP)\b/g, (m) => (alone(m) ? "Quick sizing" : m[0]));
  // the country table, with no register numbers
  out = replace(out, /\b([Cc])ountry register(?: v\d+)?/g, (m) => `${m[1]}ountry table`);
  out = replace(out, /\s*(?:\[\d+\])+/g, "");
  // a figure still to check reads "to be confirmed"; a question about what to check is no
  // figure's status. A reason to check the inputs also keeps its verb.
  out = replace(out, /(?<!\b[Ww]hat )(?<!\b[Rr]eason )\bto check\b|\bnot re-read\b/g, "to be confirmed");
  // a dotted internal field by its last word, its unit left to the figure beside it
  // (one the lexicon names that is the whole of its element is left for its label)
  out = replace(out, /\b(?:block\d+[a-z_0-9]*|run|finance|affordability[a-z_]*|lever\d|row\d+)\.(?:[a-z0-9_]+\.)*([a-z0-9_]+)\b/g, (m) =>
    label && alone(m) && LABEL_OF.has(m[0]) ? m[0] : m[1].replace(/_(?:usd_kwh|usd|kwh|kwp|kw|km|m2|m|pct)$/, "").replaceAll("_", " "),
  );
  return out;
}

/** A dataset's name that is the whole of its element, with a year or a version after it or
 * not ("WorldPop 2025"), as the lexicon's reader name; inside a sentence it stays, for the
 * page's own pass to reword, and its hint explains it. */
function labels(t: Tracked): Tracked {
  if (!LABEL_ANY.test(t.text)) return t;
  return replace(t, LABEL, (m) => (alone(m) ? `${LABEL_OF.get(m[1]) ?? m[1]}${m[2] ?? ""}` : m[0]));
}

/** A block of text as a reader sees it, each character with its origin. With `lexicon`, the
 * lexicon's names too; a "How this is calculated" box, a tooltip and a sources
 * list keep the datasets' own names. With `label` as well, a dataset's name that is the whole
 * of its element reads as the lexicon's; a figure's cell (a version, a code) keeps its value. */
export function readerTracked(t: Tracked, lexicon = false, label = lexicon): Tracked {
  let out = t;
  if (hasReference(out.text.replaceAll(SEAM, ""))) out = tidy(sentences(brackets(substitutions(out))));
  if (lexicon) {
    const named = names(out, label);
    if (named !== out) out = tidy(named);
    if (label) out = labels(out);
  }
  return out;
}

/** A string as a reader sees it (a tooltip, an accessible name, the page's title). */
export function readerText(text: string): string {
  return readerTracked(tracked(text)).text;
}
