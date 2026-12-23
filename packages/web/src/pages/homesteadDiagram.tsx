// What a homestead is: a small diagram and its key, in the map's own green outline, beside the
// words. The counting rule follows on this tab (moved it off Demand's Baseline, which keeps the
// count).

/** Three buildings of one household inside one green outline, and a building on its own. */
export function HomesteadDiagram() {
  return (
    <svg className="homestead-diagram" viewBox="0 0 260 96" width="260" height="96" role="img" aria-label="A homestead: three buildings of one household inside one green outline, beside a building on its own, also one homestead">
      <title>A homestead: the buildings one household lives in, outlined together</title>
      {/* the homestead: a main house, a kitchen and a store */}
      <rect x="6" y="8" width="150" height="80" rx="10" fill="none" stroke="var(--oi-green)" strokeWidth="2" />
      <rect x="20" y="22" width="52" height="34" rx="2" fill="var(--res)" />
      <rect x="88" y="20" width="26" height="22" rx="2" fill="var(--res)" />
      <rect x="92" y="48" width="44" height="20" rx="2" fill="var(--res)" />
      <text x="22" y="74" className="hd-l">house</text>
      <text x="118" y="36" className="hd-l">kitchen</text>
      <text x="94" y="81" className="hd-l">store</text>
      {/* a building on its own is a homestead too */}
      <rect x="176" y="24" width="76" height="52" rx="10" fill="none" stroke="var(--oi-green)" strokeWidth="2" />
      <rect x="194" y="36" width="40" height="28" rx="2" fill="var(--res)" />
    </svg>
  );
}

export function WhatAHomesteadIs() {
  return (
    <div className="homestead-what" data-testid="what-a-homestead-is">
      <HomesteadDiagram />
      <div>
        <b>What a homestead is.</b> In rural Africa one household often lives in several buildings: a house, a kitchen, a store. The
        tool groups the buildings that stand close together into a homestead, outlined in green on the map, and counts each homestead
        as one household by default. A building standing alone is a homestead of its own. Institutions, such as a school with its
        buildings, are outlined apart and are no household.{" "}
        <span className="legend-key">
          <i className="hd-swatch" /> one homestead
        </span>
        .{" "}
        The rule that counts households, and the others to choose from, are below.
      </div>
    </div>
  );
}
