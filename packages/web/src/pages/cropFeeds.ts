// The crops grown within 10 km, each under the machine that processes it. The groups are productive
// use v2's own feeds (gisele.core.block4.v2.engine, the processed tonnes): maize, sorghum and
// millet for the hammer mill, rice for the rice huller, cassava for the cassava grater, and
// groundnut, sesame, sunflower and soybean for the oil expeller. The machines' names are the
// catalogue's (productive_activities_v2.csv). Display only: every tonne is the land-change route's.

import type { Crops } from "./landChange";

export interface Feed {
  key: string;
  label: string;
  // the group's name in the finding sentence
  short: string;
  color: string;
  crops: string[];
}

// in the order a reader meets them on the page when their tonnes tie; "other" takes the rest
export const FEEDS: Feed[] = [
  { key: "grain", label: "Grain (hammer mill)", short: "grain", color: "--oi-blue", crops: ["maize", "sorghum", "pearl millet", "small millet", "millet"] },
  { key: "rice", label: "Rice (rice huller)", short: "rice", color: "--oi-sky", crops: ["rice"] },
  { key: "cassava", label: "Cassava (cassava grater)", short: "cassava", color: "--oi-orange", crops: ["cassava"] },
  { key: "oilseed", label: "Oilseeds (oil expeller)", short: "oilseeds", color: "--oi-green", crops: ["groundnut", "sesame", "sunflower", "soybean"] },
];
const OTHER: Feed = { key: "other", label: "Other crops", short: "other crops", color: "--oi-grey", crops: [] };

export function feedOf(crop: string): Feed {
  return FEEDS.find((f) => f.crops.includes(crop.toLowerCase())) ?? OTHER;
}

export interface FeedGroup {
  feed: Feed;
  t_yr: number;
  share: number;
  rows: { crop: string; t_yr: number }[];
}

export interface CropFeeds {
  groups: FeedGroup[];
  total: number;
  // every crop the run holds, by its group, the largest group first and the largest crop first
  // within it
  rows: { label: string; value: number; color: string }[];
  finding: string;
}

const pct = (share: number) => (share > 0 && share < 0.01 ? "under 1%" : `${Math.round(share * 100)}%`);
const tonnes = (t: number) => Math.round(t).toLocaleString("en-US");
const upper = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** The crops grouped by the machine that processes them, with the finding sentence; null where
 * the run holds no crop. */
export function cropFeeds(crops: Crops | undefined): CropFeeds | null {
  const held = (crops?.available ? crops.rows ?? [] : []).filter((r) => r.t_yr > 0);
  if (!held.length) return null;
  const total = crops?.total_t_yr && crops.total_t_yr > 0 ? crops.total_t_yr : held.reduce((a, r) => a + r.t_yr, 0);
  const by = new Map<string, FeedGroup>();
  for (const r of held) {
    const feed = feedOf(r.crop);
    const g = by.get(feed.key) ?? { feed, t_yr: 0, share: 0, rows: [] };
    g.t_yr += r.t_yr;
    g.rows.push(r);
    by.set(feed.key, g);
  }
  const order = [...FEEDS, OTHER].map((f) => f.key);
  const groups = [...by.values()]
    .map((g) => ({ ...g, share: g.t_yr / total, rows: [...g.rows].sort((a, b) => b.t_yr - a.t_yr || a.crop.localeCompare(b.crop)) }))
    .sort((a, b) => b.t_yr - a.t_yr || order.indexOf(a.feed.key) - order.indexOf(b.feed.key));
  const rows = groups.flatMap((g) => g.rows.map((r) => ({ label: r.crop, value: r.t_yr, color: g.feed.color })));
  const [lead, ...rest] = groups;
  const radius = crops?.radius_km ?? 10;
  const others = rest.map((g) => `${g.feed.short} ${pct(g.share)}`);
  const finding =
    `${upper(lead.feed.short)} ${groups.length === 1 ? "is all" : `is ${pct(lead.share)}`} of the ${tonnes(total)} t harvested a year within ${radius} km` +
    (others.length ? `, ${others.length > 1 ? `${others.slice(0, -1).join(", ")} and ${others[others.length - 1]}` : others[0]}.` : ".");
  return { groups, total, rows, finding };
}
