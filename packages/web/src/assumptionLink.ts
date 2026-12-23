// A link to an input's Assumptions row (the reliability target links to
// block6.max_unserved_share's): the page asks for the row, then opens Settings, whose Assumptions
// list opens with the row's key as its search.

let asked: string | null = null;

/** Ask the next Assumptions list that opens to show `key`'s row. */
export function askRow(key: string): void {
  asked = key;
}

/** The row asked for, once: the list's first search. */
export function takeRow(): string | null {
  const k = asked;
  asked = null;
  return k;
}
