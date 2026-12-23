// Wind sized beside the PV: on Supply, block 6's wind record with the Study options switch "Wind reading"
// (block5.wind_option) on. The default case at the power-house plot is the run's sizing; the optimistic case on
// the windiest cell nearby is a case beside it with its tie line, labelled so, never the sizing. Since step 3
// wind is bought in whole machines of one class at a time, each class at the installed price, by a search that
// solves zero and each count it cannot rule out; a case that builds none says "none built", never USD 0. The
// low-price sensitivity sits beside the run. Wind is never firm. A run before step 3 still reads, its kW a
// fractional screen.
//
// Once MicroGridsPy's re-cost is swapped in, the swapped block 6 keeps block 6's wind record in its shape under
// `wind`, labelled the preview's, and carries MicroGridsPy's wind beside it under `wind_mgpy`, which the costs
// read; the page shows both, so it never says "no wind" beside a wind tile.
//
// Since block6/32 block 6 leaves the optimistic case and the low-price sensitivity to its background check after
// the pages, so the page's numbers come first: each says "not evaluated yet" until the check reports, then shows
// as before (`sideCase`).

import { fmt } from "../components/Num";
import { Block, Callout } from "../components/ui";
import { at, sentences, type Rec } from "./common";
import { MgpyWindRecord } from "./mgpyWind";

/** Block 6's wind record, or null when the switch was off (or the run is older). */
export function windOf(b6: unknown): Rec | null {
  const w = at(b6, "wind");
  return w && typeof w === "object" ? (w as Rec) : null;
}

/** MicroGridsPy's wind on a swapped block 6, or null on block 6's own. */
export function swappedWindOf(b6: unknown): Rec | null {
  const w = at(b6, "wind_mgpy");
  return w && typeof w === "object" ? (w as Rec) : null;
}

const n = (v: unknown, digits = 1): string => (typeof v === "number" ? fmt(v, digits) : "–");
const mwh = (v: unknown): string => (typeof v === "number" ? `${fmt(v / 1000, 1)} MWh/yr` : "–");

const NONE_BUILT = "none built";

/** The search's class row for a class, where the run has one (step 3). */
function searchClass(search: Rec, name: unknown): Rec {
  const rows = ((search.classes as Rec[] | undefined) ?? []).filter(Boolean);
  return rows.find((r) => r.turbine_class === name) ?? {};
}

function Classes({ rows, search }: { rows: Rec[]; search: Rec }) {
  const whole = rows.some((r) => typeof r.units === "number");
  return (
    <div className="tw">
      <table className="t" data-testid="wind-classes">
        <thead>
          <tr>
            <th>Class</th>
            <th className="n">Hub</th>
            <th className="n">Hub mean</th>
            <th className="n">Capacity factor</th>
            {whole && <th className="n">Price</th>}
            <th className="n">{whole ? "Machines" : "Sized"}</th>
            {whole ? <th className="n">kW</th> : <th className="n">As turbines</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const sc = searchClass(search, r.turbine_class);
            return (
              <tr key={String(r.turbine_class)}>
                <td>{String(r.turbine_class)}</td>
                <td className="n">{n(r.hub_m, 0)} m</td>
                <td className="n">{n(r.hub_mean_ms, 2)} m/s</td>
                <td className="n">{typeof r.capacity_factor === "number" ? `${fmt(r.capacity_factor * 100, 1)}%` : "–"}</td>
                {whole && <td className="n">{typeof sc.price_usd_kw === "number" ? `USD ${n(sc.price_usd_kw, 0)} a kW` : "–"}</td>}
                {whole ? (
                  <>
                    <td className="n">{typeof r.units === "number" && r.units > 0 ? n(r.units, 0) : NONE_BUILT}</td>
                    <td className="n">{typeof r.units === "number" && r.units > 0 ? `${n(r.kw, 0)} kW` : "–"}</td>
                  </>
                ) : (
                  <>
                    <td className="n">{n(r.kw, 1)} kW</td>
                    <td className="n">{n(r.turbines_equivalent, 2)}</td>
                  </>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** The search's counts, one line a class: what the relaxed LP took and how many counts were solved. */
export function searchLines(search: Rec): string[] {
  const rows = ((search.classes as Rec[] | undefined) ?? []).filter(Boolean);
  return rows.map((c) => {
    const cands = ((c.candidates as Rec[] | undefined) ?? []).filter(Boolean);
    const skip = (g: string) => cands.filter((x) => x.ground === g).length;
    const bound = skip("bound");
    const convex = skip("convexity");
    const skipped = [bound ? `${bound} on the bound` : "", convex ? `${convex} on convexity` : ""].filter(Boolean).join(", ");
    return (
      `${String(c.turbine_class)} at USD ${n(c.price_usd_kw, 0)} a kW: the relaxed LP takes ${n(c.relaxed_kw)} kW; ` +
      `${n(c.solved, 0)} of ${n(c.admissible, 0)} counts solved${skipped ? `, ${skipped} skipped` : ""}.`
    );
  });
}

/** The default case's line: the machines built and what they make, or none built. */
export function defaultLine(d: Rec): string {
  if (d.status === "none_built") return String(d.note ?? "No wind was built in this case.");
  if (typeof d.kw === "number" && d.kw > 0) {
    const machines = typeof d.units === "number" ? `${n(d.units, 0)} x ${String(d.turbine_class)} machines, ` : "";
    return `${machines}${n(d.kw)} kW of wind at the plot: ${mwh(d.available_kwh)} it could make, ${mwh(d.used_kwh)} used, ${mwh(d.curtailed_kwh)} spilled.`;
  }
  return String(d.note ?? "No wind at the plot.");
}

/** The tie line's line: none built, LV with its section, or MV with its end transformers. */
export function tieLine(tie: Rec): string {
  if (tie.kind === "none") return "No tie line: none built.";
  const section = typeof tie.conductor === "string" ? `, ${tie.conductor}` : "";
  const ends = tie.kind === "MV" ? `, with a ${n(tie.transformer_kva, 0)} kVA transformer at each end` : "";
  return `The tie line: ${String(tie.kind ?? "")}${section}, ${n(tie.length_m, 0)} m, USD ${n(tie.capex_usd, 0)} of capex${ends}.`;
}

/** The Study options switch that sizes on the every-count search: off, the pages size on the quick search and the
 * check runs after them; on, the pages run the every-count search themselves. */
export const EVERY_COUNT_KEY = "block6.wind_search_every_count";

/** A side case's status while block 6 leaves it to the background check (block6/32). */
export const AFTER_PAGES = "after_pages";

/** A side case's record, the optimistic case or the low-price sensitivity: block 6's own, or,
 * once block 6 leaves it to the background check after the pages (block6/32), the check's when it
 * has reported. Until then block 6's record, which says the case is not evaluated yet. */
export function sideCase(w: Rec, check: unknown, key: "optimistic" | "low_price"): Rec {
  const own = (w[key] ?? {}) as Rec;
  if (own.status !== AFTER_PAGES) return own;
  const sides = at(check, "sides");
  const got = sides && typeof sides === "object" ? (sides as Rec)[key] : undefined;
  return got && typeof got === "object" ? (got as Rec) : own;
}

/** The background check's line, or null when it hasn't run, wasn't needed or holds nothing. */
export function checkLine(check: unknown): { text: string; agrees: boolean } | null {
  const c = check && typeof check === "object" ? (check as Rec) : null;
  if (!c || c.status !== "computed" || typeof c.note !== "string") return null;
  return { text: c.note, agrees: c.agrees === true };
}

export function WindSizing({ b, check, onEveryCount }: { b: unknown; check?: unknown; onEveryCount?: () => void }) {
  const w = windOf(b);
  const line = checkLine(check);
  const mg = swappedWindOf(b);
  if (!w) return mg ? <MgpyWindRecord w={mg} /> : null;
  const d = (w.default ?? {}) as Rec;
  const search = (d.search ?? {}) as Rec;
  const o = sideCase(w, check, "optimistic");
  const low = sideCase(w, check, "low_price");
  const classes = ((d.classes as Rec[] | undefined) ?? []).filter(Boolean);
  const branches = ((o.branches as Rec[] | undefined) ?? []).filter(Boolean);
  const tie = (o.tie_line ?? {}) as Rec;
  const sizes = (o.sizes ?? {}) as Rec;
  return (
    <>
      <Block
        title={mg ? "Wind at the plot, the default case (provisional): the preview's sizing" : "Wind at the plot, the default case (provisional)"}
        how={
          <>
            Each turbine class that passes the entry rule at the power-house plot is bought in whole machines, one class at a time at its own
            price: a provisional installed cost estimate, USD 11,705 a kW for a machine through 20 kW and USD 8,001 above. The search solves zero and
            each count it cannot rule out, and skips a count only where a bound or convexity shows it cannot win; the cheapest complete cost
            wins, so a site may build none. Its output each hour is the generic turbine curve at its own hub. {String(w.curtailment ?? "")}.
            Its prices, O&amp;M share and life are placeholders until they are validated.
          </>
        }
      >
        <div className="note" data-testid="wind-default">
          {defaultLine(d)}
        </div>
        {classes.length > 0 && <Classes rows={classes} search={search} />}
        {searchLines(search).length > 0 && (
          <div className="note" data-testid="wind-search">
            {searchLines(search).join(" ")}
          </div>
        )}
        {line && (
          <div className="note" data-testid="wind-check">
            {line.text}
          </div>
        )}
        {line && !line.agrees && onEveryCount && (
          <button onClick={onEveryCount} data-testid="wind-check-run">
            Add every machine count searched to the run
          </button>
        )}
        {sentences(w.screen, w.firm, w.mgpy) && (
          <div className="note" data-testid="wind-engines">
            {sentences(w.screen, w.firm, w.mgpy)}
          </div>
        )}
        {mg && (
          <div className="note" data-testid="wind-swapped">
            MicroGridsPy&apos;s re-cost is shown on this page: its sizes, costs and business case read MicroGridsPy&apos;s wind below, and this
            case is the preview&apos;s, kept beside it.
          </div>
        )}
      </Block>
      {mg && <MgpyWindRecord w={mg} />}
      {o.status === "computed" ? (
        <Block
          title="Optimistic case: wind on the windiest cell nearby (provisional)"
          how={
            <>
              The tie line steps with the wind built, so the windiest cell&apos;s machines are searched with it: none, and each count with a tie
              rated from its own kW. Each branch&apos;s net present cost is its own run. {String(tie.basis ?? "")}.
            </>
          }
        >
          <div className="note" data-testid="wind-optimistic">
            <b>Optimistic case</b>, {n(o.distance_m, 0)} m from the plot:{" "}
            {o.chosen === "wind"
              ? typeof o.units === "number"
                ? `${n(o.units, 0)} x ${String(o.turbine_class)} machines pay for their tie line.`
                : "wind pays for its tie line."
              : o.none_built
                ? String((o.none_built as Rec).text ?? "")
                : "wind doesn't pay for its tie line."}{" "}
            {n(sizes.pv_kwp)} kWp of PV and {n(sizes.wind_kw)} kW of wind, a generation cost of USD {n(o.lcoe_usd_kwh, 3)} a kWh
            {o.chosen === "wind" ? " with the line" : ""}. A case beside the run's sizing, never its sizing: costs, the business case and the
            headline read the default case.
          </div>
          <div className="tw">
            <table className="t" data-testid="wind-branches">
              <thead>
                <tr>
                  <th>Branch</th>
                  <th className="n">Net present cost</th>
                  <th className="n">Of which the tie line</th>
                </tr>
              </thead>
              <tbody>
                {branches.map((r) => {
                  const none = r.status === "none_built";
                  return (
                    <tr key={String(r.branch)}>
                      <td>{String(r.branch)}</td>
                      <td className="n">{none ? NONE_BUILT : `USD ${n(r.npc_usd, 0)}`}</td>
                      <td className="n">{none ? NONE_BUILT : typeof r.tie_npc_usd === "number" ? `USD ${n(r.tie_npc_usd, 0)}` : ""}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="note" data-testid="wind-tie">
            {tieLine(tie)}
            {/* one sentence, one colon */}
            {o.tie_scope ? ` ${String(o.tie_scope).charAt(0).toUpperCase()}${String(o.tie_scope).slice(1)}.` : ""}
          </div>
        </Block>
      ) : (
        <Callout kind="info">
          <span data-testid="wind-optimistic">
            <b>Optimistic case:</b> {String(o.note ?? "none on this run.")}
          </span>
        </Callout>
      )}
      {low.status === AFTER_PAGES && (
        <Callout kind="info">
          <span data-testid="wind-low-price">
            <b>Low-price sensitivity:</b> {String(low.note ?? "")}
          </span>
        </Callout>
      )}
      {low.status === "computed" && (
        <Callout kind="info">
          <span data-testid="wind-low-price">
            <b>Low-price sensitivity</b>, every class at USD {n(low.price_usd_kw, 0)} a kW, the legacy equipment price:{" "}
            {low.built ? `${n(low.units, 0)} x ${String(low.turbine_class)} machines, ${n(low.wind_kw, 0)} kW` : "none built"}, a net present
            cost of USD {n(low.npc_usd, 0)} against the run&apos;s USD {n(low.run_npc_usd, 0)}. Beside the run, never its sizing.
          </span>
        </Callout>
      )}
    </>
  );
}
