// The Relative Wealth Index's credit, with its two links: once on each page that shows a value read from the
// index. `where` is the form for a block of many sites: "For each site whose households read the index:",
// then the credit. The words are RWI_CREDIT's, split at its two linked phrases, so the line and the constant
// can never differ.

import { CC_BY_NC_URL, RWI_CREDIT, RWI_DATA_URL, RWI_WHERE_LEAD } from "../content/licences";

const NAME = "Relative Wealth Index";
const LICENCE = "CC BY-NC 4.0";
const AT = RWI_CREDIT.indexOf(LICENCE);

export function RwiLicence({ where = false }: { where?: boolean }) {
  return (
    // a licence attribution names its dataset by law, so the reader suite keeps it, as it keeps
    // MapSPAM's
    <p className="note" data-testid="rwi-licence" data-reader-keep>
      {where ? RWI_WHERE_LEAD : ""}
      <a href={RWI_DATA_URL} target="_blank" rel="noreferrer">
        {NAME}
      </a>
      {RWI_CREDIT.slice(NAME.length, AT)}
      <a href={CC_BY_NC_URL} target="_blank" rel="noreferrer">
        {LICENCE}
      </a>
      {RWI_CREDIT.slice(AT + LICENCE.length)}
    </p>
  );
}

/** The credit as a mark on a figure's own line, where a figure stands alone: "BY-NC" linking the
 * legal code, the credit as its title. */
export function RwiMark() {
  return (
    <a
      className="tag nc"
      data-testid="rwi-mark"
      href={CC_BY_NC_URL}
      target="_blank"
      rel="noreferrer"
      title={RWI_CREDIT}
      aria-label={RWI_CREDIT}
    >
      BY-NC
    </a>
  );
}
