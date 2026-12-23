// Each page's answer on its default tab: one sentence in place of the narrative strip, written from
// the numbers the page already shows, nothing computed here but what both of its operands show on
// the same screen (a ratio is allowed when both numbers are on screen, computed in code, never
// typed). The three tiles beside it carry the tags; a sentence repeats a tile's number only where
// the sentence needs it.

import type { ReactNode } from "react";
import { fmt, fmtCount, fmtGrouped, fmtShare } from "./components/Num";
import { num, str, type Rec } from "./pages/common";
import type { LensRow } from "./pages/BusinessGrid";
import { usdLike, usdShort, type AllocationPolicy, type Ask, type Grant } from "./programme";
import type { BundleResult, ContextSheet, DemandResult, Lens, SiteCard, Tag, Twin } from "./types";

/** "a" or "an" before a word. */
export function article(word: string): string {
  return /^[aeiou]/i.test(word) ? "an" : "a";
}

/** Site: where the polygon is, what GHSL calls it, and the buildings the run starts from. */
export function siteAnswer(card: SiteCard, buildings: number | null): ReactNode {
  const where = [card.district.value, card.province.value].filter(Boolean).join(", ");
  const kind = card.entry_mode === "search" ? "outline" : "polygon";
  const cls = card.settlement_class.value ? ` that the built-up map reads as ${card.settlement_class.value}` : "";
  return (
    <>
      {card.name ?? "The site"} is a {fmt(card.area_km2.value ?? 0, 2)} km² {kind}
      {where ? ` in ${where}` : ""}
      {cls}, and every page after this one starts from{" "}
      {buildings === null ? "its buildings, which are being read now" : `its ${fmt(buildings, 0)} buildings`}.
    </>
  );
}

/** Context: whether the site reads as served, what a mini-grid would be there, and whether
 * the grid's distance is a number or a range. The lit share and both distances are the
 * tiles. */
export function contextAnswer(sheet: ContextSheet, name: string): ReactNode {
  const state = sheet.flags.find((f) => f.key === "already_electrified")?.state ?? "undetermined";
  const uncertain = sheet.flags.find((f) => f.key === "grid_location_uncertain")?.state === "yes";
  if (state === "yes" || state === "likely") {
    return (
      <>
        {name} reads as {state === "likely" ? "likely " : ""}already served, so a mini-grid here would be a densification or
        backup case, not first access.
      </>
    );
  }
  if (state !== "no") return <>{name} cannot be read from the desk as served or not yet served.</>;
  return (
    <>
      {name} reads as not yet served, so a mini-grid here would be first access,{" "}
      {uncertain
        ? "and the grid's distance is a range, since the predicted line (an estimate) is much nearer than the mapped one."
        : "and the grid's distance decides whether extension competes."}
    </>
  );
}

/** Community: how the buildings' classes were read, so how far to trust the split. The
 * buildings, households and people are the tiles. */
export function communityAnswer(twin: Twin): ReactNode {
  const tagged = Object.entries(twin.audit ?? {})
    .filter(([k]) => k.startsWith("tag:") || k.startsWith("tagged") || k.startsWith("rule:tag"))
    .reduce((a, [, v]) => a + Number(v), 0);
  return tagged ? (
    <>
      Tags classify {fmt(tagged)} {tagged === 1 ? "building" : "buildings"} and size, shape and position the rest, so the
      split below is a prior for the field survey, not a survey.
    </>
  ) : (
    <>Size, shape and position classify every building, so the split below is a prior for the field survey, not a survey.</>
  );
}

/** What a household pays upfront to connect, in words: the fee and its share of the house
 * wiring, which block 3 weighs together against each household's connection WTP. */
export function upfrontText(offer: DemandResult["offer"]): string {
  const fee = Number(offer.connection_fee_usd.value ?? 0);
  const wiring = Number(offer.wiring_household_usd?.value ?? 0);
  const upfront = Number(offer.effective_price_usd?.value ?? fee + wiring);
  if (!upfront) return "With nothing to pay upfront";
  if (fee && wiring) return `With USD ${fmt(upfront)} to pay upfront, a USD ${fmt(fee)} fee and USD ${fmt(wiring)} of wiring`;
  if (wiring) return `With USD ${fmt(upfront)} of wiring to pay upfront`;
  return `With USD ${fmt(upfront)} to connect`;
}

/** Demand: the share of households that connect at the offer, on what terms, and how the
 * households' and public buildings' peak grows. The connections, the use per connection and
 * the offer's tariff are the tiles. */
export function demandAnswer(d: DemandResult, r: BundleResult, mode: string): ReactNode {
  const share = Number(r.connection_share.value ?? 0);
  const years = r.by_year ?? [];
  const p1 = years[0]?.peak_kw?.p50;
  const n = Math.min(10, years.length);
  const pn = years[n - 1]?.peak_kw?.p50;
  // "Everyone connects from year N": every household is connected by the study's choice, not at the
  // offer, so the sentence says so; the notice above gives who would choose
  const every = r.everyone_connects?.from_year;
  return (
    <>
      {typeof every === "number" && every >= 1 ? (
        <>Every household is connected from year {every}, as this study asks</>
      ) : r.connection_override ? (
        <>{fmtShare(share)} of households are connected by this study's assumption</>
      ) : (
        <>
          {/* plain words for "the loop's first guess", no longer, so The day and the year keeps one
             screen; The offer's How says what adjusts it. The comment sits above the sentence:
             inside it, JSX dropped the space ("atthis"). */}
          {upfrontText(d.offer)}, {fmtShare(share)} of households connect at this offer
          {mode === "cost_reflective" ? ", a starting price" : ""}
        </>
      )}
      {typeof p1 === "number" && typeof pn === "number"
        ? `, and the households' and public buildings' peak climbs from ${fmt(p1)} kW in year 1 to ${fmt(pn)} kW by year ${n}.`
        : "."}
    </>
  );
}

// a tag's strength, strongest first: a count is as strong as the weakest row it counts
const STRENGTH: Tag[] = ["measured", "proxy", "default", "user", "reference"];

/** The weakest of the tags of the rows a count counts, or null for no rows. */
export function weakestTag(tags: (Tag | null | undefined)[]): Tag | null {
  const known = tags.filter((t): t is Tag => Boolean(t));
  if (!known.length) return null;
  return known.reduce((a, t) => (STRENGTH.indexOf(t) > STRENGTH.indexOf(a) ? t : a));
}

/** Productive use, Found here: what block 4 found on the ground against every productive
 * user the run counts by year 5. Both numbers are tiles. */
export function productiveAnswer(found: number, users: number | null): ReactNode {
  const what = found ? `Block 4 found ${fmt(found)} ${found === 1 ? "business" : "businesses"} on the ground here` : "Block 4 found no business on the ground here";
  return (
    <>
      {what}
      {users !== null ? `, among the ${fmt(users, 1)} productive users the run counts by year 5` : ""}, and Uptake and load
      has every one of them.
    </>
  );
}

/** Supply, Sizes: which engine sized the system and how, its renewable share and the cost of
 * a kWh generated. The sizes are the tiles; the share and the cost are tiles below them. */
export function supplyAnswer(b6: Rec, tariff: number | null): ReactNode {
  const ren = num(b6, "shares", "renewable");
  const lcoe = num(b6, "lcoe_usd_kwh");
  const losses = num(b6, "shares", "network_losses");
  const sun = ren !== null ? `${fmtShare(ren)} of the energy from the sun` : null;
  const cost = lcoe !== null ? `at USD ${fmt(lcoe, 3)} per kWh generated` : null;
  const energy = [sun, cost].filter(Boolean).join(" ");
  if (str(b6, "engine")?.startsWith("MicroGridsPy")) {
    return (
      <>
        MicroGridsPy sizes the system year by year at the verdict's tariff
        {tariff !== null ? ` of USD ${fmt(tariff, 3)} per kWh` : ""}
        {energy ? `, ${energy}` : ""}
        {losses ? ", the network's losses included" : ""}.
      </>
    );
  }
  if (str(b6, "resolution")?.startsWith("8,760")) {
    return (
      <>
        The preview solves the design year hour by hour{energy ? `, ${energy}` : ""}, and MicroGridsPy sizes it again at the
        verdict's tariff once the loop lands.
      </>
    );
  }
  return <>This preview sizes on representative days, on the meters' load before the network's losses{energy ? `, ${energy}` : ""}.</>;
}

/** Network, Design: how much cable reaches the P50 set, how low the voltage goes, and which
 * design won. The drops, the feeders and the meters are the tiles. */
export function networkAnswer(b7: Rec): ReactNode {
  const lv = num(b7, "lengths", "cable_total_m");
  const mv = num(b7, "lengths", "mv_route_m");
  const chosen = str(b7, "mv_option", "chosen");
  const vmin = num(b7, "electrical", "v_min_pu");
  const lifetime = str(b7, "choice", "chosen_on") === "lifetime cost";
  return (
    <>
      {fmt(lv ?? 0)} m of LV cable{chosen === "mv_lv" && mv ? ` and ${fmt(mv / 1000, 2)} km of MV line` : ""} reach the P50
      set's meters{vmin !== null ? `, the lowest voltage ${fmt(vmin, 3)} pu at the P50 load` : ""}, and{" "}
      {chosen === "mv_lv"
        ? `an MV backbone with pole transformers beat the LV-only design${lifetime ? " over its lifetime" : ""}.`
        : `LV from the power house was the cheaper design${lifetime ? " over its lifetime" : ""}.`}
    </>
  );
}

/** Costs, Capital: what it costs a connection a month to run, and that every unit cost is a
 * placeholder until a quote replaces it. The capital cost, the cost per connection and per
 * kWh sold are the tiles. */
export function costsAnswer(b8: Rec): ReactNode {
  const opex = num(b8, "headlines", "opex_per_customer_month");
  return (
    <>
      {opex !== null ? `Running it costs USD ${fmt(opex, 2)} per connection a month, and every` : "Every"} unit cost is a catalogue
      placeholder until a quote replaces it, each line of the cost table naming its source.
    </>
  );
}

const BUSINESS_TARIFF_NAME = {
  fixed_point: "cost-covering tariff",
  least_subsidy: "least-subsidy tariff",
  least_gap: "least-gap tariff",
};

export function businessAnswer(rows: LensRow[]): string | null {
  const first = rows.find((r) => r.lens === "planner") ?? rows[0];
  if (!first) return null;
  const investor = rows.find((r) => r.lens === "investor" && r !== first);
  const tariff = ({ point }: LensRow) =>
    point.kind === "none" || point.tariff === null
      ? "no cost-covering tariff was recorded"
      : `the ${BUSINESS_TARIFF_NAME[point.kind]} is USD ${fmt(point.tariff, 3)} per kWh`;
  const firstTariff = tariff(first);
  const investorTariff = investor ? tariff(investor) : null;
  if (investorTariff === firstTariff) return `On both lenses, ${firstTariff}.`;
  return `On the ${first.lens} lens, ${firstTariff}${investorTariff ? `, and on the investor lens, ${investorTariff}` : ""}.`;
}

export function businessTariffRelationship(row: LensRow, offer: number | null): string | null {
  const { tariff: affordable, subsidy: grant, beforeGrant } = row.affordable;
  const { kind, tariff } = row.point;
  if (offer === null || affordable === null || grant === null || beforeGrant || tariff === null || kind === "none") return null;

  const meaning = {
    fixed_point: "covers the cost of the system serving everyone who connects at that price",
    least_subsidy: "needs the smallest subsidy",
    least_gap: "comes closest to covering costs",
  }[kind];
  const support = grant === 0
    ? "so no grant is needed at the affordable tariff"
    : kind === "fixed_point"
      ? `and a grant of USD ${fmt(grant, 0)} per connection closes the gap at the affordable tariff`
      : `with a grant of USD ${fmt(grant, 0)} per connection recorded at the affordable tariff`;
  return `The study starts from the offer tariff of USD ${fmt(offer, 3)} per kWh, ` +
    `the households who connect can afford USD ${fmt(affordable, 3)} per kWh at the affordable tariff, ` +
    `and the ${BUSINESS_TARIFF_NAME[kind]} of USD ${fmt(tariff, 3)} per kWh ${meaning}, ${support}.`;
}

/** The gap between the two lenses, read from each lens's stored figures, the cost-covering tariff
 * the verdict shows and the grant per connection. None unless both lenses hold a cost-covering
 * tariff, their rates and their grants. */
export function costOfCapitalSentence(rows: LensRow[]): string | null {
  const planner = rows.find((r) => r.lens === "planner");
  const investor = rows.find((r) => r.lens === "investor");
  if (!planner || !investor) return null;
  const ok = (r: LensRow) =>
    r.point.kind === "fixed_point" && r.point.tariff !== null && r.rate !== null && r.affordable.subsidy !== null && !r.affordable.beforeGrant;
  if (!ok(planner) || !ok(investor)) return null;
  return (
    "The two lenses differ in the cost of capital, in taxes and in the operator's costs: the cost-covering tariff is " +
    `USD ${fmt(planner.point.tariff!, 2)} a kWh on the planner lens and USD ${fmt(investor.point.tariff!, 2)} on the investor's, ` +
    `and the grant per connection USD ${fmtGrouped(planner.affordable.subsidy!)} against ${fmtGrouped(investor.affordable.subsidy!)}.`
  );
}

/** The bankability route's split of the gap between the lenses (`lens_gap`): for the
 * grant per connection and the cost-covering tariff, each lens difference's Shapley part, its
 * share of the gap, and which parts drive it (`largest`) or work against it (`against`). */
export interface LensGapPart {
  id: string;
  label: string;
  share: number | null;
  against: boolean;
  minor: boolean;
}
export interface LensGapMeasure {
  status: string;
  gap?: number | null;
  parts?: LensGapPart[];
  largest?: string[];
  against?: string[];
  explained?: boolean;
  ends_match?: boolean;
}
export interface LensGap {
  status: string;
  factors?: { id: string; label: string; differs: boolean }[];
  grant_per_connection_usd?: LensGapMeasure;
  cost_covering_usd_kwh?: LensGapMeasure;
}

// each lens difference's short name, for a list (the route's labels are the long ones)
const LENS_SHORT: Record<string, string> = {
  rate: "the cost of capital",
  tax: "corporate tax",
  vat_duty: "VAT and duty",
  operating: "the operator's staff",
  collection: "how customers pay",
};
const shortName = (p: { id: string; label: string }) => LENS_SHORT[p.id] ?? p.label;
const sharePct = (s: number) => `${Math.round(Math.abs(s) * 100)}%`;
function listed(xs: string[]): string {
  if (xs.length < 2) return xs[0] ?? "";
  // an item that holds its own "and" or comma keeps the last one apart: "VAT and duty, and ..."
  const sep = /,| and /.test(xs[xs.length - 2]) ? ", and " : " and ";
  return `${xs.slice(0, -1).join(", ")}${sep}${xs[xs.length - 1]}`;
}
function usable(m: LensGapMeasure | undefined): m is LensGapMeasure & { gap: number; parts: LensGapPart[] } {
  return Boolean(m && m.status === "computed" && m.explained && m.ends_match && m.parts && typeof m.gap === "number" && m.gap !== 0);
}

/** The sentence with the shares: what the two lenses differ in, the cost-covering tariff on each
 * with each difference's share of that gap, and the grant per connection on each with the
 * differences that make one higher, all read from this run's split. Parts under 5% of a gap are
 * named only in the hover. Where the run has no split, or it does not add up to the gap, or its
 * ends do not give back the stored figures, the neutral sentence stays (`costOfCapitalSentence`). */
export function lensGapSentence(rows: LensRow[], gap: LensGap | null): { text: string; hover: string | null } | null {
  const neutral = costOfCapitalSentence(rows);
  if (!neutral) return null;
  const t = gap?.cost_covering_usd_kwh;
  const g = gap?.grant_per_connection_usd;
  if (!gap || gap.status !== "computed" || !usable(t) || !usable(g)) return { text: neutral, hover: null };
  const planner = rows.find((r) => r.lens === "planner")!;
  const investor = rows.find((r) => r.lens === "investor")!;
  const differs = new Set((gap.factors ?? []).filter((f) => f.differs).map((f) => f.id));
  const kinds = [
    differs.has("rate") && "the cost of capital",
    (differs.has("tax") || differs.has("vat_duty")) && "taxes",
    differs.has("operating") && "the operator's costs",
    differs.has("collection") && "how customers pay",
  ].filter((k): k is string => Boolean(k));
  const opener = kinds.length ? `The two lenses differ in ${listed(kinds.map((k, i) => (i ? `in ${k}` : k)))}. ` : "";
  // the tariff: each difference's share of the gap, the largest first
  const tMain = t.parts.filter((p) => !p.minor && p.share !== null);
  const tWith = tMain.filter((p) => !p.against).map((p, i) => (i ? `${sharePct(p.share!)} ${p.label}` : `about ${sharePct(p.share!)} of that gap is ${p.label}`));
  const tAgainst = tMain.filter((p) => p.against);
  const tariff =
    `The tariff that covers the costs is USD ${fmt(planner.point.tariff!, 2)} a kWh on the planner lens and USD ${fmt(investor.point.tariff!, 2)} on the investor's` +
    (tWith.length ? `; ${listed(tWith)}` : "") +
    (tAgainst.length
      ? `, while ${listed(tAgainst.map(shortName))} ${tAgainst.length === 1 ? "works" : "work"} the other way, by about ${listed(tAgainst.map((p) => sharePct(p.share!)))}`
      : "") +
    ".";
  // the grant: the differences that make one lens's higher, and any working the other way
  const higher = g.gap > 0 ? "investor's" : "planner's";
  const named = (ids: string[] | undefined) => (ids ?? []).map((id) => g.parts.find((p) => p.id === id)).filter((p): p is LensGapPart => Boolean(p));
  const drive = named(g.largest);
  const back = named(g.against);
  const backWords =
    back.length === 1 && back[0].id === "rate" && g.gap > 0
      ? ", while the lower discount rate alone would raise the planner's"
      : back.length
        ? `, while ${listed(back.map(shortName))} alone would work the other way`
        : "";
  const grant =
    `The grant per connection is USD ${fmtGrouped(planner.affordable.subsidy!)} against ${fmtGrouped(investor.affordable.subsidy!)}` +
    (drive.length ? `: ${listed(drive.map(shortName))} ${drive.length === 1 ? "makes" : "make"} the ${higher} higher${backWords}` : "") +
    ".";
  // the hover: how the shares are read, and the parts too small to name on the page
  // a part that rounds to nothing says so (corporate tax on the grant where the site makes a loss)
  const small = (p: LensGapPart, which: string) =>
    Math.round(Math.abs(p.share!) * 100) === 0 ? `${shortName(p)}, which adds nothing to the ${which}'s gap` : `${shortName(p)}, ${sharePct(p.share!)} of the ${which}'s gap`;
  const minor = [
    ...t.parts.filter((p) => p.minor && p.share !== null).map((p) => small(p, "tariff")),
    ...g.parts.filter((p) => p.minor && p.share !== null).map((p) => small(p, "grant")),
  ];
  const hover =
    "Each difference's share is its Shapley part of the gap: switching all of them turns the investor's figures into the planner's, and the parts add up to the gap." +
    (minor.length ? ` Under 5%, named here only: ${listed(minor)}.` : "");
  return { text: `${opener}${tariff} ${grant}`, hover };
}

/** Risks, the register: what the desk cannot settle. The high and medium counts and the IFC
 * category are the tiles. */
export function risksAnswer(rows: number, field: number, notAssessed: number): ReactNode {
  return (
    <>
      Of the register's {fmt(rows)} items, {fmt(field)} {field === 1 ? "is" : "are"} settled only in the field and {fmt(notAssessed)}{" "}
      cannot be assessed from the desk, so every level below is a desk reading the field visit confirms.
    </>
  );
}

/** Field plan: what comes first, and whether the interviews fit the days and the team.
 * The checks, the interviews and the budget are the tiles. */
export function fieldplanAnswer(prerequisites: number, fits: boolean, days: number, team: number): ReactNode {
  return (
    <>
      {fmt(prerequisites)} {prerequisites === 1 ? "prerequisite comes" : "prerequisites come"} first, whatever the numbers say,
      and the interviews {fits ? `fit in ${days} days` : `need more than ${days} days`} with a team of {team}.
    </>
  );
}

/** Portfolio, a batch: the one basis every site is read on. The sites done, the subsidy's
 * range and the reference grants are the tiles. */
export function portfolioAnswer(lens: Lens): ReactNode {
  return (
    <>
      Every site on one basis: its subsidy per connection at its own affordable tariff, in present value over the project's
      life, on the {lens === "planner" ? "planner's" : "investor's"} lens.
    </>
  );
}

/** Portfolio, Programme: what the ask buys along the batch's supply curve, planner lens. The
 * connections, the other way of paying and the sites under DARES's grant are the tiles. A funded
 * site that needs no subsidy is paid nothing, and its surplus is said beside what is paid: it
 * funds no other site. */
export function programmeAnswer(
  sites: number,
  funded: number,
  connections: number,
  ask: Ask,
  grant: Grant,
  left: number | null = null,
  allocationPolicy: AllocationPolicy = "prefix",
  surplusSites = 0,
  surplus = 0,
): ReactNode {
  const asked = ask.kind === "budget" ? usdShort(ask.usd) : `${fmtCount(ask.connections)} connections`;
  const how = grant === "need" ? "each site paid its need" : "one flat grant";
  const rest = left !== null && ask.kind === "budget" ? `, ${usdLike(left, ask.usd)} left` : "";
  const kept =
    surplusSites > 0
      ? ` ${surplusSites === 1 ? "One of them needs" : `${fmt(surplusSites)} of them need`} no subsidy and ${surplusSites === 1 ? "is" : "are"} paid nothing: ${surplusSites === 1 ? "its" : "their"} surplus of ${usdShort(surplus)} funds no other site.`
      : "";
  if (allocationPolicy === "exact" && ask.kind === "budget") {
    return (
      <>
        Public money, each site paid its need: {asked} funds {fmt(funded)} of {fmt(sites)} sites,
        maximising whole connections: {fmtCount(connections)}{rest}.{kept}
      </>
    );
  }
  return (
    <>
      Public money, {how}: {asked} takes {funded === sites ? `all ${fmt(sites)}` : `the ${fmt(funded)} cheapest of ${fmt(sites)}`} sites,
      all {fmtCount(connections)} of their connections{rest}.{kept}
    </>
  );
}
