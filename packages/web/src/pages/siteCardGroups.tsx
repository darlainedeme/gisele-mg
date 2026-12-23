// Site card in grouped tiles and a small chart (Site: "grouped tiles and small charts instead of a
// long list"). One group says where the site is and what kind of place it is. The buildings by type
// draw once the buildings have been read.

import { Donut } from "../charts/kit";
import { Tile } from "../components/ui";
import type { SiteCard, Value } from "../types";
import { CLASS, hex } from "./legends";
import { COUNTRY } from "../countries";
import { plainSiteNote } from "./siteCard";

/** The country as a reader names it: Mozambique, not MOZ. */
export function countryValue(v: Value<string>): Value<string> {
  const code = v.value ?? "";
  return COUNTRY[code] ? { ...v, value: COUNTRY[code] } : v;
}

/** The twin's buildings by type, in the map's order, the types with none left out. */
export function typeCounts(byClass: Record<string, number> | null | undefined): [string, number][] {
  if (!byClass) return [];
  return Object.keys(CLASS)
    .filter((k) => (byClass[k] ?? 0) > 0)
    .map((k) => [k, byClass[k]] as [string, number]);
}

export function SiteCardGroups({ card, byClass }: { card: SiteCard; byClass?: Record<string, number> | null }) {
  const types = typeCounts(byClass);
  const settlement = card.settlement_class;
  return (
    <div className="card-groups" data-testid="site-card-groups">
      <section className="card-group" aria-labelledby="card-where">
        <h3 id="card-where">Where it is</h3>
        <div className="tiles t3">
          <Tile label="district" v={card.district} text />
          <Tile label="province" v={card.province} text sub={countryValue(card.country).value ? `in ${countryValue(card.country).value}` : undefined} />
          <Tile label="settlement type" v={{ ...settlement, note: settlement.note ? plainSiteNote(settlement.note) : null }} text />
        </div>
      </section>
      {types.length > 0 && (
        <section className="card-group" aria-label="Its buildings by type" data-testid="site-card-types">
          <Donut
            title="Buildings by type"
            parts={types.map(([label, value]) => ({ label, value, color: hex(CLASS[label]) }))}
            unit="buildings"
            digits={0}
            note="Types come from the app's building classification."
            showValues
          />
        </section>
      )}
    </div>
  );
}
