// The ranks: where this place's figures sit among its district's, province's and country's DRE Atlas
// settlements, under the sub-page that shows the figure. Each level is one row: a rank bar and the
// place's position in plain words. The figure is the Atlas's for the settlement, said under it, so
// a reader never takes it for the tool's own. Nothing shows where the route or the country's
// reference set is missing.
//
// A level the route sends no bars for keeps the rank bar, 0 to 100 percentiles, with the span of
// members sharing the place's value shaded.

import { useFitWidth } from "../charts/fitWidth";
import { fmt, fmtGrouped } from "./Num";
import { lookup } from "../lexicon";
import { ChartFrame, type Bind, type Cell } from "../charts/frame";
import { useWide } from "../pages/supplyWeek";
import { RwiLicence } from "./RwiLicence";
import { areaWords, captionWords, cellsFor, placeOf, plainSource, positionWords, ranksFor, setOf, valueWords, type RankBin, type RankIndicator, type RankLevel, type RanksResponse } from "../ranks";

// the sub-pages that say a site holds no Atlas settlement: People, and Wealth, whose page promises
// where the place sits, so a blank there gets its reason too; every other sub-page stays silent, so
// the line is not repeated across them
const RANK_SCOPES: Record<string, true> = { "context/people": true, "context/wealth": true };

// The figures a sub-page draws wide, read on the page without a hover or a click: Wealth's relative
// wealth index, its locality, district, province and country each a full-width histogram with every
// bar's count written on it and this place's value marked. Read from the same route and bars as the
// small charts; nothing is computed.
export const WIDE_RANKS: Record<string, string[]> = { "context/wealth": ["rwi"] };

// a figure's values as its bars' bounds are written: the wealth index to two decimals
const DIGITS: Record<string, number> = { rwi: 2 };

const LEVEL_WORD: Record<string, string> = { admin3: "locality", admin2: "district", admin1: "province", country: "country" };

/** The chart's title, its finding (the chart kit's rule): where the place stands from its
 * locality to the country, as the levels' own percentiles give it. */
export function wideTitle(key: string, ind: Pick<RankIndicator, "levels">, place: string | null | undefined): string {
  const who = place || "This place";
  const placed = ind.levels.filter((l) => l.shows === "percentile" && typeof l.percentile === "number");
  const areas = ind.levels.map((l) => LEVEL_WORD[l.level] ?? l.level);
  const list = areas.length > 1 ? `${areas.slice(0, -1).join(", ")} and ${areas.at(-1)}` : (areas[0] ?? "area");
  const set = ind.levels[0] ? setOf(ind.levels[0]).set : "places";
  if (!placed.length || placed.length !== ind.levels.length) return `Where ${who} sits in its ${list}`;
  const pcts = placed.map((l) => Math.round(l.percentile as number));
  const lo = Math.min(...pcts), hi = Math.max(...pcts);
  const range = lo === hi ? `${lo}%` : `${lo}% to ${hi}%`;
  const more = key === "rwi" ? ["Wealthier", "Poorer"] : ["Higher", "Lower"];
  if (lo >= 50) return `${who}: ${more[0].toLowerCase()} than ${range} of ${set} in its ${list}`;
  if (hi < 50) {
    const r = [...pcts].map((p) => 100 - p);
    const below = Math.min(...r) === Math.max(...r) ? `${Math.min(...r)}%` : `${Math.min(...r)}% to ${Math.max(...r)}%`;
    return `${who}: ${more[1].toLowerCase()} than ${below} of ${set} in its ${list}`;
  }
  return `Where ${who} sits in its ${list}`;
}

/** One level as a full-width histogram: each bar with its count above it, this place's bar dark
 * and its own value marked under the bars between the lowest and highest bounds. Square-root
 * heights, as the small charts', so a bar of a few places still shows beside one of thousands. */
/** A bar's count over it, written in full with its thousands ("4,834", "21,870"), so a reader can
 * check it against the atlas. */
export function countLabel(n: number): string {
  return fmtGrouped(n);
}

// a tick character's width in the drawing's units (the kit's 9.5 mono, about 0.6 of an em):
// a row whose widest count is wider than a bar's pitch writes its counts in a band over the bars,
// in two staggered lines, so on a phone's 360 drawing six-figure counts never touch
const TICK_CH = 5.7;
const LINE = 11;

/** Whether a row's counts need the band: one of them is wider than a bar and its gap. */
export function countsNeedBand(labels: string[], pitch: number): boolean {
  return labels.some((t) => t.length * TICK_CH > pitch - 1);
}

// drawn wider than the kit's 400, so its words keep the page's size across a full panel; on a
// phone the panel is the screen's width, and a 360 drawing keeps the counts readable there (a
// 600 one at 360 px would set them at 6 px)
const WIDE_W = 600;
const NARROW_W = 360;

function WidePanel({ l, value, digits, area, set, bind, W: drawn }: { l: RankLevel; value: number | null; digits: number; area: string; set: string; bind: Bind; W: number }) {
  const [W, fitRef] = useFitWidth(drawn);
  const barH = 34, gap = 3;
  const n = l.bins.length;
  const bw = (W - gap * (n - 1)) / n;
  const labels = l.bins.map((b) => countLabel(b.count));
  const band = countsNeedBand(labels, bw + gap);
  // over each bar its count; in the band, the even bars' counts on the lower line and the odd
  // bars' on the upper one, each over its own bar
  const top = band ? 2 * LINE + 4 : 13;
  const h = top + barH + 22;
  const peak = Math.sqrt(Math.max(...l.bins.map((b) => b.count), 1));
  const at = l.site_bin;
  // the place's own value within its bar, so the mark sits where the value does, on any scale
  let mark: number | null = null;
  if (at !== null && value !== null && Number.isFinite(value)) {
    const b = l.bins[at];
    const within = b.to > b.from ? Math.min(1, Math.max(0, (value - b.from) / (b.to - b.from))) : 0.5;
    mark = at * (bw + gap) + within * bw;
  }
  const lo = l.bins[0]?.from ?? 0, hi = l.bins.at(-1)?.to ?? 0;
  const valueText = value === null ? "" : `this place ${fmt(value, digits)}`;
  // the bounds give way to the place's value where they would overlap it
  const room = (x: number) => mark === null || Math.abs(mark - x) > 90;
  const axis = top + barH + 0.5;
  return (
    <svg ref={fitRef} className="ck-svg rank-wide" viewBox={`0 0 ${W} ${h}`} width="100%" role="img"
      aria-label={`${area}: ${fmt(l.n, 0)} ${set}, counted by their figure from ${fmt(lo, digits)} on the left to ${fmt(hi, digits)} on the right; the dark bar holds this place.`}>
      {l.bins.map((b, i) => {
        const bh = b.count > 0 ? Math.max(1.5, (Math.sqrt(b.count) / peak) * barH) : 0;
        const x = i * (bw + gap);
        const here = i === at;
        return (
          <g key={i} {...bind(`${area}: ${labels[i]} ${set} from ${fmt(b.from, digits)} to ${fmt(b.to, digits)}${here ? ", this place's bar" : ""}`)}>
            <rect x={x} y={top + barH - bh} width={bw} height={bh} className={here ? "here" : undefined} />
            <text className={here ? "ck-tick rank-count here" : "ck-tick rank-count"} x={x + bw / 2} y={band ? (i % 2 ? LINE - 2 : 2 * LINE - 1) : top + barH - bh - 2} textAnchor="middle">
              {labels[i]}
            </text>
          </g>
        );
      })}
      <line className="ck-grid" x1={0} x2={W} y1={axis} y2={axis} />
      {room(0) && <text className="ck-tick" x={0} y={h - 2}>{fmt(lo, digits)}</text>}
      {room(W) && <text className="ck-tick" x={W} y={h - 2} textAnchor="end">{fmt(hi, digits)}</text>}
      {mark !== null && (
        <>
          {/* under the axis, clear of the bars' counts: a notch at the value and the value */}
          <path className="rank-mark" d={`M ${mark - 4} ${axis + 7} L ${mark} ${axis + 1} L ${mark + 4} ${axis + 7} Z`} />
          <text className="ck-tick rank-mark-text" x={Math.min(W - 2, Math.max(2, mark))} y={h - 2}
            textAnchor={mark < 80 ? "start" : mark > W - 80 ? "end" : "middle"}>
            {valueText}
          </text>
        </>
      )}
    </svg>
  );
}

/** A figure drawn wide (WIDE_RANKS): one chart in the kit's frame, its finding as the title, a
 * row per level with the position in plain words over its histogram, and the bars' counts as a
 * table for the CSV and a screen reader. */
function WideLevels({ k, ind, place, country }: { k: string; ind: RankIndicator; place: string | null | undefined; country: string | null }) {
  const digits = DIGITS[k] ?? 2;
  const W = useWide() ? WIDE_W : NARROW_W;
  const title = wideTitle(k, ind, place);
  const rows: Cell[][] = ind.levels.flatMap((l) => {
    const area = areaWords(l, country);
    return l.bins.map((b, i) => [area, l.n, b.from, b.to, b.count, i === l.site_bin ? "yes" : ""] as Cell[]);
  });
  const data = { name: title, header: ["area", "places in the area", "bar from", "bar to", "places in the bar", "this place's bar"], rows };
  return (
    <ChartFrame title={title} data={data} note="Each bar's count is written above it; bar heights follow the square root of the count, so a small group still shows.">
      {(bind) => (
        <ul className="rank-wide-list">
          {ind.levels.map((l) => {
            const words = positionWords(k, l, country);
            const area = areaWords(l, country);
            return (
              <li key={l.level} title={`${fmt(l.n, 0)} ${plainSource(l.set)}`}>
                <span data-testid="rank-words">{words}</span>
                {l.bins.length && l.site_bin !== null ? (
                  <WidePanel l={l} value={ind.value} digits={digits} area={area} set={setOf(l).set} bind={bind} W={W} />
                ) : (
                  <RankBar l={l} words={words} />
                )}
              </li>
            );
          })}
        </ul>
      )}
    </ChartFrame>
  );
}

/** The place's rank among a level's members, 0 (lowest, left) to 100 (highest, right), with the
 * quartiles ticked and the span of members sharing its value shaded. */
function RankBar({ l, words }: { l: RankLevel; words: string }) {
  const at = placeOf(l);
  const w = 96, h = 12;
  if (!at) return <svg className="rank-bar" width={w} height={h} aria-hidden="true" />;
  const x = (pct: number) => (Math.min(100, Math.max(0, pct)) / 100) * w;
  const tie = (100 * at.equal) / l.n;
  const from = x((100 * at.below) / l.n);
  return (
    <svg className="rank-bar" width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`${words} On a bar from the lowest, left, to the highest, right.`}>
      <rect className="rank-track" x={0} y={4} width={w} height={4} rx={2} />
      {tie >= 2 && <rect className="rank-tie" x={from} y={3} width={Math.max(1, x((100 * (at.below + at.equal)) / l.n) - from)} height={6} rx={1} />}
      {[25, 50, 75].map((q) => <rect key={q} className="rank-tick" x={x(q) - 0.5} y={2} width={1} height={8} />)}
      <rect className="here" x={Math.min(w - 3, Math.max(0, x(at.pct) - 1.5))} y={0} width={3} height={h} rx={1} />
    </svg>
  );
}

/** The set's bars by value, lowest on the left, this place's bar dark. Square-root heights,
 * so a bar of a few settlements still shows beside one of thousands. */
function Histogram({ bins, at, words }: { bins: RankBin[]; at: number | null; words: string }) {
  const w = 96, h = 20, gap = 1;
  const bw = (w - gap * (bins.length - 1)) / bins.length;
  const top = Math.sqrt(Math.max(...bins.map((b) => b.count), 1));
  return (
    <svg className="rank-hist" width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="img"
      aria-label={`${words} The bars count the area's places by their figure, lowest on the left; the dark bar holds this place.`}>
      {bins.map((b, i) => {
        const bh = b.count > 0 ? Math.max(1.5, (Math.sqrt(b.count) / top) * h) : 0;
        return <rect key={i} x={i * (bw + gap)} y={h - bh} width={bw} height={bh} className={i === at ? "here" : undefined} />;
      })}
    </svg>
  );
}

const RWI_KEYS = new Set(["rwi"]);
const SERVED_RWI_TERMS = /;\s*relative wealth index\b.*$/is;

/** The served source a rank shows, without the index's served credit where the licence line
 * stands for it. */
export function rankSource(key: string, source: string | null | undefined): string {
  const text = String(source ?? "");
  return RWI_KEYS.has(key) ? text.replace(SERVED_RWI_TERMS, "") : text;
}

/** `country` is the study's country by name, for the country row ("in Mozambique"). */
export function RankBlock({ ranks, scope, country = null }: { ranks: RanksResponse | null; scope: string; country?: string | null }) {
  // the settlement figures first, then the cell figures, each saying whose figure it is
  const shown = [...ranksFor(ranks, scope), ...cellsFor(ranks, scope)];
  // the site holds no Atlas settlement: said once, where a settlement figure would have been placed
  const none =
    ranks?.status === "no_settlement" && scope in RANK_SCOPES ? (
      <p className="note rank-none" data-testid={shown.length ? "ranks-none" : "ranks"}>
        This site holds no settlement of the settlement atlas, so it is not placed among them.
      </p>
    ) : null;
  if (!shown.length) return none;
  return (
    <div className="block ranks" data-testid="ranks">
      <h3>Where this place sits</h3>
      <p className="note rank-read">Each chart counts the area's places by their figure, from the lowest on the left to the highest on the right; the dark bar is the one this place falls in.</p>
      {none}
      {shown.map(([key, ind]) => (
        <div className="rank" data-rank={key} key={key}>
          {/* a dataset's own name as the lexicon writes it ("Relative wealth (estimated)") */}
          <p>
            <b>{lookup(ind.label)?.reader ?? ind.label}: {valueWords(ind)}</b>
          </p>
          <p className="note rank-caption">{captionWords(ind)}</p>
          {WIDE_RANKS[scope]?.includes(key) ? (
            <WideLevels k={key} ind={ind} place={ranks?.settlement?.name} country={country} />
          ) : (
            <ul>
              {ind.levels.map((l) => {
                const words = positionWords(key, l, country);
                return (
                  <li key={l.level} title={`${fmt(l.n, 0)} ${plainSource(l.set)}`}>
                    {l.bins.length && l.site_bin !== null ? <Histogram bins={l.bins} at={l.site_bin} words={words} /> : <RankBar l={l} words={words} />}
                    <span data-testid="rank-words">{words}</span>
                  </li>
                );
              })}
            </ul>
          )}
          {rankSource(key, ind.source) && <p className="note">Source: {plainSource(rankSource(key, ind.source))}</p>}
          {RWI_KEYS.has(key) && <RwiLicence />}
        </div>
      ))}
    </div>
  );
}
