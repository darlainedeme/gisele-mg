// Read the stored run only.

import { heldValue } from "../pending";
import { BarChart, LineChart } from "../charts/kit";
import { Num, TagChip, fmt, sourceText } from "../components/Num";
import { Planned } from "../components/Planned";
import { AllOutputs, Block, Headline, InFull, KV, PageHead, ScrollBox, Tile } from "../components/ui";
import type { PageProps } from "../App";
import type { Tag, Value } from "../types";
import { readerText } from "../readerMode";
import { BlockWait, at, num, usd, val, type Rec } from "./common";
import { useCostMap } from "./costMap";
import { HYDRO_COST_CAVEAT } from "./hydroSizing";
import { pageEngine, useSizing } from "./sizing";
import { CapitalBreakdown, CostBenchmark, benchmarkGroups, costNumber } from "./costCharts";
import "./costs.css";

export const BOUGHT: Record<string, string> = { imported: "imported", local: "local", "n/a": "not applicable" };
const SPLIT_CHANGE = "costs.opex_split";
const TAX_LABELS: Record<string, string> = {
  import_duty_rate: "Import duty",
  vat_rate: "Value-added tax (VAT)",
  public_project_exempt: "Public project exempt",
  solar_exemption: "Solar equipment exempt",
};

export function CostsPage(props: PageProps) {
  return <CostsTab key={`${props.study.status?.run.run_id ?? "run"}/${props.tab}`} {...props} />;
}

function CostsTab({ study, setMap, tab, go }: PageProps) {
  const on = (t: string) => tab === t;
  const b = study.blocks.block8 as Rec | undefined;
  const mapControls = useCostMap({ study, tab, setMap });
  const sz = useSizing(study);
  const head = <PageHead page="costs" n={9} title="Costs" question="What does it cost to build and to run, and how sure are we?" />;
  if (!b)
    return (
      <>
        {head}
        <BlockWait study={study} block="block8" what="Costs" />
      </>
    );

  const groups = (at(b, "capex", "by_group") ?? {}) as Rec;
  const shares = (at(b, "shares") ?? {}) as Rec;
  const bench = (at(b, "benchmarks") ?? []) as Rec[];
  const heads = (at(b, "headlines") ?? {}) as Rec;
  const opex = (at(b, "opex_by_year") ?? []) as (number | null)[];
  const repl = (at(b, "replacements") ?? []) as Rec[];
  const taxes = (at(b, "taxes") ?? {}) as Rec;
  const split = (at(b, "opex_split") ?? {}) as Rec;
  const parts = (split.year5_shares ?? {}) as Rec;
  const esmap = (split.esmap_2019_shares ?? {}) as Rec;
  const factors = (split.factors ?? {}) as Rec;
  const heldSplit = heldValue(study.pending, SPLIT_CHANGE) as string | undefined;
  const splitShown = heldSplit ?? split.split;
  const setSplit = (value: string) => {
    if (value === split.split) return study.unstage(SPLIT_CHANGE);
    study.stage({
      id: SPLIT_CHANGE,
      label: value === "esmap_2019" ? "Running costs split as ESMAP 2019" : "Running costs as one factor (AMDA 2024)",
      page: "costs",
      keys: ["block8.opex_split"],
      value,
      apply: (p) => ({ assumptions: { ...((p.assumptions ?? {}) as Rec), "block8.opex_split": value } }),
    });
  };
  const eng = study.swapped ? "MicroGridsPy" : pageEngine(sz);
  const tile = (v: Value<unknown> | undefined) => ({ v, engine: eng });
  const assumptions = (
    <button className="link" onClick={() => go("settings", "assumptions")}>
      Sources and cost assumptions →
    </button>
  );
  const source = (
    <p className="note cost-source">
      <TagChip tag={val(heads, "capex_total")?.tag ?? null} source={sourceText(val(heads, "capex_total"))} /> Source: the equipment cost
      table used by this run. {assumptions}
    </p>
  );

  return (
    <>
      {mapControls}
      {head}
      {on("capital") && (
        <>
          <Headline
            tiles={
              <>
                <Tile label="Capital over the project" {...tile(val(heads, "capex_total"))} digits={0} />
                <Tile label="Capital per connection in year 5" {...tile(val(heads, "cost_per_connection"))} digits={0} />
                <Tile label="Lifetime cost per kWh sold" {...tile(val(heads, "levelised_cost_of_service"))} digits={3} />
              </>
            }
          />
          <p className="note">
            <Num v={val(heads, "capex_initial")} digits={0} /> at construction; <Num v={val(heads, "capex_per_kwp")} digits={0} /> per kWp
            of solar. Replacements are counted separately.
          </p>
          <CapitalBreakdown groups={groups} shares={shares} />
          {source}
        </>
      )}
      {on("against-benchmarks") && (
        <>
          <div className="cost-grid cost-benchmarks">
            {benchmarkGroups(bench).map((g) => (
              <CostBenchmark key={g.key} title={g.title} unit={g.unit} own={heads[g.headline]} rows={g.rows} />
            ))}
          </div>
          {bench.length === 0 && <p className="note">No published benchmark figures are stored with this run.</p>}
          <p className="note">
            AMDA is the Africa Minigrid Developers Association; ESMAP is the World Bank’s Energy Sector Management Assistance Program. Each
            publication keeps its own year and scope. These are reference figures, not targets or a ranking of this site.
            {" "}Dots are reported values; lines are published ranges. Percentage differences use the reported value, without adjusting its year or scope.
          </p>
          <Planned
            box={{
              id: "Costs.ranks",
              page: "costs",
              tabs: ["against-benchmarks"],
              milestone: "Local comparisons",
              text: "Cost per connection compared with the country's three administrative levels and the country as a whole. No local rank is shown: no reference set holds a cost per connection, neither the settlement atlas nor the 1 km cells.",
            }}
          />
        </>
      )}
      {on("running-costs") && (
        <>
          <Headline
            tiles={
              <>
                <Tile label="Per connection a month, year 5" {...tile(val(heads, "opex_per_customer_month"))} digits={2} />
                <Tile label="Including savings for replacements" {...tile(val(heads, "opex_per_customer_month_with_reserve"))} digits={2} />
                <Tile label="Replacement savings each year" {...tile(val(heads, "replacement_reserve_year"))} digits={0} />
              </>
            }
          />
          <div className="cost-grid">
            <Block title="The yearly bill">
              {opex.length > 0 ? (
                <LineChart
                  title="Running costs by year"
                  x={opex.map((_, i) => i)}
                  series={[{ label: "Running cost", values: opex, color: "--oi-blue" }]}
                  unit="USD/year"
                  yLabel="USD a year"
                  digits={0}
                />
              ) : (
                <p className="note">Yearly running costs are not available in this run.</p>
              )}
              <p className="note">Year 0 is construction. The yearly bill excludes replacement purchases, which have their own reserve.</p>
            </Block>
            <Block title="What makes up year 5">
              {Object.keys(parts).length > 0 ? (
                <BarChart
                  title="Year 5 shares beside the published split"
                  categories={["Staff", "Fuel", "Other upkeep"]}
                  series={[
                    {
                      label: "This run",
                      values: ["staff", "fuel", "other"].map((k) => {
                        const n = costNumber(parts, k);
                        return n === null ? null : n * 100;
                      }),
                      color: "--oi-blue",
                    },
                    {
                      label: "ESMAP 2019 reference",
                      values: ["staff", "fuel", "other"].map((k) => {
                        const n = costNumber(esmap, k);
                        return n === null ? null : n * 100;
                      }),
                      color: "--oi-orange",
                    },
                  ]}
                  unit="%"
                  vertical
                  yMax={100}
                  digits={1}
                />
              ) : (
                <p className="note">The year 5 breakdown is not available in this run.</p>
              )}
              <p className="note" title={readerText(String(split.esmap_2019_source ?? "Not yet sourced"))}>
                Source: ESMAP's 2019 mini-grid study, cited by AMDA 2024. Its rounded shares are shown as published.
              </p>
            </Block>
          </div>
          {Boolean(split.split) && (
            <>
              <label className="cost-choice">
                Running-cost assumption
                <select value={String(splitShown)} onChange={(e) => setSplit(e.target.value)}>
                  <option value="single">One factor, AMDA 2024</option>
                  <option value="esmap_2019">Staff and upkeep split, ESMAP 2019</option>
                </select>
                {heldSplit && <span className="note">Change held for the Run button. Figures still show the saved run.</span>}
              </label>
              <p className="note">
                In this run: staff factor {costNumber(factors, "staff") === null ? "not available" : fmt(costNumber(factors, "staff")!, 4)},
                other upkeep factor {costNumber(factors, "other") === null ? "not available" : fmt(costNumber(factors, "other")!, 4)}. Fuel
                follows the sized system; the factors apply to assumed rates. {assumptions}
              </p>
            </>
          )}
        </>
      )}
      {on("replacements-and-taxes") && (
        <>
          <div className="tiles">
            <Tile label="Replacement reserve each year" {...tile(val(heads, "replacement_reserve_year"))} digits={0} />
            <Tile label="VAT and duty in the capital bill" {...tile(val(groups, "taxes"))} digits={0} />
          </div>
          <div className="cost-grid cost-replacements">
            <Block title="When equipment is replaced">
              {repl.length > 0 ? (
                <div className="tw">
                  <table className="t">
                    <thead>
                      <tr>
                        <th className="n">Year</th>
                        <th>Component</th>
                        <th className="n">USD</th>
                        <th>Why</th>
                      </tr>
                    </thead>
                    <tbody>
                      {repl.map((r, i) => (
                        <tr key={i}>
                          <td className="n">{String(r.year)}</td>
                          <td>{String(r.component)}</td>
                          <td className="n">
                            {costNumber(r, "amount_usd") === null ? "Not available" : fmt(costNumber(r, "amount_usd")!, 0)}
                          </td>
                          <td className="note">{readerText(String(r.reason ?? "Not yet sourced"))}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="note">
                  {Array.isArray(b.replacements)
                    ? "No replacements are scheduled in this run."
                    : "The replacement schedule is not available in this run."}
                </p>
              )}
            </Block>
            <Block title="Tax rates and exemptions">
              <KV rows={Object.entries(taxes).map(([k, v]) => [TAX_LABELS[k] ?? k.replace(/_/g, " "), <Num v={val(v)} />])} />
              <p className="note">
                {usd(num(groups, "taxes"), 0)} of the capital bill is VAT and duty. Each rate's source is on its value. Full tax references
                and costing methods are in Assumptions.
              </p>
              {assumptions}
            </Block>
          </div>
        </>
      )}
      {on("in-full") && (
        <InFull>
          <AllOutputs title="Costs output in full" output="block8" data={b} />
        </InFull>
      )}
    </>
  );
}

/** Where the cost rates come from: every capital line with its quantity, unit cost, amount and
 * whether it is bought locally, and under it its group and the source of its unit cost. It is
 * Settings, Assumptions',
 * beside the figures it explains. */
export function CostTable({ study, go }: { study: PageProps["study"]; go: PageProps["go"] }) {
  const b = study.blocks.block8 as Rec | undefined;
  if (!b) return null;
  const lines = (at(b, "capex_lines") ?? []) as Rec[];
  const taxes = (at(b, "taxes") ?? {}) as Rec;
  const taxNotes = [
    ...new Set(
      Object.values(taxes)
        .map((v) => val(v)?.note ?? "")
        .filter(Boolean),
    ),
  ];
  if (!lines.length) return null;
  return (
    <Block title="Where the cost rates come from">
      {/* the table scrolls in its own box, so the part fits one screen */}
      <ScrollBox label="Where the cost rates come from">
        <div className="tw">
          <table className="t" data-testid="cost-table">
            <thead>
              <tr>
                <th>Line</th>
                <th className="n">Quantity</th>
                <th className="n">Unit cost</th>
                <th className="n">USD</th>
                <th>Bought</th>
              </tr>
            </thead>
            <tbody>
              {lines.flatMap((x) => {
                const uc = val(x, "unit_cost");
                const amt = val(x, "amount_usd");
                const src = [(uc?.sources ?? []).join(", "), uc?.note ?? ""].filter(Boolean).join(": ");
                // the short line: which row resolved the cost and what to check, the full note on hover
                const [first = "", ...more] = (uc?.note ?? "").split("; ");
                const why = [first.replace(/\s*\([^)]*\)\s*$/, ""), ...more.filter((m) => m !== String(x.item))].filter(Boolean).join("; ");
                return [
                  <tr key={String(x.line)} className="lead">
                    <td>{String(x.item)}</td>
                    <td className="n">
                      {fmt(Number(x.quantity))}
                      <div className="note">{String(x.unit ?? "")}</div>
                    </td>
                    <td className="n">
                      {fmt(Number(uc?.value ?? 0))}
                      {/* the tag after the unit, with a space */}
                      <div className="note">
                        {uc?.unit ?? ""} <TagChip tag={(uc?.tag ?? null) as Tag | null} source={sourceText(uc)} />
                      </div>
                    </td>
                    <td className="n" title={amt?.band ? `P10 ${fmt(amt.band.p10)} to P90 ${fmt(amt.band.p90)}` : undefined}>
                      {fmt(Number(amt?.value ?? 0))}
                    </td>
                    <td data-testid="bought">
                      {BOUGHT[String(x.bought ?? "n/a")] ?? String(x.bought ?? "–")}
                      {/* the user's flip of the line's flag */}
                      {x.bought_tag ? (
                        <>
                          {" "}
                          <TagChip tag={x.bought_tag as Tag} />
                        </>
                      ) : null}
                    </td>
                  </tr>,
                  <tr key={`${String(x.line)}s`} className="sub">
                    <td colSpan={5} className="note cliptd" title={src}>
                      <span className="clip">
                        {String(x.group).replace(/_/g, " ")} · {why || src}
                      </span>
                    </td>
                  </tr>,
                ];
              })}
            </tbody>
          </table>
        </div>
        {/* B1: a run that holds a hydro scheme prices it on the provisional whole-scheme curve, and
           says so under its lines */}
        {lines.some((x) => String(x.line).startsWith("hydro_")) && (
          <div className="note" data-testid="hydro-cost-caveat">
            {HYDRO_COST_CAVEAT}
          </div>
        )}
        <Block title="Costing methods and tax references">
          <p className="note">
            Each line shows its quantity, unit cost, amount, whether it is imported or bought locally, and its source. Imported hardware
            pays duty according to the catalogue's flag. Edit a unit rate in Assumptions, tagged measured for a supplier quote; the change
            is held for the Run button.
          </p>
          <p className="note">
            Capital is the supply and network quantities times their unit rates, taking a user rate first, then a country rate, a regional
            rate and the global fallback. The lower and upper cost bands come from triangular price ranges, correlated within each category.
          </p>
          <p className="note">
            Running costs cover staff, maintenance, fuel, collection and insurance. The per-site staff allowance scales with connections up
            to AMDA 2024's typical 209. Staff are paid their catalogue rates, never below the sector's minimum wage plus the employer's 4%
            social security (Mozambique's INSS table from April 2026), and are not scaled. A factor scales the other assumed rates,
            solved so a typical Eastern and Southern African site cost the published USD 26 per connection a year before staff were
            unscaled (figure 14, p. 46); Assumptions shows each such rate as applied. User rates, fuel and collection are not scaled.
            Replacements are covered by the separate reserve.
          </p>
          {Boolean(at(b, "opex_split", "sensitivity", "basis")) && (
            <p className="note">{readerText(String(at(b, "opex_split", "sensitivity", "basis")))}</p>
          )}
          {Boolean(at(b, "opex_split", "esmap_2019_source")) && (
            <p className="note">{readerText(String(at(b, "opex_split", "esmap_2019_source")))}</p>
          )}
          {taxNotes.map((note) => (
            <p key={note} className="note">
              {readerText(note)}
            </p>
          ))}
        </Block>
      </ScrollBox>
      <div className="row">
        <button className="link" onClick={() => go("business")}>
          what it means for the tariff →
        </button>
      </div>
    </Block>
  );
}
