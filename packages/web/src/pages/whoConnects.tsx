// Who connects by wealth fifth (Study options), on Demand's Who connects tab: drawn from block 3's
// own pairing, never a figure of its own.

import { fmt } from "../components/Num";
import { Block } from "../components/ui";
import type { DemandResult } from "../types";

/** Who connects by wealth fifth (Study options): on a run with the wealth link on, each fifth's
 * share connecting beside the unlinked draw on the same households, kept for comparison;
 * nothing with the link off. */
export function WhoConnectsTable({ wc }: { wc: DemandResult["who_connects"] }) {
  if (!wc || !(wc.rho > 0) || !wc.fifths?.length) return null;
  return (
    <Block
      title="Who connects by wealth fifth"
      how={`Each fifth's share of households connecting at the offer with the wealth link on (rank correlation ${fmt(wc.rho, 2)}), beside the same households' unlinked draw. ${wc.basis}`}
    >
      <table className="t" data-testid="who-connects-wealth">
        <thead>
          <tr>
            <th>Wealth fifth</th>
            <th className="n">Connecting, link {fmt(wc.rho, 2)}</th>
            <th className="n">Connecting, no link</th>
          </tr>
        </thead>
        <tbody>
          {wc.fifths.map((f, i) => (
            <tr key={f}>
              <td>{f}</td>
              <td className="n">{fmt((wc.share_connected[i] ?? NaN) * 100, 0)}%</td>
              <td className="n">{fmt((wc.share_connected_rho_0[i] ?? NaN) * 100, 0)}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Block>
  );
}

