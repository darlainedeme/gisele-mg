// The homesteads on the Demand and Network maps: the old grey split into what each building is, and
// "not connected" into its three reasons, each building's kind following its homestead's meter.

import { describe, expect, it } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import type { DemandBuilding, FC } from "../types";
import { OI, ProbabilityLegend, type RGB } from "./legends";
import { BASEMAP, FEEDER, MOST_FEEDERS, feederColour, feederSwatch, legendColours } from "./networkColours";
import {
  CUSTOMER,
  ChanceBands,
  KIND_ORDER,
  KindEntries,
  chanceBands,
  OTHER,
  REACH,
  ReachEntries,
  connectedNote,
  customerWords,
  customersOf,
  designOf,
  homeLine,
  indexHomes,
  kindCounts,
  kindOf,
  otherText,
  reachCounts,
  reachKind,
} from "./homesteads";

const square = (x: number): GeoJSON.Polygon => ({
  type: "Polygon",
  coordinates: [[[x, 0], [x + 1e-4, 0], [x + 1e-4, 1e-4], [x, 1e-4], [x, 0]]],
});

const b = (id: string, p: Record<string, unknown> = {}) => ({
  type: "Feature" as const,
  geometry: square(Number(id.replace(/\D/g, "")) * 2e-4),
  properties: { id, class: "residential", subtype: "house", homestead: "", meter: false, served: false, institution: "", institution_role: "", ...p },
});

// h1: three buildings, the meter on b1 (a home with a business); h2: two, the meter on b4;
// h3: one, its own meter, two households; h4: two the census calibration drops (no
// meter); a shop with block 4's loads, a lone outbuilding, a school (i1) and its store, a
// filling station (i2) that is no customer, h5: a served homestead, and a house the
// household rule gives no household
const buildings: FC = {
  type: "FeatureCollection",
  features: [
    b("b1", { homestead: "h1", meter: true }),
    b("b2", { homestead: "h1" }),
    b("b3", { homestead: "h1", class: "ancillary", subtype: "outbuilding" }),
    b("b4", { homestead: "h2", meter: true }),
    b("b5", { homestead: "h2" }),
    b("b6", { homestead: "h3", meter: true }),
    b("b7", { homestead: "h4" }),
    b("b8", { homestead: "h4" }),
    b("b9", { class: "commercial", subtype: "shop" }),
    b("b10", { class: "ancillary", subtype: "tiny" }),
    b("b11", { class: "ancillary", subtype: "institution", institution: "i1", institution_kind: "school", institution_role: "member" }),
    b("b12", { homestead: "h5", meter: true, served: true }),
    b("b13", { class: "public", subtype: "school", institution: "i1", institution_kind: "school", institution_role: "seed" }),
    b("b14", { class: "commercial", subtype: "shop", institution: "i2", institution_kind: "fuel", institution_role: "seed" }),
    b("b15"),
  ],
};

const row = (id: string, p: number, households = 1, customer_class = "residential"): DemandBuilding => ({
  id,
  customer_class,
  households,
  connection_probability: p,
  modal_level_w: null,
  kwh_day: 0.5,
  peak_kw: 0.1,
  section: 0,
});

const fc = (props: Record<string, unknown>[]): FC => ({
  type: "FeatureCollection",
  features: props.map((p) => ({ type: "Feature", geometry: { type: "Point", coordinates: [0, 0] }, properties: p })),
});

const homes = indexHomes(buildings);
const rows = [row("b1", 0.8), row("b4", 0.3), row("b6", 0.6, 2), row("b13", 1, 0, "public/school")];
const byRow = new Map(rows.map((r) => [r.id, r]));
const props = (id: string) => homes.byId.get(id) as Record<string, unknown>;
// block 4's loads: two on the shop, one on h1's home
const customers = customersOf(rows, { loads: [{ building_id: "b9" }, { building_id: "b9" }, { building_id: "b1" }, { building_id: null }] });
const sum = (r: Record<string, number>) => Object.values(r).reduce((a, v) => a + v, 0);

describe("the Demand map's one classification, the report's buildings map's too", () => {
  it("gives each building one kind: a household first, then an institution, a productive user, the rest", () => {
    const kinds = Object.fromEntries(buildings.features.map((f) => [f.properties.id, kindOf(f.properties, homes, customers)]));
    expect(kinds).toEqual({
      b1: "household", // a home with a business stays a household
      b2: "member",
      b3: "member", // an outbuilding of the homestead
      b4: "household",
      b5: "member",
      b6: "household",
      b7: "dropped",
      b8: "dropped",
      b9: "productive",
      b10: "not_home",
      b11: "institution_part",
      b12: "served",
      b13: "institution",
      b14: "not_home", // a filling station's seed that is no customer is what its class says
      b15: "rule",
    });
    expect(homes.members.get("h1")).toEqual(["b1", "b2", "b3"]);
    expect(homes.meter.get("h1")).toBe("b1");
  });

  it("counts every building once: the counts sum to the polygon's buildings", () => {
    const c = kindCounts(homes, customers);
    expect(c.n).toEqual({ household: 3, institution: 1, productive: 1, member: 3, not_home: 2, dropped: 2, institution_part: 1, served: 1, rule: 1 });
    expect(Object.keys(c.n)).toEqual(KIND_ORDER);
    expect(sum(c.n)).toBe(c.total);
    expect(c.total).toBe(buildings.features.length);
    expect(c.households).toBe(4); // h3's building holds two
    expect(c.classes).toEqual({ ancillary: 1, commercial: 1 });
  });

  it("says in the tooltip how many buildings, which holds the meter, and the chance", () => {
    expect(homeLine(props("b1"), homes)).toBe("A homestead of 3 buildings: the meter is in this building, the one nearest a road");
    expect(otherText(props("b2"), homes, byRow)).toContain("the meter is in its main building");
    expect(otherText(props("b2"), homes, byRow)).toContain("the household's chance of connecting 80%");
    expect(otherText(props("b10"), homes, byRow)).toBe("Not a home: ancillary/tiny");
    expect(homeLine(props("b6"), homes)).toBe(""); // a homestead of one building says nothing
  });

  it("puts every kind that occurs in the legend with its count, both figures for the households", () => {
    const c = kindCounts(homes, customers);
    const html = renderToStaticMarkup(
      <ProbabilityLegend>
        <KindEntries n={c.n} households={c.households} classes={c.classes} />
      </ProbabilityLegend>,
    );
    expect(html).not.toContain("not a household customer");
    expect(html).toContain(`${CUSTOMER.household.label} <span class="note">3 buildings, 4 households</span>`);
    expect(html).toContain(CUSTOMER.institution.label);
    expect(html).toContain(CUSTOMER.productive.label);
    expect(html).toContain(OTHER.member.label);
    expect(html).toContain("1 ancillary, 1 commercial");
    for (const k of ["dropped", "institution_part", "served", "rule"] as const) expect(html).toContain(OTHER[k].label);
    // the entries' counts, read back from the markup, sum to the polygon's buildings
    const notes = [...html.matchAll(/data-kind="([a-z_]+)"[\s\S]*?<span class="note">([^<]*)<\/span>/g)].map(([, k, note]) =>
      k === "not_home" ? 2 : Number(note.replace(/,/g, "").split(" ")[0]),
    );
    expect(notes.reduce((a, v) => a + v, 0)).toBe(buildings.features.length);
  });
});

describe("the Demand map's households in bands of their chance at the offer", () => {
  // b1 0.8 and b4 0.3 hold one household each, b6 0.6 holds two; the school is no household
  const bands = chanceBands(homes, customers, byRow);
  const plain = (html: string) => html.replace(/<[^>]+>/g, " ").replaceAll("&#x27;", "'").replace(/\s+/g, " ").trim();

  it("puts each household building in one band, a band's expected connections its households times their chance", () => {
    expect(bands.map((b) => [b.from, b.to, b.households, Number(b.expected.toFixed(6))])).toEqual([
      [0, 0.25, 0, 0],
      [0.25, 0.5, 1, 0.3],
      [0.5, 0.75, 2, 1.2],
      [0.75, 1, 1, 0.8],
    ]);
    // the same buildings the households entry counts
    expect(bands.reduce((s, b) => s + b.households, 0)).toBe(kindCounts(homes, customers).households);
  });

  it("puts a chance on a band's edge in the band above, a chance of 1 in the top band", () => {
    const edge = new Map([...byRow, ["b4", row("b4", 0.25)], ["b1", row("b1", 1)]]);
    const b = chanceBands(homes, customers, edge);
    expect(b.map((x) => x.households)).toEqual([0, 1, 2, 1]);
    expect(b[3].expected).toBe(1);
  });

  it("shows the bands as a table with their total, and the card's median draw beside it", () => {
    const rows = (html: string) => [...html.matchAll(/<tr[^>]*>(.*?)<\/tr>/g)].map((m) => plain(m[1]));
    const html = renderToStaticMarkup(<ChanceBands bands={bands} median={2} />);
    expect(rows(html)).toEqual([
      "Chance Households Expected to connect",
      "0 to 25% 0 0.0",
      "25% to 50% 1 0.3",
      "50% to 75% 2 1.2",
      "75% to 100% 1 0.8",
      "All 4 2.3",
    ]);
    expect(plain(html)).toContain("Connected households, 2 from year 3, is the run's median draw, not the sum of the chances, so the two differ a little.");
    // where the card counts something else, no line
    expect(renderToStaticMarkup(<ChanceBands bands={bands} median={null} />)).not.toContain("median draw");
  });

  it("sits under the households entry and leaves the legend's counts as they were", () => {
    const c = kindCounts(homes, customers);
    const html = renderToStaticMarkup(
      <ProbabilityLegend>
        <KindEntries n={c.n} households={c.households} classes={c.classes} bands={<ChanceBands bands={bands} median={2} />} />
      </ProbabilityLegend>,
    );
    expect(html.indexOf('data-testid="chance-bands"')).toBeGreaterThan(html.indexOf('data-kind="household"'));
    expect(html.indexOf('data-testid="chance-bands"')).toBeLessThan(html.indexOf('data-kind="institution"'));
    const notes = [...html.matchAll(/data-kind="([a-z_]+)"[\s\S]*?<span class="note">([^<]*)<\/span>/g)].map(([, k, note]) =>
      k === "not_home" ? 2 : Number(note.replace(/,/g, "").split(" ")[0]),
    );
    expect(notes.reduce((a, v) => a + v, 0)).toBe(buildings.features.length);
  });
});

describe("the Network map's three reasons a building is not connected", () => {
  // b1, the school and the shop have a drop; b4's household does not take up; b6 is over the cap
  const plan = designOf(fc([{ id: "b1" }, { id: "b9" }, { id: "b13" }]), fc([]), fc([{ id: "b6", cost_per_connection_usd: 1537 }]), rows);

  it("gives each building its homestead's status", () => {
    expect(reachKind(props("b1"), homes, plan)).toBe("connected");
    expect(reachKind(props("b2"), homes, plan)).toBe("member_connected");
    expect(reachKind(props("b3"), homes, plan)).toBe("member_connected");
    expect(reachKind(props("b4"), homes, plan)).toBe("not_taking_up");
    expect(reachKind(props("b5"), homes, plan)).toBe("not_taking_up");
    expect(reachKind(props("b6"), homes, plan)).toBe("beyond");
    expect(plan.beyond.get("b6")).toBe("over the connection cost cap, USD 1537 per connection");
    for (const id of ["b7", "b10", "b11", "b12", "b14", "b15"]) expect(reachKind(props(id), homes, plan)).toBeNull();
  });

  it("counts every building once in buildings, the households in each beside them", () => {
    const c = reachCounts(homes, plan);
    expect(c.n).toEqual({ connected: 3, member_connected: 2, not_taking_up: 2, beyond: 1 });
    expect(c.households).toBe(1); // b4's household, b5 drawn with it
    expect(c.leftOut).toBe(1);
    expect(c.other).toEqual({ member: 0, not_home: 2, dropped: 2, institution_part: 1, served: 1, rule: 1 });
    expect(sum(c.n) + sum(c.other)).toBe(c.total);
    expect(c.total).toBe(buildings.features.length);
    // the connected customers by what they are: b1's household, the shop and the school; connected,
    // not taking up and beyond add up to the Demand map's households
    expect(c.connected).toEqual({ buildings: 1, households: 1, others: { shop: 1, school: 1 } });
    expect(c.beyondHouseholds).toBe(2); // h3's building holds two
    expect(c.connected.households + c.households + c.beyondHouseholds).toBe(kindCounts(homes, customers).households);
    const html = renderToStaticMarkup(<ReachEntries counts={c} />);
    expect(html).toContain(`${REACH.connected.label} <span class="note">3 buildings: 1 household, 1 school, 1 shop</span>`);
    expect(html).toContain(REACH.member_connected.label);
    // no tariff in the legend: it is on the map's Drawn at chip
    expect(html).toContain("a household not connecting, its homestead&#x27;s other buildings with it");
    expect(html).not.toContain("USD");
    expect(html).toContain("2 buildings, 1 household</span>");
    expect(html).toContain(`${REACH.beyond.label.replace("'", "&#x27;")} <span class="note">1 building, 2 households</span>`);
  });

  it("says a connected customer's kind in words, and counts households a building holds", () => {
    expect(customerWords("shop", 3)).toBe("3 shops");
    expect(customerWords("health", 1)).toBe("1 health facility");
    expect(customerWords("kiosk", 2)).toBe("2 kiosks");
    const two = { ...reachCounts(homes, plan), connected: { buildings: 600, households: 610, others: { shop: 3, school: 1 } } };
    expect(connectedNote({ ...two, n: { ...two.n, connected: 604 } })).toBe("604 buildings: 600 buildings with 610 households, 3 shops, 1 school");
  });

  it("marks a building block 7 cannot reach, and its homestead with it", () => {
    const far = designOf(fc([]), fc([{ id: "b4", reason: "across water" }]), fc([]), rows);
    expect(reachKind(props("b4"), homes, far)).toBe("beyond");
    expect(reachKind(props("b5"), homes, far)).toBe("beyond");
    expect(far.beyond.get("b4")).toBe("beyond reach: across water");
    const c = reachCounts(homes, far);
    expect(c.n.beyond).toBe(2);
    expect(c.leftOut).toBe(1);
    expect(sum(c.n) + sum(c.other)).toBe(c.total);
  });

  it("gives each meaning its own colour on the four maps", () => {
    const fills = [
      ...Object.values(REACH).map((e) => e.fill.join()),
      ...Object.values(OTHER).map((e) => e.fill.join()),
      CUSTOMER.institution.fill.join(),
      CUSTOMER.productive.fill.join(),
    ];
    expect(new Set(fills).size).toBe(fills.length);
  });

  it("gives the feeders colours no other colour of the Network map is near", () => {
    expect(MOST_FEEDERS).toBe(6);
    expect(FEEDER.length).toBeGreaterThanOrEqual(MOST_FEEDERS);
    expect(new Set(FEEDER.map((c) => c.join())).size).toBe(FEEDER.length);
    // 20 or more in CIEDE2000 from every colour that can share the map, base map included
    for (const f of FEEDER)
      for (const [what, c] of Object.entries({ ...legendColours(), ...BASEMAP }))
        expect([f.join(), what, deltaE2000(f, c) >= 20]).toEqual([f.join(), what, true]);
    // 15 or more from each other: one meaning, the colour only tells neighbours apart
    FEEDER.forEach((a, i) => FEEDER.slice(i + 1).forEach((b) => expect(deltaE2000(a, b)).toBeGreaterThanOrEqual(15)));
    expect(deltaE2000(OI.ink, [0, 80, 168])).toBeCloseTo(31.5878, 3);
    expect(deltaE2000(FEEDER[0], FEEDER[1])).toBeCloseTo(29.4057, 3);
    expect(deltaE2000([184, 48, 248], OI.purple)).toBeCloseTo(22.3869, 3);
  });

  it("shows the feeders the map draws in the legend, and takes the colours again past six", () => {
    expect(feederSwatch([0])).toBe("rgb(64,24,248)");
    const five = feederSwatch([0, 1, 2, 3, 4, 4, 0]);
    expect(five.startsWith("linear-gradient(90deg, rgb(64,24,248) 0.00% 20.00%, rgb(0,128,200) 20.00% 40.00%")).toBe(true);
    expect(five.endsWith("rgb(0,80,168) 80.00% 100.00%)")).toBe(true);
    expect(feederColour(6)).toEqual(FEEDER[0]);
  });
});

function deltaE2000(c1: RGB, c2: RGB): number {
  const lab = (c: RGB) => {
    const [r, g, b] = c.map((v) => {
      const x = v / 255;
      return x <= 0.04045 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
    });
    const [fx, fy, fz] = [
      (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047,
      0.2126 * r + 0.7152 * g + 0.0722 * b,
      (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883,
    ].map((t) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116));
    return [116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)];
  };
  const rad = Math.PI / 180;
  const [L1, a1, b1] = lab(c1);
  const [L2, a2, b2] = lab(c2);
  const Cb = (Math.hypot(a1, b1) + Math.hypot(a2, b2)) / 2;
  const G = 0.5 * (1 - Math.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)));
  const [a1p, a2p] = [(1 + G) * a1, (1 + G) * a2];
  const [C1p, C2p] = [Math.hypot(a1p, b1), Math.hypot(a2p, b2)];
  const h = (b: number, a: number) => ((Math.atan2(b, a) / rad) % 360 + 360) % 360;
  const [h1p, h2p] = [h(b1, a1p), h(b2, a2p)];
  let dh = h2p - h1p;
  if (C1p * C2p === 0) dh = 0;
  else if (dh > 180) dh -= 360;
  else if (dh < -180) dh += 360;
  const dHp = 2 * Math.sqrt(C1p * C2p) * Math.sin((dh / 2) * rad);
  const Lbp = (L1 + L2) / 2;
  const Cbp = (C1p + C2p) / 2;
  const hbp =
    C1p * C2p === 0 ? h1p + h2p : Math.abs(h1p - h2p) <= 180 ? (h1p + h2p) / 2 : h1p + h2p < 360 ? (h1p + h2p + 360) / 2 : (h1p + h2p - 360) / 2;
  const T =
    1 - 0.17 * Math.cos((hbp - 30) * rad) + 0.24 * Math.cos(2 * hbp * rad) + 0.32 * Math.cos((3 * hbp + 6) * rad) - 0.2 * Math.cos((4 * hbp - 63) * rad);
  const dth = 30 * Math.exp(-(((hbp - 275) / 25) ** 2));
  const Rc = 2 * Math.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7));
  const Sl = 1 + (0.015 * (Lbp - 50) ** 2) / Math.sqrt(20 + (Lbp - 50) ** 2);
  const Sc = 1 + 0.045 * Cbp;
  const Sh = 1 + 0.015 * Cbp * T;
  const Rt = -Math.sin(2 * dth * rad) * Rc;
  const [dL, dC, dH] = [(L2 - L1) / Sl, (C2p - C1p) / Sc, dHp / Sh];
  return Math.sqrt(dL ** 2 + dC ** 2 + dH ** 2 + Rt * dC * dH);
}
