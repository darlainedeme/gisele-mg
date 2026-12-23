// The buildings of each homestead on the Demand and Network maps: which building holds the
// homestead's meter, what each building is, and why a building is not connected. Block 2 meters
// each homestead once, on its building nearest a road, so the homestead's other buildings are never
// customers of their own. Every building falls in exactly one legend entry, and the entries' counts
// sum to the polygon's buildings. The report's two maps use the same classification, words and
// colours (`gisele.api.report_figs`).

import type { CSSProperties, ReactNode } from "react";
import { fmt, fmtShare } from "../components/Num";
import type { DemandBuilding, FC } from "../types";
import { OI, hex, ramp, type RGB } from "./legends";

type Props = Record<string, unknown>;
export type RGBA = [number, number, number, number];

export interface Homes {
  byId: Map<string, Props>; // each building's properties
  members: Map<string, string[]>; // each homestead's buildings here
  meter: Map<string, string>; // the building that holds each homestead's meter
}

export const homeOf = (p: Props | undefined): string => String(p?.homestead ?? "");

export function indexHomes(buildings: FC | undefined): Homes {
  const byId = new Map<string, Props>();
  const members = new Map<string, string[]>();
  const meter = new Map<string, string>();
  for (const f of buildings?.features ?? []) {
    const p = f.properties;
    const id = String(p.id);
    byId.set(id, p);
    const h = homeOf(p);
    if (!h) continue;
    const m = members.get(h);
    if (m) m.push(id);
    else members.set(h, [id]);
    if (p.meter) meter.set(h, id);
  }
  return { byId, members, meter };
}

// ------------------------------------------------------------------ what a building is

/** What a building is that is no customer. The first two are the split of the old grey; the others
 * show only where they occur. */
export type Other = "member" | "not_home" | "dropped" | "institution_part" | "served" | "rule";

/** What a building is, one classification for the Demand map and the report's buildings map: a
 * household customer first (a home with a business stays one), then an institution (a public
 * building), then a productive user that holds no household (a building block 4's loads sit on),
 * then the kinds that are no customer. */
export type Kind = "household" | "institution" | "productive" | Other;

export const OTHER_ORDER: Other[] = ["member", "not_home", "dropped", "institution_part", "served", "rule"];
export const KIND_ORDER: Kind[] = ["household", "institution", "productive", ...OTHER_ORDER];

// one colour per meaning on all four maps, the report's the same; the households take the chance of
// connecting's ramp, sand to blue
export const OTHER: Record<Other, { label: string; fill: RGB; line?: RGBA }> = {
  member: { label: "another building of a homestead (the meter is in its main building)", fill: [230, 220, 205] },
  not_home: { label: "not a home", fill: [150, 150, 150] },
  dropped: {
    label: "a homestead the census calibration leaves without a household",
    fill: [255, 255, 255],
    line: [110, 110, 110, 220],
  },
  institution_part: { label: "another building of an institution (its meter is at the main building)", fill: [230, 200, 218] },
  served: { label: "already served, left out of the customers", fill: [190, 225, 205] },
  rule: { label: "a residential building the household rule gives no household", fill: [205, 205, 225] },
};

export const CUSTOMER: Record<"household" | "institution" | "productive", { label: string; fill: RGB }> = {
  household: { label: "households, by their chance of connecting", fill: OI.sand },
  institution: { label: "an institution (a public building)", fill: OI.purple },
  productive: { label: "a productive user that holds no household", fill: OI.orange },
};

export interface Customers {
  households: Map<string, number>; // block 3's household customers, with their households
  institutions: Set<string>; // block 3's public customers
  productive: Set<string>; // the buildings block 4's loads sit on
}

export function customersOf(rows: DemandBuilding[], block4: unknown): Customers {
  const loads = ((block4 as Props | undefined)?.loads ?? []) as Props[];
  return {
    households: new Map(rows.filter((r) => r.customer_class === "residential").map((r) => [r.id, r.households])),
    institutions: new Set(rows.filter((r) => r.customer_class.startsWith("public")).map((r) => r.id)),
    productive: new Set(loads.map((l) => String(l.building_id ?? "")).filter((id) => id)),
  };
}

export function otherKind(p: Props, h: Homes): Other {
  const id = String(p.id);
  if (p.served) return "served";
  const hid = homeOf(p);
  if (hid && h.meter.get(hid) !== id) return h.meter.has(hid) ? "member" : "dropped";
  // an institution's seed is its customer; one that is no customer is what its class says
  if (String(p.institution ?? "") && p.institution_role !== "seed") return "institution_part";
  return String(p.class) === "residential" ? "rule" : "not_home";
}

export function kindOf(p: Props, h: Homes, c: Customers): Kind {
  const id = String(p.id);
  if (c.households.has(id)) return "household";
  if (c.institutions.has(id)) return "institution";
  if (c.productive.has(id)) return "productive";
  return otherKind(p, h);
}

const zero = <K extends string>(keys: K[]) => Object.fromEntries(keys.map((k) => [k, 0])) as Record<K, number>;

/** Every building's kind counted, the households the household buildings hold, the
 * classes of those that are not a home, and the polygon's buildings: the counts sum to it. */
export function kindCounts(
  h: Homes,
  c: Customers,
): { n: Record<Kind, number>; households: number; classes: Record<string, number>; total: number } {
  const n = zero(KIND_ORDER);
  const classes: Record<string, number> = {};
  let households = 0;
  for (const p of h.byId.values()) {
    const k = kindOf(p, h, c);
    n[k] += 1;
    if (k === "household") households += c.households.get(String(p.id)) ?? 0;
    if (k === "not_home") classes[String(p.class)] = (classes[String(p.class)] ?? 0) + 1;
  }
  return { n, households, classes, total: h.byId.size };
}

/** "1 building", "952 buildings". */
export const many = (n: number, word: string) => `${fmt(n)} ${word}${n === 1 ? "" : "s"}`;

/** "3 commercial, 2 ancillary": the classes of the buildings that are not a home. */
export function classText(classes: Record<string, number>): string {
  return Object.entries(classes)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([k, v]) => `${fmt(v)} ${k}`)
    .join(", ");
}

// ------------------------------------------------------------------ not connected

/** A building on the Network map: connected (a service drop in the design), or why not.
 * A homestead's buildings share its household's status, and its other buildings have an
 * entry of their own once the household is connected. */
export type Reach = "connected" | "member_connected" | "not_taking_up" | "beyond";

export const REACH_ORDER: Reach[] = ["connected", "member_connected", "not_taking_up", "beyond"];

export const REACH: Record<Reach, { label: string; fill: RGB }> = {
  connected: { label: "connected, a service drop in the design", fill: [70, 62, 56] },
  // a lighter connected, far enough from "not a home"'s grey to tell apart
  member_connected: { label: "another building of a connected homestead", fill: [120, 105, 95] },
  not_taking_up: {
    label: "a household not connecting, its homestead's other buildings with it",
    fill: [240, 228, 66],
  },
  beyond: {
    label: "a building beyond reach or over the connection cost cap, its homestead's other buildings with it",
    fill: OI.vermillion,
  },
};

export interface Design {
  drops: Set<string>; // the buildings with a service drop (block 7's P50 set)
  beyond: Map<string, string>; // the buildings block 7 leaves out, with why
  households: Map<string, number>; // block 3's household customers, with their households
}

export function designOf(drops: FC | undefined, unreachable: FC | undefined, capped: FC | undefined, rows: DemandBuilding[]): Design {
  const ids = (fc: FC | undefined) => (fc?.features ?? []).map((f) => f.properties);
  const beyond = new Map<string, string>();
  ids(unreachable).forEach((p) => beyond.set(String(p.id), `beyond reach${p.reason ? `: ${String(p.reason)}` : ""}`));
  ids(capped).forEach((p) =>
    beyond.set(
      String(p.id),
      `over the connection cost cap${typeof p.cost_per_connection_usd === "number" ? `, USD ${fmt(p.cost_per_connection_usd)} per connection` : ""}`,
    ),
  );
  return {
    drops: new Set(ids(drops).map((p) => String(p.id))),
    beyond,
    households: new Map(rows.filter((r) => r.customer_class === "residential").map((r) => [r.id, r.households])),
  };
}

/** A building's place in the design; null for a building that is no customer at all
 * (then `otherKind` says what it is). */
export function reachKind(p: Props, h: Homes, d: Design): Reach | null {
  const id = String(p.id);
  if (d.drops.has(id)) return "connected";
  if (d.beyond.has(id)) return "beyond";
  if (d.households.has(id)) return "not_taking_up";
  const hid = homeOf(p);
  const m = hid ? h.meter.get(hid) : undefined;
  if (!m || m === id || p.served) return null;
  if (d.drops.has(m)) return "member_connected";
  if (d.beyond.has(m)) return "beyond";
  return d.households.has(m) ? "not_taking_up" : null;
}

/** A connected customer that holds no household, by its kind: an institution's kind (a
 * school), else its subtype (a shop). */
export const CUSTOMER_WORDS: Record<string, [string, string]> = {
  school: ["school", "schools"],
  health: ["health facility", "health facilities"],
  religious: ["place of worship", "places of worship"],
  admin: ["office", "offices"],
  market: ["market", "markets"],
  shop: ["shop", "shops"],
  workshop: ["workshop", "workshops"],
  entertainment: ["venue", "venues"],
  mill: ["mill", "mills"],
  industrial: ["industrial building", "industrial buildings"],
  fuel: ["filling station", "filling stations"],
  warehouse: ["warehouse", "warehouses"],
};

export const customerKind = (p: Props): string => String(p.institution_kind || p.subtype || "other");

export function customerWords(kind: string, n: number): string {
  const [one, more] = CUSTOMER_WORDS[kind] ?? [kind, `${kind}s`];
  return `${fmt(n)} ${n === 1 ? one : more}`;
}

export interface ReachCounts {
  n: Record<Reach, number>; // the buildings each entry paints
  households: number; // the households not taking up
  leftOut: number; // the buildings block 7 itself leaves out
  beyondHouseholds: number; // the households beyond reach or over the cap
  connected: { buildings: number; households: number; others: Record<string, number> };
  other: Record<Other, number>;
  classes: Record<string, number>;
  total: number;
}

/** The Network legend's counts. Every entry counts the buildings it paints, so they sum
 * to the polygon's buildings; beside them the households in each (connected, not taking
 * up and beyond add up to the Demand map's households), the connected customers that hold
 * no household by their kind, and the buildings block 7 itself leaves out. */
export function reachCounts(h: Homes, d: Design): ReachCounts {
  const n = zero(REACH_ORDER);
  const other = zero(OTHER_ORDER);
  const classes: Record<string, number> = {};
  const connected = { buildings: 0, households: 0, others: {} as Record<string, number> };
  let households = 0;
  let beyondHouseholds = 0;
  let leftOut = 0;
  for (const [id, p] of h.byId) {
    const k = reachKind(p, h, d);
    if (k === null) {
      const o = otherKind(p, h);
      other[o] += 1;
      if (o === "not_home") classes[String(p.class)] = (classes[String(p.class)] ?? 0) + 1;
      continue;
    }
    n[k] += 1;
    const hh = d.households.get(id);
    if (k === "connected") {
      if (hh !== undefined) {
        connected.buildings += 1;
        connected.households += hh;
      } else {
        const kind = customerKind(p);
        connected.others[kind] = (connected.others[kind] ?? 0) + 1;
      }
    }
    if (k === "not_taking_up") households += hh ?? 0;
    if (k === "beyond") {
      beyondHouseholds += hh ?? 0;
      if (d.beyond.has(id)) leftOut += 1;
    }
  }
  return { n, households, leftOut, beyondHouseholds, connected, other, classes, total: h.byId.size };
}

/** "606 buildings: 602 households, 3 shops, 1 school". */
export function connectedNote(c: ReachCounts): string {
  const parts: string[] = [];
  const { buildings, households, others } = c.connected;
  if (buildings > 0)
    parts.push(buildings === households ? many(households, "household") : `${many(buildings, "building")} with ${many(households, "household")}`);
  Object.entries(others)
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .forEach(([k, v]) => parts.push(customerWords(k, v)));
  return `${many(c.n.connected, "building")}${parts.length ? `: ${parts.join(", ")}` : ""}`;
}

// ------------------------------------------------------------------ the hover

/** The homestead's line for a tooltip: its buildings and which one holds the meter. */
export function homeLine(p: Props, h: Homes): string {
  const hid = homeOf(p);
  const n = hid ? (h.members.get(hid)?.length ?? 1) : 1;
  if (!hid || n < 2) return "";
  const m = h.meter.get(hid);
  const where =
    m === String(p.id)
      ? "the meter is in this building, the one nearest a road"
      : m
        ? "the meter is in its main building, the one nearest a road (outlined)"
        : "no meter: the census calibration leaves it without a household";
  return `A homestead of ${n} buildings: ${where}`;
}

/** The tooltip of a building that is no customer, on either map. */
export function otherText(p: Props, h: Homes, rows: Map<string, DemandBuilding>): string {
  const k = otherKind(p, h);
  const cls = `${String(p.class)}/${String(p.subtype)}`;
  const m = h.meter.get(homeOf(p));
  const row = m ? rows.get(m) : undefined;
  switch (k) {
    case "member":
      return `${homeLine(p, h)} · this is another of its buildings (${cls})${row ? ` · the household's chance of connecting ${fmtShare(row.connection_probability)}` : ""}`;
    case "dropped":
      return `${homeLine(p, h) || "A homestead the census calibration leaves without a household"} (${cls})`;
    case "institution_part":
      return `Part of the ${String(p.institution_kind || "institution")} compound, one customer metered at its main building (${cls})`;
    case "served":
      return `Already served, so left out of the customers by the served rule (${cls})`;
    case "rule":
      return `Residential, with no household under the household rule chosen (${cls})`;
    default:
      return `Not a home: ${cls}`;
  }
}

/** The tooltip of an institution or a productive user on the Demand map. */
export function customerText(k: "institution" | "productive", p: Props, row: DemandBuilding | undefined): string {
  const cls = `${String(p.class)}/${String(p.subtype)}`;
  return k === "institution"
    ? `An institution, a public building (${cls})${row ? ` · ${fmt(row.kwh_day)} kWh/day as a public facility` : ""}`
    : `A productive user that holds no household (${cls}): block 4 connects its loads whole`;
}

/** A homestead's buildings drawn together on hover: each outlined, the meter's thicker. */
export function hoverLine(p: Props, hover: string | null, h: Homes): { color: RGBA; width: number } | null {
  const hid = homeOf(p);
  if (!hover || hid !== hover) return null;
  return { color: [...OI.ink, 255] as RGBA, width: h.meter.get(hid) === String(p.id) ? 3.5 : 2 };
}

// ------------------------------------------------------------------ the legends

const swatch = (fill: RGB, line?: RGBA): CSSProperties => ({
  background: hex(fill),
  ...(line ? { border: `1px solid rgba(${line[0]},${line[1]},${line[2]},${line[3] / 255})` } : {}),
});

/** The switch for the homestead outlines, on by default, in the map's legend. */
export function OutlineSwitch({ on, set }: { on: boolean; set: (b: boolean) => void }) {
  return (
    <label className="item" style={{ cursor: "pointer" }}>
      <input type="checkbox" checked={on} onChange={(e) => set(e.target.checked)} aria-label="homestead outlines" />
      <i className="swatch" style={{ background: "transparent", border: `2px solid ${hex(OI.green)}` }} />
      homestead outlines
    </label>
  );
}

function Entry({ k, label, fill, line, note }: { k: string; label: string; fill: RGB; line?: RGBA; note: string }) {
  return (
    <div className="item" data-kind={k}>
      <i className="swatch" style={swatch(fill, line)} />
      <span>
        {label} <span className="note">{note}</span>
      </span>
    </div>
  );
}

/** The kinds that are no customer, with their counts: The two always, the others where they occur. */
export function OtherEntries({ n, classes, always = ["member", "not_home"] }: { n: Record<Other, number>; classes: Record<string, number>; always?: Other[] }) {
  return (
    <>
      {OTHER_ORDER.filter((k) => always.includes(k) || n[k] > 0).map((k) => (
        <Entry
          key={k}
          k={k}
          label={OTHER[k].label}
          fill={OTHER[k].fill}
          line={OTHER[k].line}
          note={k === "not_home" && n[k] > 0 ? classText(classes) : fmt(n[k])}
        />
      ))}
    </>
  );
}

/** The Demand map's buildings under the chance of connecting: the households, the
 * institutions and productive users where there are some, then the kinds that are no
 * customer. Each building in exactly one entry, the households beside their buildings. */
export function KindEntries({
  n,
  households,
  classes,
  bands,
}: {
  n: Record<Kind, number>;
  households: number;
  classes: Record<string, number>;
  bands?: ReactNode;
}) {
  return (
    <>
      <div className="item" data-kind="household">
        <i className="swatch" style={{ background: `linear-gradient(90deg, ${hex(ramp(0))}, ${hex(ramp(1))})` }} />
        <span>
          {CUSTOMER.household.label} <span className="note">{`${many(n.household, "building")}, ${many(households, "household")}`}</span>
        </span>
      </div>
      {bands}
      {(["institution", "productive"] as const)
        .filter((k) => n[k] > 0)
        .map((k) => (
          <Entry key={k} k={k} label={CUSTOMER[k].label} fill={CUSTOMER[k].fill} note={fmt(n[k])} />
        ))}
      <OtherEntries n={n} classes={classes} />
    </>
  );
}

// ------------------------------------------------------------------ bands of chance

/** The household buildings in one band of their chance of connecting at the offer: the
 * households they hold and the connections those are expected to give, each household
 * connecting with its building's chance. */
export interface ChanceBand {
  from: number;
  to: number;
  households: number;
  expected: number;
}

/** The same buildings the map colours by chance, so the bands' households sum to the households
 * entry's. Read from the run: nothing is drawn or estimated here. */
export function chanceBands(h: Homes, c: Customers, rows: Map<string, DemandBuilding>): ChanceBand[] {
  const out: ChanceBand[] = [0, 1, 2, 3].map((i) => ({ from: i / 4, to: (i + 1) / 4, households: 0, expected: 0 }));
  for (const p of h.byId.values()) {
    if (kindOf(p, h, c) !== "household") continue;
    const id = String(p.id);
    const row = rows.get(id);
    if (!row) continue;
    const n = c.households.get(id) ?? 0;
    const q = Math.min(Math.max(row.connection_probability, 0), 1);
    const band = out[Math.min(Math.floor(q * 4), 3)];
    band.households += n;
    band.expected += n * q;
  }
  return out;
}

const pct = (x: number) => `${Math.round(x * 100)}%`;

/** The bands as a small table under the households entry, then one line setting their total
 * (the sum of the chances) beside the connected households the Demand card gives, the run's
 * median draw, and why the two differ. `median` is null where the card counts something else
 * (everyone connects, or a set connection share), and the line is left out. */
export function ChanceBands({ bands, median }: { bands: ChanceBand[]; median: number | null }) {
  const households = bands.reduce((s, b) => s + b.households, 0);
  const expected = bands.reduce((s, b) => s + b.expected, 0);
  return (
    <div className="chance-bands" data-testid="chance-bands">
      <table>
        <thead>
          <tr>
            <th>Chance</th>
            <th>Households</th>
            <th>Expected to connect</th>
          </tr>
        </thead>
        <tbody>
          {bands.map((b) => (
            <tr key={b.from}>
              <td>
                <i className="swatch" style={{ background: hex(ramp((b.from + b.to) / 2)) }} />
                {b.from === 0 ? `0 to ${pct(b.to)}` : `${pct(b.from)} to ${pct(b.to)}`}
              </td>
              <td>{fmt(b.households, 0)}</td>
              <td>{b.expected.toFixed(1)}</td>
            </tr>
          ))}
          <tr className="all">
            <td>All</td>
            <td>{fmt(households, 0)}</td>
            <td>{expected.toFixed(1)}</td>
          </tr>
        </tbody>
      </table>
      {median !== null && (
        <div className="note" data-testid="chance-bands-median">
          {`Connected households, ${fmt(median, 0)} from year 3, is the run's median draw, not the sum of the chances, so the two differ a little.`}
        </div>
      )}
    </div>
  );
}

/** The Network map's buildings: connected, and the three reasons a building is not, each
 * counted in buildings, with the households in each, the connected customers that hold no
 * household by their kind, and the buildings block 7 itself leaves out. */
export function ReachEntries({ counts }: { counts: ReachCounts }) {
  const { n } = counts;
  const note = (k: Reach) => {
    if (k === "connected") return connectedNote(counts);
    if (k === "not_taking_up") return `${many(n[k], "building")}, ${many(counts.households, "household")}`;
    if (k === "beyond")
      return [
        many(n[k], "building"),
        ...(counts.beyondHouseholds > 0 ? [many(counts.beyondHouseholds, "household")] : []),
        ...(counts.leftOut !== n[k] ? [`${fmt(counts.leftOut)} left out by block 7`] : []),
      ].join(", ");
    return many(n[k], "building");
  };
  return (
    <>
      {REACH_ORDER.map((k) => (
        <Entry key={k} k={k} label={REACH[k].label} fill={REACH[k].fill} note={note(k)} />
      ))}
    </>
  );
}
