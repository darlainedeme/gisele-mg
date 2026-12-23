// The lexicon's rows from its CSV, with no Vite import, so the browser tests read the same file
// with node's fs.

export type LexiconKind = "dataset" | "term" | "unit" | "tag" | "citation" | "strip";

export interface LexiconRow {
  kind: LexiconKind;
  internal: string[]; // as the code or the run writes it, "; " separating spellings
  also: string[]; // other spellings found on the pages
  reader: string; // what a page shows
  hover: string; // the popover, under 25 words
  publisher: string;
}

/** A CSV file's rows: commas separate, double quotes quote, two double quotes escape one. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (c === '"') quoted = false;
      else cell += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") {
      row.push(cell);
      cell = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else cell += c;
  }
  if (cell !== "" || row.length) {
    row.push(cell);
    rows.push(row);
  }
  return rows.filter((r) => r.some((c) => c !== ""));
}

const split = (s: string) =>
  s
    .split(";")
    .map((x) => x.trim())
    .filter(Boolean);

/** The lexicon's rows from the CSV's text. */
export function parseLexicon(text: string): LexiconRow[] {
  const [head, ...body] = parseCsv(text);
  const at = (name: string) => head.indexOf(name);
  return body.map((r) => ({
    kind: r[at("kind")] as LexiconKind,
    internal: split(r[at("internal")]),
    also: split(r[at("also_written_as")]),
    reader: r[at("reader_name")],
    hover: r[at("hover")],
    publisher: r[at("publisher")],
  }));
}

/** A spelling a page may show, with the row it belongs to. */
export interface Spelling {
  text: string;
  row: LexiconRow;
}

// spellings that are words of ordinary English too, never treated as a term on their own
const TOO_COMMON = new Set(["preview", "the preview", "li", "osm", "homesteads", "precompute", "stale"]);

/** Every dataset's and term's spelling, longest first, so "GHS-SMOD" is found before "SMOD". */
export function spellingsOf(rows: LexiconRow[]): Spelling[] {
  return rows
    .filter((r) => r.kind === "dataset" || r.kind === "term" || r.kind === "unit")
    .flatMap((row) => [...row.internal, ...row.also].map((text) => ({ text, row })))
    .filter((s) => s.text.length >= 2 && !TOO_COMMON.has(s.text))
    .sort((a, b) => b.text.length - a.text.length);
}

/** An acronym or a dataset's short name: what earns a hover where it is left on a page. */
export function isAcronym(text: string): boolean {
  return /^(?=.*[A-Z].*[A-Z])[A-Za-z0-9&-]{2,12}$/.test(text) || /^PS\d$|^P\d{2}$|^kWp$/.test(text);
}
