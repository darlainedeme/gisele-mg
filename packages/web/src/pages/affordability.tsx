// The affordability lines on the business page: the headline's bound, 5% of the site's median
// household's consumption, with the tariffs the 20th and 80th percentile households could afford
// and the 90% take-up rule beside it, each with the smallest subsidy per connection at or below it.
// Its own module so a test can render it without the map.

import { fmt } from "../components/Num";
import { BusinessBlock as Block } from "./businessSections";
import { headlineFigure, perConnection } from "../grant";
import { num, pct, str, type Rec } from "./common";

const LINE: Record<string, string> = {
  consumption_p20: "the 20th percentile household's 5%",
  consumption_p50: "the median household's 5%",
  consumption_p80: "the 80th percentile household's 5%",
  take_up_90: "the 90% take-up rule",
};

function headlineLabel(affordable: Rec): string {
  return str(affordable, "basis") === "consumption"
    ? "the median household's 5%, the headline's bound"
    : "the 90% take-up rule, the headline's bound";
}

function found(row: Rec | undefined): [string, string] {
  if (!row) return ["with the range search", ""];
  const status = str(row, "status");
  if (status !== null && status !== "computed") return [status, ""];
  // the grant per connection, or on a row stored before it the tariff shortfall
  const s = headlineFigure(perConnection(row));
  const sh = num(row, "connection_share_p50");
  const t = num(row, "tariff_usd_kwh");
  const bound = num(row, "bound_usd_kwh");
  const where = t !== null && bound !== null && row.at_bound === false ? `, at USD ${t.toFixed(3)}` : "";
  return [s === null ? "–" : `USD ${fmt(s, 0)}${where}`, sh === null ? "" : pct(sh, 1)];
}

export function AffordabilityLines({
  affordable,
  lines,
  headline,
  searched,
}: {
  affordable: Rec | null;
  lines: Rec[];
  headline: Rec | null;
  searched: Rec[];
}) {
  const bound = num(affordable, "tariff_usd_kwh");
  if (!affordable || bound === null || !lines.length) return null;
  const byName = new Map(searched.map((x) => [String(x.name), x]));
  const cons = num(affordable, "consumption_usd_month");
  const rows: [string, number | null, [string, string]][] = [
    [headlineLabel(affordable), bound, found(headline ?? undefined)],
    ...lines.map((l): [string, number | null, [string, string]] => [
      LINE[String(l.name)] ?? String(l.name),
      num(l, "tariff_usd_kwh"),
      found(byName.get(String(l.name))),
    ]),
  ];
  return (
    <Block
      title="Who could afford it"
      how="The affordable tariff is the highest at which the Multi-Tier Framework's standard package, 365 kWh a year, costs no more than 5% of the site's median household's consumption (a placeholder share; the MTF sets it against income, PIP measures consumption). The 20th and 80th percentile households' tariffs and the 90% take-up rule are sensitivity lines: each shows the smallest subsidy per connection at or below it."
    >
      <div className="tw">
        <table className="t" data-testid="affordability-lines">
          <thead>
            <tr>
              <th>Line</th>
              <th className="n">tariff, USD/kWh</th>
              <th className="n">smallest grant per connection at or below it</th>
              <th className="n">share connecting</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, t, [subsidy, share]], i) => (
              <tr key={label} className={i === 0 ? undefined : "sub"}>
                <td>{label}</td>
                <td className="n">{t === null ? "–" : t.toFixed(3)}</td>
                <td className="n">{subsidy}</td>
                <td className="n">{share}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {cons !== null && (
        <p className="note">
          The site's median household consumes USD {fmt(cons, 2)} a month
          {str(affordable, "currency") && num(affordable, "consumption_lcu_month") !== null
            ? ` (${str(affordable, "currency")} ${fmt(num(affordable, "consumption_lcu_month") ?? 0, 0)})`
            : ""}
          ; the context page shows how that is estimated and how far the wealth index's error moves it.
        </p>
      )}
    </Block>
  );
}
