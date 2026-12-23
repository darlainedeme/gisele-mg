// Bankability's source cells: a raw link in a source breaks anywhere on its own span, so the prose
// around it keeps its words whole and the column holds its longest word.
import type { ReactNode } from "react";

const URL_RE = /(https?:\/\/[^\s;,)]+)/g;

/** The source's text with each raw link on a span of its own (`.url`), the rest as it is. */
export function linkSpans(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(URL_RE)) {
    const at = m.index ?? 0;
    if (at > last) out.push(text.slice(last, at));
    out.push(
      <span key={at} className="url">
        {m[0]}
      </span>,
    );
    last = at + m[0].length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
