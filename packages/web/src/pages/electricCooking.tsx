import type { BundleResult, EcookingBundle, EcookingRecord } from "../types";
import { Block, Tile } from "../components/ui";
import { ChartFrame, type Bind } from "../charts/frame";
import { useFitWidth } from "../charts/fitWidth";

const CASE_LABELS: Record<EcookingRecord["case"], string> = {
  epc_stacking: "Electric pressure cookers beside other fuels",
  full_electric_mixed: "Full electric, mixed menu",
  measured_partial_use: "Measured partial use",
  menu_events: "Menu events",
};

/** A bar for each local hour, its share of the day's cooking energy, drawn at its box's width. */
function HourShares({ shares, bind }: { shares: { time: string; percent: number }[]; bind: Bind }) {
  const [w, fitRef] = useFitWidth(515);
  const pitch = (w - 35) / 24;
  return (
    <svg ref={fitRef} data-testid="ecooking-template" viewBox={`-35 0 ${w} 130`} width="100%" role="img" aria-label="Cooking energy shares by local hour, 00:00 to 23:00, on a scale of 0 to 100%">
      {[0, 25, 50, 75, 100].map((percent) => <g key={percent}>
        <line className="ck-grid" x1={0} x2={w - 35} y1={110 - percent} y2={110 - percent} />
        <text x={-4} y={114 - percent} textAnchor="end" fontSize={11} fill="currentColor">{percent}%</text>
      </g>)}
      {shares.map(({ time, percent }, hour) => (
        <rect key={time} x={hour * pitch + 2} y={110 - percent} width={pitch - 4} height={percent} fill="var(--oi-blue)" {...bind(`${time}: ${percent.toFixed(2)}%`)}>
          <title>{`${time}: ${percent.toFixed(1)}%`}</title>
        </rect>
      ))}
      {[0, 6, 12, 18, 23].map((hour) => (
        <text key={hour} x={(hour + 0.5) * pitch} y={126} textAnchor="middle" fontSize={11} fill="currentColor">{String(hour).padStart(2, "0")}</text>
      ))}
    </svg>
  );
}

/** The tab's bundle props from the page's selected bundle: no result yet means the page is still
 * computing it (and says so), a result without `ecooking` is a computed bundle with no cooking
 * record. */
export function bundleCooking(result?: Pick<BundleResult, "ecooking"> | null): { bundle?: EcookingBundle; computing: boolean } {
  return { bundle: result?.ecooking, computing: !result };
}

/** `computing`: the page has no result for the selected bundle yet and says so ("Computing the ...
 *              bundle"), so the tab makes no claim about the bundle's cooking beside it. Three
 *              states stay apart: the bundle still computing (nothing said), a computed bundle
 *              with no cooking record (that, and no count), and a cooking record of zero
 *              participants (the only state that may say there are none). */
export function ElectricCooking({ rec, bundle, computing = false }: {
  rec?: EcookingRecord | null;
  bundle?: EcookingBundle | null;
  computing?: boolean;
}) {
  if (!rec) {
    return (
      <div className="note" data-testid="ecooking-off">
        Electric cooking is off in this run. Choose a case above to see what it adds to the day&apos;s load, and how many
        households cook on electricity. Each is a sensitivity, not a forecast.
      </div>
    );
  }

  const selectedCase = (
    <div className="note">
      <span data-testid="ecooking-case">{CASE_LABELS[rec.case]}</span>: {rec.case_basis} (
      <span data-testid="ecooking-sensitivity">a sensitivity, not a forecast</span>)
    </div>
  );
  if (rec.status === "not_evaluated") {
    return (
      <>
        {selectedCase}
        <div className="note" data-testid="ecooking-reason">{rec.reason}</div>
      </>
    );
  }

  const shares = rec.template.shares.map((share, hour) => ({ time: `${String(hour).padStart(2, "0")}:00`, percent: share * 100 }));
  return (
    <>
      <Block title="Electric cooking" how={`${rec.rule}. Method: ${rec.method}. Sources: ${rec.sources.join("; ")}.`}>
        {selectedCase}
        <div className="tiles">
          <Tile label="Take-up" v={rec.takeup} sub={rec.takeup.note} />
          <Tile label="Eligible share" v={rec.eligible_share} sub={rec.eligible_share.note} />
          {rec.kwh_participant_day && (
            <Tile label="One participant's daily energy" v={rec.kwh_participant_day} digits={2} sub={rec.kwh_participant_day.note} />
          )}
        </div>
        {bundle ? (
          <>
          <div className="tiles">
            <Tile label="Participants" v={bundle.participants} digits={0} />
            <Tile label="Daily cooking energy" v={bundle.kwh_day} digits={1} />
            <Tile label="Evening cooking energy" v={bundle.evening_kwh_day} digits={1} />
            <Tile label="Busiest hour" v={bundle.busiest_hour_kw} digits={2} sub={bundle.busiest_hour_kw.note} />
            <Tile label="One participant's monthly energy bill" v={bundle.bill_usd_month} digits={2} sub={bundle.bill_usd_month.note} />
          </div>
          {bundle.participants.value === 0 && (
            <div className="note" data-testid="ecooking-zero">The run computed no cooking participants in this bundle.</div>
          )}
          </>
        ) : computing ? null : (
          <div className="note" data-testid="ecooking-no-bundle">This bundle holds no cooking record.</div>
        )}
      </Block>
      <Block title="The 24-hour energy template" how={rec.template.basis}>
        <ChartFrame compact title="Cooking energy shares by local hour" data={{
          name: "hourly-cooking-energy-shares",
          header: ["Local hour", "Share of daily cooking energy (%)"],
          rows: shares.map(({ time, percent }) => [time, percent]),
        }}>
          {(bind) => <HourShares shares={shares} bind={bind} />}
        </ChartFrame>
        <div className="note">{rec.template.note}</div>
      </Block>
      <Block
        title="What the run can say"
        how="The record's own sentences, as stored: what the device can do, how its use overlaps today's cooking, the frozen cohort and what the network does not yet carry."
      >
        <p data-testid="ecooking-capability">{rec.device.capability}</p>
        <p data-testid="ecooking-overlap">{rec.overlap}</p>
        <p data-testid="ecooking-cohort">{rec.frozen_cohort}</p>
        <p data-testid="ecooking-network">{rec.network}</p>
      </Block>
      <Block title="Published ranges" how="Reference ranges alongside the stored run, with their sources and notes.">
        <div className="tw">
          <table className="t" data-testid="ecooking-benchmarks">
            <thead>
              <tr><th>What</th><th>Range</th><th>Source</th><th>Tag</th></tr>
            </thead>
            <tbody>
              {rec.benchmarks.map((benchmark, i) => (
                <tr key={i} data-testid="ecooking-benchmark">
                  <td>{benchmark.what}</td>
                  <td>{benchmark.range}{benchmark.note && <div className="note">{benchmark.note}</div>}</td>
                  <td>{benchmark.source}</td>
                  <td>{benchmark.tag}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Block>
    </>
  );
}
