// MapSPAM 2020's licence line, with its links: carried by each block that shows a crop tonnage read
// from it, the land change tab's crops and the Productive page's sources and business cases. The
// words are MAPSPAM_LICENCE's, with the dataset and the licence's legal code linked.

import { CC_BY_SA_URL, MAPSPAM_DATA_URL } from "../content/licences";

export function MapspamLicence() {
  return (
    // a licence attribution names its dataset by law (CC BY-SA), so the reader suite keeps it,
    // as it keeps the data ledger's sources
    <p className="note" data-testid="mapspam-licence" data-reader-keep>
      Crop tonnages from{" "}
      <a href={MAPSPAM_DATA_URL} target="_blank" rel="noreferrer">
        MapSPAM 2020 v2r2
      </a>{" "}
      (IFPRI 2024),{" "}
      <a href={CC_BY_SA_URL} target="_blank" rel="noreferrer">
        CC BY-SA 4.0
      </a>
      : shared alike. IFPRI bears no responsibility for the analyses or interpretations presented here.
    </p>
  );
}
