// Reader mode shows these names, and every acronym left on a page explains itself on hover and on
// tap (termHints.ts).

import raw from "./content/lexicon.csv?raw";
import { parseLexicon, spellingsOf, type LexiconRow, type Spelling } from "./lexiconParse";

export { isAcronym, parseCsv, type LexiconKind, type LexiconRow, type Spelling } from "./lexiconParse";

export const LEXICON: LexiconRow[] = parseLexicon(raw);

export const SPELLINGS: Spelling[] = spellingsOf(LEXICON);

/** The row a word or phrase on a page names, if the lexicon has it. */
export function lookup(text: string): LexiconRow | null {
  const t = text.trim();
  return SPELLINGS.find((s) => s.text === t)?.row ?? null;
}
