// The reader rule: what the default interface never shows. Reader mode (readerMode.ts) rewords it.

export interface ReaderPattern {
  pattern: RegExp;
  what: string;
}

export const READER_RULE: ReaderPattern[] = [
  { pattern: /block \d/i, what: "a step's internal number" },
  { pattern: /\bblocks \d+ and \d+\b/i, what: "two steps' internal numbers" },
];
