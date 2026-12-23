// The national map of the relative wealth index: the country's atlas settlements as dots coloured
// by their index, the site ringed. Drawn on a canvas in the panel, so no second map loads, and
// shown without a click. The page's one credit for the index on Wealth is the rank block's licence
// line, or the screen's line where the ranks do not show it, so the map adds no second one; the route's
// answer carries the credit for every other reader. RwiNationalMap.tsx fetches it.

import { useEffect, useMemo, useRef, useState } from "react";
import { fmt, fmtGrouped } from "./Num";
import { Block } from "./ui";
import { plainSource } from "../ranks";
import { useWide } from "../pages/supplyWeek";
import { RWI_GRADIENT, RWI_SPAN, frameOf, rwiColour, rwiMapTitle, type RwiMapResponse } from "../rwiMap";

const HOW =
  "Each dot is one settlement of the settlement atlas at its own point (its atlas id, a geohash, read to about 1 km), coloured by the settlement's relative wealth index on the same scale as the 2.4 km wealth map. The settlements are drawn poorest first, so the wealthiest show on top. A settlement without an index is left out. Nothing here is computed for this site: it is the country's table that places the site in its district, province and country below.";

// the dot's side in CSS pixels, and how near a pointer must come to read one
const DOT = 1.6;
const NEAR = 6;

// the narrowest drawing of the country, in CSS pixels
const LEAST_W = 200;

/** The figure, from the route's answer. */
export function RwiMapFigure({ map, centre, country }: { map: RwiMapResponse; centre: { lon: number; lat: number } | null; country: string | null }) {
  const wide = useWide();
  const lon = map.lon ?? [];
  const lat = map.lat ?? [];
  const rwi = map.rwi ?? [];
  // beside the wealth card at 1440 the map has half the panel: 320 tall keeps its key beside it
  // in a narrow card it stands over its key, taller; a long thin country is never under 200 px wide
  const frame = useMemo(() => {
    const fit = frameOf(lon, lat, wide ? 420 : 330, wide ? 320 : 420);
    return fit && fit.width < LEAST_W ? frameOf(lon, lat, LEAST_W, 640) : fit;
  }, [lon, lat, wide]);
  const ref = useRef<HTMLCanvasElement>(null);
  const [tip, setTip] = useState<string | null>(null);

  // every dot by the cell of a coarse grid, so a pointer finds its nearest dot at once
  const buckets = useMemo(() => {
    const out = new Map<string, number[]>();
    if (!frame) return out;
    for (let i = 0; i < lon.length; i++) {
      const k = `${Math.floor(frame.x(lon[i]) / NEAR)}:${Math.floor(frame.y(lat[i]) / NEAR)}`;
      const got = out.get(k);
      if (got) got.push(i);
      else out.set(k, [i]);
    }
    return out;
  }, [frame, lon, lat]);

  useEffect(() => {
    const c = ref.current;
    if (!c || !frame) return;
    const dpr = window.devicePixelRatio || 1;
    c.width = Math.round(frame.width * dpr);
    c.height = Math.round(frame.height * dpr);
    const g = c.getContext("2d");
    if (!g) return;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, frame.width, frame.height);
    const colours = new Map<number, string>();
    for (let i = 0; i < lon.length; i++) {
      let fill = colours.get(rwi[i]);
      if (!fill) colours.set(rwi[i], (fill = rwiColour(rwi[i])));
      g.fillStyle = fill;
      g.fillRect(frame.x(lon[i]) - DOT / 2, frame.y(lat[i]) - DOT / 2, DOT, DOT);
    }
    if (centre) {
      const x = frame.x(centre.lon);
      const y = frame.y(centre.lat);
      // the page's own ink on a halo of its panel, so the ring reads on any dot and in either theme
      const css = getComputedStyle(c);
      g.beginPath();
      g.arc(x, y, 7, 0, 2 * Math.PI);
      g.lineWidth = 4;
      g.strokeStyle = css.getPropertyValue("--panel").trim() || "#fffdf9";
      g.stroke();
      g.lineWidth = 2;
      g.strokeStyle = css.getPropertyValue("--ink").trim() || "#2a2420";
      g.stroke();
    }
  }, [frame, lon, lat, rwi, centre]);

  if (!frame) return null;
  const read = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - box.left;
    const py = e.clientY - box.top;
    let best = -1;
    let gap = NEAR * NEAR;
    const cx = Math.floor(px / NEAR);
    const cy = Math.floor(py / NEAR);
    for (let dx = -1; dx <= 1; dx++)
      for (let dy = -1; dy <= 1; dy++)
        for (const i of buckets.get(`${cx + dx}:${cy + dy}`) ?? []) {
          const d = (frame.x(lon[i]) - px) ** 2 + (frame.y(lat[i]) - py) ** 2;
          // the dot drawn last, the wealthier, wins a tie, as it is the one on top
          if (d <= gap) {
            gap = d;
            best = i;
          }
        }
    setTip(best < 0 ? null : `This dot: a settlement at index ${fmt(rwi[best], 2)}.`);
  };
  const where = country ?? "the country";
  const count = map.count ?? lon.length;
  return (
    <Block title="Across the country" how={HOW}>
      <figure className="rwi-map" data-testid="rwi-map">
        <figcaption className="rwi-map-title">{rwiMapTitle(count, country)}</figcaption>
        <div className="rwi-map-row">
          <canvas
            ref={ref}
            style={{ width: frame.width, height: frame.height }}
            role="img"
            aria-label={`A map of ${where}'s ${fmt(count, 0)} atlas settlements, each a dot coloured by its relative wealth index from ${fmt(map.range?.min ?? RWI_SPAN[0], 1)} to ${fmt(map.range?.max ?? RWI_SPAN[1], 1)}${centre ? ", this site ringed" : ""}.`}
            onPointerMove={read}
            onPointerLeave={() => setTip(null)}
          />
          <div className="rwi-map-side">
            <div className="rwi-key" aria-hidden="true">
              <span className="rwi-ramp" style={{ background: RWI_GRADIENT }} />
              <span className="rwi-ends">
                <span>{fmt(RWI_SPAN[0], 1)} poorer</span>
                <span>{fmt(RWI_SPAN[1], 1)} wealthier</span>
              </span>
            </div>
            {centre && (
              <p className="note">
                <span className="rwi-ring" aria-hidden="true" /> this site
              </p>
            )}
            <p className="note" aria-live="polite" data-testid="rwi-map-tip">
              {tip ?? "Point at a dot to read its index."}
            </p>
          </div>
        </div>
        <p className="note">
          Source: {plainSource(map.source)}
          {map.left_out ? `; ${fmtGrouped(map.left_out)} settlements without an index are not drawn` : ""}.
        </p>
      </figure>
    </Block>
  );
}
