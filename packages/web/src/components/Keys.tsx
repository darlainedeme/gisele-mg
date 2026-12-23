// The optional keys: the list Home carried until the boards put it on Settings' Keys and sources
// tab, moved there as it was. No key is needed for this version.

import { Block, KV } from "./ui";

const KEYS = [
  ["Satellite imagery", "the satellite basemap and the roof and building classifier"],
  ["Google Earth Engine", "faster raster statistics for large areas"],
  ["ACLED", "conflict events for the risks page"],
  ["GSMA", "mobile coverage and mobile money"],
  ["AI provider", "report prose and building classification"],
];

export function KeysPanel() {
  return (
    <Block title="Optional keys">
      <p className="note">
        Optional keys, stored in this browser only when they are used. None is needed for this
        version: every step has a path without a key.
      </p>
      {/* the services that issue the keys, by their own names, as the sources list keeps them */}
      <div data-reader-keep>
        <KV rows={KEYS.map(([k, what]) => [<span title={what}>{k}</span>, <span className="note">not needed yet</span>])} />
      </div>
    </Block>
  );
}
