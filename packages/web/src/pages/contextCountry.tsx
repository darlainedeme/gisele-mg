// Context, Country and region: a snapshot of the country and the province before the community. Its
// figures come from the country table, through block 1's rows: the grid's price and the mini-grid
// rules from the table's columns, and the access rates, the population and the regulator from its
// snapshot rows. Each snapshot figure shows its denominator, its series and year, and a link to its
// source; a province's figure sits beside the country's on the same series, since the series differ
// in what they count (the snapshot's notes). A figure with no row reads "not yet sourced". The rest
// of the country's rules of the game have a sub-page of their own, Policy and regulation, right
// after it, their tag stated once.

import type { ReactNode } from "react";
import { TagChip, fmtValue } from "../components/Num";
import { PriceDate, priceKey, usePriceDateText } from "../components/PriceDate";
import { lookup } from "../lexicon";
import { referenceFigures, type ReferenceFigure } from "../content/countryFigures";

const UNKNOWN_DATE = "date unknown";
import { Block } from "../components/ui";
import { COUNTRY } from "./PortfolioBatch";
import type { ContextSheet, Indicator, SiteCard, Tag } from "../types";

export const NOT_SOURCED = "not yet sourced";

/** A snapshot line: its label, the block 1 row that fills it (null: no row yet), its rural
 * figure on the same series where block 1 gives one and, for a province's share (`compare`),
 * the country's figures on the same series, total and rural (null: the snapshot has none). */
export interface SnapshotLine {
  label: string;
  row: Indicator | null;
  rural?: Indicator | null;
  compare?: boolean;
  national?: Indicator | null;
  nationalRural?: Indicator | null;
}

const LOCAL = "_local";
// the two rules the snapshot shows itself, so the list under it doesn't say them twice
const IN_SNAPSHOT = ["regulation.utility_tariff", "regulation.framework"];

const rowOf = (sheet: ContextSheet, key: string): Indicator | null => sheet.indicators.find((i) => i.key === key) ?? null;

/** The country's name, else its code. */
export function countryName(sheet: ContextSheet): string {
  return COUNTRY[sheet.iso3] ?? sheet.iso3;
}

/** The block 1 rows the snapshot reads from the country table's snapshot rows (block1/24),
 * `<level>.<measure>[_rural].<series>`, the series by the snapshot's own id: the World Bank's
 * SDG 7.1.1 estimate and the UN's population for the country, Statistics Norway and INE's
 * survey analysis and INE's projection for the province. */
export const SNAPSHOT_KEYS = {
  accessNational: "country.access_share.sdg_7_1_1",
  accessRural: "country.access_share_rural.sdg_7_1_1",
  population: "country.population.un_wpp",
  regulator: "country.regulator",
  regulatorZanzibar: "country.regulator.zanzibar",
  provinceAccess: "province.access_share.ine_ssb_sdg_7_1_1",
  provinceAccessRural: "province.access_share_rural.ine_ssb_sdg_7_1_1",
  provincePopulation: "province.population.ine_projection",
  provincePopulationRural: "province.population_rural.ine_rural_projection",
} as const;

/** The province's other series, each under its own label, shown where block 1 gives them. */
export const PROVINCE_SERIES: { key: string; label: string }[] = [
  { key: "province.access_share.ine_any_connection", label: "Households, any connection" },
  { key: "province.access_share.ine_grid_only", label: "Households on the grid" },
  { key: "province.access_share.mireme_administrative", label: "Access, the ministry's figure" },
];

/** A share's or a count's rural figure on the same series: its key. */
const ruralKey = (key: string): string => key.replace(/^(\w+)\.(\w+)\./, "$1.$2_rural.");

/** The country's row on the same series as a province's. */
const nationalOf = (sheet: ContextSheet, key: string): Indicator | null => rowOf(sheet, key.replace(/^province\./, "country."));

export function countryLines(sheet: ContextSheet): SnapshotLine[] {
  const tariff = rowOf(sheet, "regulation.utility_tariff");
  return [
    { label: "People with electricity", row: rowOf(sheet, SNAPSHOT_KEYS.accessNational), rural: rowOf(sheet, SNAPSHOT_KEYS.accessRural) },
    { label: "Population", row: rowOf(sheet, SNAPSHOT_KEYS.population) },
    { label: tariff ? `Grid tariff (${tariff.label})` : "Grid tariff", row: tariff },
    { label: "Regulator", row: rowOf(sheet, SNAPSHOT_KEYS.regulator) },
    ...(rowOf(sheet, SNAPSHOT_KEYS.regulatorZanzibar) ? [{ label: "Regulator, Zanzibar", row: rowOf(sheet, SNAPSHOT_KEYS.regulatorZanzibar) }] : []),
    { label: "Mini-grid rules", row: rowOf(sheet, "regulation.framework") },
  ];
}

/** The province's snapshot: its share with electricity and its population always (a figure the
 * snapshot lacks reads "not yet sourced"), and the other series where block 1 gives them, each
 * with its rural figure on its line. Each share sits beside the country's on the same series, its
 * total beside the total and its rural figure beside the rural one; a count (the population) has
 * no country figure beside it. */
export function provinceLines(sheet: ContextSheet): SnapshotLine[] {
  const line = (label: string, key: string, rural = ruralKey(key), compare = true): SnapshotLine => ({
    label,
    row: rowOf(sheet, key),
    rural: rowOf(sheet, rural),
    compare,
    national: nationalOf(sheet, key),
    nationalRural: nationalOf(sheet, rural),
  });
  return [
    line("People with electricity", SNAPSHOT_KEYS.provinceAccess),
    ...PROVINCE_SERIES.map((s) => line(s.label, s.key)).filter((l) => l.row !== null),
    line("Population", SNAPSHOT_KEYS.provincePopulation, SNAPSHOT_KEYS.provincePopulationRural, false),
  ];
}

const APPROX = ", approx.";

/** The year of a snapshot row as its series dates it: its label after the colon, less the
 * "approx." a plotted bar's reading ends with (for a regulator, its source and year). */
export function whenOf(row: Indicator): string {
  const at = row.label.indexOf(": ");
  const when = at < 0 ? row.label : row.label.slice(at + 2);
  return when.endsWith(APPROX) ? when.slice(0, -APPROX.length) : when;
}

/** Whether a snapshot figure was read from a plotted bar (the snapshot's notes: "Approx."). */
export const isApprox = (row: Indicator): boolean => row.label.endsWith(APPROX);

/** A snapshot row's series as the lexicon names it for a reader, by the series id that ends its
 * key; null for a regulator, whose label names its source. */
export function seriesRow(row: Indicator) {
  if (row.key.startsWith("country.regulator")) return null;
  return lookup(row.key.slice(row.key.lastIndexOf(".") + 1));
}

/** The caption over a snapshot figure: the series' reader name and its year ("World Bank
 * SDG 7.1.1 estimate, 2024"); null for a regulator. */
export function seriesOf(row: Indicator): string | null {
  const series = seriesRow(row);
  return series ? `${series.reader}, ${whenOf(row)}` : null;
}

/** The URL of a snapshot row's source: its second source, "<source> (<year>): <url>". */
export function sourceUrl(row: Indicator): string | null {
  const cite = row.value.sources[1] ?? "";
  const m = /(https?:\/\/\S+)$/.exec(cite);
  return m ? m[1] : null;
}

/** A snapshot figure with its denominator: "36.9% of people", "35,632,000 people". */
export function snapText(v: Indicator["value"]): string {
  if (typeof v.value === "string") return v.value;
  if (typeof v.value !== "number") return "";
  const n = v.value.toLocaleString("en", { maximumFractionDigits: 1 });
  const unit = v.unit ?? "";
  if (unit.startsWith("%")) return `${n}% ${unit.slice(1).trim()}`.trim();
  return unit ? `${n} ${unit}` : n;
}

/** A figure beside another on the same series (a rural figure, the country's): the number
 * alone ("40%", "34,090,466"), since the line's first figure states the denominator. */
export function nationalText(v: Indicator["value"]): string {
  if (typeof v.value !== "number") return snapText(v);
  const n = v.value.toLocaleString("en", { maximumFractionDigits: 1 });
  return (v.unit ?? "").startsWith("%") ? `${n}%` : n;
}

const isSnapshot = (row: Indicator | null): boolean => !!row && (row.key.startsWith("country.") || row.key.startsWith("province."));
// a blank the source itself leaves, said as it is: "Not applicable", "Not found"
const BLANK = /^(Not applicable|Not found):/;

/** The rules of the game the snapshot doesn't show, each with its figure as set in the local
 * currency beside it, rather than on a line of its own. */
export function ruleLines(sheet: ContextSheet): { row: Indicator; local: Indicator | null }[] {
  const rules = sheet.indicators.filter((i) => (i.key.startsWith("regulation.") || i.key === "plan.designation") && !IN_SNAPSHOT.includes(i.key));
  return rules.filter((r) => !r.key.endsWith(LOCAL)).map((row) => ({ row, local: rules.find((l) => l.key === `${row.key}${LOCAL}`) ?? null }));
}

/** The one tag every rule with a figure carries, or null where they differ. */
export function sharedTag(rows: Indicator[]): Tag | null {
  const tags = new Set(rows.filter((r) => r.value.status === "computed" && r.value.value != null).map((r) => r.value.tag));
  return tags.size === 1 ? ([...tags][0] ?? null) : null;
}

// the hover a reader sees, not our process
export const NOT_SOURCED_HOVER = "No source has been found for this value yet.";

function NotSourced() {
  return (
    <span className="txt missing" title={NOT_SOURCED_HOVER}>
      {NOT_SOURCED} <TagChip tag={null} />
    </span>
  );
}

/** A price's date where it is known; where it isn't, the tab says so once ("date unknown" on every
 * line was noise). */
function KnownDate({ row }: { row: Indicator }) {
  const dateText = usePriceDateText();
  const key = priceKey(row.key);
  if (!key || dateText(key) === UNKNOWN_DATE) return null;
  return <PriceDate price={key} />;
}

/** A figure as printed: words in the body's type, a number with its unit in the figures'. */
function Shown({ row }: { row: Indicator }) {
  const v = row.value;
  return typeof v.value === "string" ? (
    <span className="txt" title={v.note ?? undefined}>
      {v.value}
    </span>
  ) : (
    <span className="num" title={v.note ?? undefined}>
      {fmtValue(v.value, v.unit)}
    </span>
  );
}

const hasFigure = (row: Indicator | null): row is Indicator => !!row && row.value.status === "computed" && row.value.value != null;

/** A blank the source leaves, said as it is ("Not applicable", "not applicable" inside a
 * line), the source's reason on hover; "not yet sourced" where the row has no figure for any
 * other reason. */
function Blank({ row, inline = false }: { row: Indicator | null; inline?: boolean }) {
  const note = row?.value.note ?? "";
  const blank = BLANK.exec(note);
  if (!blank) return <NotSourced />;
  return (
    <span className="txt" title={note}>
      {inline ? blank[1].toLowerCase() : blank[1]}
    </span>
  );
}

// a figure read from a plotted bar (the snapshot's "approximate_chart_reading")
export const APPROX_HOVER = "Approximate: read from a plotted bar in the source.";

/** A figure's number with its tag, "≈" before it where a bar was read, and the reader's words
 * for its series on hover (the lexicon's; the citation stays in the source). */
function SnapNumber({ row, text }: { row: Indicator; text: string }) {
  const hover = seriesRow(row)?.hover;
  return (
    <>
      {isApprox(row) && (
        <span className="note" title={APPROX_HOVER}>
          ≈
        </span>
      )}
      <span className={typeof row.value.value === "string" ? "txt" : "num"} title={hover || undefined}>
        {text}
      </span>{" "}
      <TagChip tag={row.value.tag} />
    </>
  );
}

/** A link to a snapshot figure's source, after its tag: "↗", named for the line it sources. */
function SourceLink({ row, name }: { row: Indicator; name: string }) {
  const url = sourceUrl(row);
  if (!url) return null;
  return (
    <>
      {" "}
      <a className="src" href={url} target="_blank" rel="noreferrer" title={`Source: ${name}`} aria-label={`Source: ${name}`}>
        ↗
      </a>
    </>
  );
}

/** The country's figure on a province's series, beside the province's: "Mozambique 40%", "≈"
 * where it was read from a chart, "not yet sourced" where the snapshot has none on that series. */
function National({ row, country }: { row: Indicator | null | undefined; country: string }) {
  return (
    <>
      {`${country} `}
      {hasFigure(row ?? null) ? (
        <>
          {isApprox(row!) && <span title={APPROX_HOVER}>≈</span>}
          {nationalText(row!.value)}
        </>
      ) : (
        <NotSourced />
      )}
    </>
  );
}

/** A snapshot line's figures: its figure with its denominator, tag and source; for a province's
 * share the country's on the same series beside it; then its rural figure on the same series (with
 * its year where it differs, its own source where that differs), and beside that the country's
 * rural figure ("23% of people · Mozambique 40% · rural ≈18%, Mozambique ≈25%"). Each comparison
 * is kept whole on a wide screen (`unit`), so a line that wraps breaks between them. The series
 * and year are the caption above it (`seriesOf`). A blank the source leaves says so. */
function SnapFigure({ line, country }: { line: SnapshotLine; country: string }) {
  const { label, row, rural, national, nationalRural } = line;
  if (!hasFigure(row)) return <Blank row={row} />;
  const ruralUrl = rural && sourceUrl(rural);
  const compare = !!line.compare && (row.value.unit ?? "").startsWith("%");
  return (
    <>
      <span className="unit">
        <SnapNumber row={row} text={snapText(row.value)} />
        <SourceLink row={row} name={label} />
      </span>
      {/* the space between comparisons stays outside them, where a line may break */}
      {compare && (
        <>
          {" "}
          <span className="note unit">
            {"· "}
            <National row={national} country={country} />
          </span>
        </>
      )}
      {rural && " "}
      {rural && (
        <span className="note unit">
          {"· rural "}
          {hasFigure(rural) ? (
            <>
              <SnapNumber row={rural} text={nationalText(rural.value)} />
              {ruralUrl && ruralUrl !== sourceUrl(row) && <SourceLink row={rural} name={`${label}, rural`} />}
              {whenOf(rural) !== whenOf(row) && ` (${whenOf(rural)})`}
              {compare && (
                <>
                  {", "}
                  <National row={nationalRural} country={country} />
                </>
              )}
            </>
          ) : (
            <Blank row={rural} inline />
          )}
        </span>
      )}
    </>
  );
}

/** A figure with its own tag, or "not yet sourced" where there is none. */
function Figure({ row }: { row: Indicator | null }) {
  if (!hasFigure(row)) return <NotSourced />;
  return (
    <>
      <Shown row={row} /> <TagChip tag={row.value.tag} />
      <KnownDate row={row} />
    </>
  );
}

/** A figure whose tag the block states once, with its figure as set in the local currency. */
function Bare({ row, local }: { row: Indicator; local: Indicator | null }) {
  if (!hasFigure(row)) return <NotSourced />;
  return (
    <>
      <Shown row={row} />
      {hasFigure(local) && <span className="note"> ({fmtValue(local.value.value, local.value.unit)} as set)</span>}
      <KnownDate row={row} />
    </>
  );
}

interface LineItem {
  key: string;
  label: string;
  value: ReactNode;
  // a series' caption over the lines that read it, in place of a line
  caption?: boolean;
}

function Lines({ lines }: { lines: LineItem[] }) {
  return (
    <div className="rules snap">
      {lines.map((l) =>
        l.caption ? (
          <div className="rule cap" key={l.key}>
            {l.value}
          </div>
        ) : (
          <div className="rule" key={l.key}>
            <div className="rk">{l.label}</div>
            <div>{l.value}</div>
          </div>
        ),
      )}
    </div>
  );
}

/** The snapshot's lines, each series' caption once over the lines that read it, in order. */
export function withCaptions(lines: SnapshotLine[], value: (l: SnapshotLine) => ReactNode): LineItem[] {
  const out: LineItem[] = [];
  let last: string | null = null;
  for (const l of lines) {
    const caption = l.row && isSnapshot(l.row) ? seriesOf(l.row) : null;
    if (caption && caption !== last) out.push({ key: `cap:${caption}:${l.label}`, label: caption, value: caption, caption: true });
    last = caption;
    out.push({ key: l.label, label: l.label, value: value(l) });
  }
  return out;
}

/** Whether a price among these rows has no known date, said once beside them ("date unknown" on
 * every line was noise). */
function useUndated(rows: (Indicator | null)[]): boolean {
  const dateText = usePriceDateText();
  return rows.some((r) => !!r && hasFigure(r) && !!priceKey(r.key) && dateText(priceKey(r.key)!) === UNKNOWN_DATE);
}

const UNDATED = "A price shown with no date has no known date yet.";

// newer published figures, for reference: beside the run's own figure on its line, or in its place
// where the run's line has none; the run read only block 1's figures
export const REFERENCE_HOVER = "For reference, not used by the run";

/** A reference figure on its line: beside the run's figure ("· urban 79.8% (2024)") or alone in
 * its place, with the reference tag, its source in plain words and the full citation on hover. */
export function Reference({ fig, alone, label }: { fig: ReferenceFigure; alone: boolean; label: string }) {
  const text = alone ? fig.alone : fig.beside;
  if (!text) return null;
  return (
    <span className={alone ? "txt" : "note"} data-testid="reference-figure" title={`${REFERENCE_HOVER}${alone ? "" : " (the run used the figure before it)"}. ${fig.cite}.`}>
      {alone ? "" : " · "}
      {text}, {fig.source} <TagChip tag="reference" />
      {fig.url && (
        <>
          {" "}
          <a className="src" href={fig.url} target="_blank" rel="noreferrer" title={`Source: ${label}, for reference`} aria-label={`Source: ${label}, for reference`}>
            ↗
          </a>
        </>
      )}
    </span>
  );
}

export function CountryAndRegion({ sheet, card, open }: { sheet: ContextSheet; card: SiteCard | null | undefined; open?: () => void }) {
  const country = countryName(sheet);
  const province = card?.province?.value ?? null;
  const district = card?.district?.value ?? null;
  const rules = ruleLines(sheet);
  const undated = useUndated(countryLines(sheet).map((l) => l.row));
  const ref = referenceFigures(sheet.iso3, province);
  // each line's reference figure: the country's lines by their label, the province's population by
  // its own; none for a line the sidecar has nothing for
  const refFor = (l: SnapshotLine): ReferenceFigure | null => {
    if (!ref) return null;
    if (l.row?.key === "regulation.utility_tariff") return ref.prepaid ?? null;
    if (l.compare === false && l.label === "Population") return ref.provinceOwn;
    if (l.compare) return null;
    return { "People with electricity": ref.access, Population: ref.population, Regulator: ref.regulator, "Mini-grid rules": ref.rules }[l.label] ?? null;
  };
  const at = (lines: SnapshotLine[]) =>
    withCaptions(lines, (l) => {
      const own = isSnapshot(l.row) ? <SnapFigure line={l} country={country} /> : <Figure row={l.row} />;
      const fig = refFor(l);
      const tariff = l.row?.key === "regulation.utility_tariff";
      if (!fig || (tariff && !hasFigure(l.row))) return own;
      // where the run's line has no figure, the reference figure takes its place
      if (!hasFigure(l.row)) return <Reference fig={fig} alone label={l.label} />;
      return (
        <>
          {own}
          <Reference fig={fig} alone={false} label={l.label} />
          {/* the prepaid tariff says which one the run uses */}
          {tariff && (
            <span className="note" data-testid="prepaid-reference">
              : the run uses the postpaid tariff
            </span>
          )}
        </>
      );
    });
  return (
    <>
      <Block title={country}>
        <Lines lines={at(countryLines(sheet))} />
        {undated && <p className="note">{UNDATED}</p>}
      </Block>
      <Block title={province ? `${province} province` : "The province"}>
        <Lines
          lines={[
            ...(district ? [{ key: "district", label: "The site's district", value: <span className="txt">{district}</span> }] : []),
            ...at(provinceLines(sheet)),
          ]}
        />
      </Block>
      {/* the rest of the country's rules have a sub-page of their own: the grid tariff, the
         regulator and the mini-grid rules stay above */}
      {rules.length > 0 && (
        <div className="around-summary" data-testid="rules-link">
          <b>Policy and regulation</b>{" "}
          <span className="note">
            {rules.length} more of {country}'s rules: its electrification plan, licences, tariffs, prices and financing.{" "}
          </span>
          {open && (
            <button className="link" onClick={open}>
              See them all
            </button>
          )}
        </div>
      )}
    </>
  );
}

/** Context's Policy and regulation: every rule of the country table that Country and region doesn't
 * show, each with its figure as set in the local currency beside it, and their tag stated once at
 * the top. No fold and no box of its own: the list is the page. */
export function RulesOfTheGame({ sheet, omit }: { sheet: ContextSheet; omit?: readonly string[] }) {
  const country = countryName(sheet);
  // rows a sourced list on the tab replaces (content/policyReferences.ts) are left out here
  const rules = ruleLines(sheet).filter((r) => !omit?.includes(r.row.key));
  const tag = sharedTag(rules.map((r) => r.row));
  const undated = useUndated(rules.map((r) => r.row));
  return (
    <Block title={`Policy and regulation in ${country}`}>
      <p className="note" data-testid="rules-source">
        {tag ? (
          <>
            <TagChip tag={tag} /> Every line is from the country table and tagged {tag}, until it is checked against the primary text.
            {undated && ` ${UNDATED}`}
          </>
        ) : (
          <>
            From the country table, each line with its own tag until it is checked against the primary text.
            {undated && ` ${UNDATED}`}
          </>
        )}
      </p>
      <Lines
        lines={rules.map(({ row, local }) => ({
          key: row.key,
          label: row.label,
          value: tag ? <Bare row={row} local={local} /> : <Figure row={row} />,
        }))}
      />
    </Block>
  );
}
